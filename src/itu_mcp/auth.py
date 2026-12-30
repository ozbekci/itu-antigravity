"""Secure credential storage (Keychain/keyring) and ITU girisv3 SSO session management."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from .config import (
    CONFIG_DIR,
    COOKIE_FILE,
    GIRIS_HOST,
    HTTP_TIMEOUT,
    KEYCHAIN_SERVICE,
    LEGACY_KEYCHAIN_SERVICE,
    PROFILE_FILE,
    USER_AGENT,
    ensure_secure_dir,
)


class ITUError(Exception):
    """Base error for ITU plugin operations."""


class CredentialsMissingError(ITUError):
    """Raised when no ITU credentials are stored."""


class AuthenticationError(ITUError):
    """Raised when login to girisv3 or IMAP/SMTP fails."""


class InteractiveChallengeError(AuthenticationError):
    """Raised when girisv3 presents a CAPTCHA or 2FA challenge."""


@dataclass(frozen=True)
class Credentials:
    """ITU user credentials (never serialized to logs)."""

    username: str
    password: str

    @property
    def short_username(self) -> str:
        """Username without @itu.edu.tr suffix (used by girisv3)."""
        return self.username.split("@", 1)[0].strip()

    @property
    def email(self) -> str:
        """Full @itu.edu.tr email address (used by IMAP/SMTP)."""
        user = self.username.strip()
        if "@" in user:
            return user
        return f"{user}@itu.edu.tr"

    def __repr__(self) -> str:
        return f"Credentials(username={self.short_username!r}, password='***')"


class CredentialStore:
    """Cross-platform credential store using keyring or native macOS Keychain."""

    def __init__(
        self,
        service: str = KEYCHAIN_SERVICE,
        profile_file: Path = PROFILE_FILE,
    ) -> None:
        self.service = service
        self.profile_file = profile_file

    def _try_keyring(self) -> Any | None:
        try:
            import keyring  # type: ignore[import-not-found]

            return keyring
        except ImportError:
            return None

    def _save_profile_username(self, username: str) -> None:
        ensure_secure_dir(self.profile_file.parent)
        self.profile_file.write_text(
            json.dumps({"username": username}, indent=2) + "\n",
            encoding="utf-8",
        )
        try:
            os.chmod(self.profile_file, 0o600)
        except OSError:
            pass

    def _load_profile_username(self) -> str | None:
        if not self.profile_file.exists():
            return None
        try:
            data = json.loads(self.profile_file.read_text(encoding="utf-8"))
            username = data.get("username")
            return str(username).strip() if username else None
        except (OSError, json.JSONDecodeError):
            return None

    def _clear_profile(self) -> None:
        try:
            if self.profile_file.exists():
                self.profile_file.unlink()
        except OSError:
            pass

    def _macos_set_password(self, account: str, password: str) -> None:
        subprocess.run(
            [
                "/usr/bin/security",
                "add-generic-password",
                "-U",
                "-s",
                self.service,
                "-a",
                account,
                "-w",
                password,
            ],
            check=True,
            capture_output=True,
            text=True,
        )

    @property
    def _services(self) -> tuple[str, ...]:
        """Service names to look up: the current one, then the pre-rename one."""
        if self.service == KEYCHAIN_SERVICE:
            return (self.service, LEGACY_KEYCHAIN_SERVICE)
        return (self.service,)

    def _keyring_get_password(self, kr: Any, account: str) -> str | None:
        for service in self._services:
            password = kr.get_password(service, account)
            if password:
                return password
        return None

    def _macos_get_password(self, account: str) -> str | None:
        for service in self._services:
            password = self._macos_find_password(service, account)
            if password:
                return password
        return None

    def _macos_find_password(self, service: str, account: str) -> str | None:
        result = subprocess.run(
            [
                "/usr/bin/security",
                "find-generic-password",
                "-s",
                service,
                "-a",
                account,
                "-w",
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            return None
        return result.stdout.rstrip("\r\n")

    def _macos_delete_password(self, account: str) -> None:
        for service in self._services:
            subprocess.run(
                [
                    "/usr/bin/security",
                    "delete-generic-password",
                    "-s",
                    service,
                    "-a",
                    account,
                ],
                capture_output=True,
                text=True,
            )

    def save(self, username: str, password: str) -> str:
        """Persist credentials securely and return the backend name used."""
        clean_user = username.strip()
        if not clean_user or not password:
            raise ValueError("Username and password must both be non-empty.")

        kr = self._try_keyring()
        if kr is not None:
            kr.set_password(self.service, clean_user, password)
            self._save_profile_username(clean_user)
            return "keyring"

        if sys.platform == "darwin":
            self._macos_set_password(clean_user, password)
            self._save_profile_username(clean_user)
            return "macos-keychain"

        raise ITUError(
            "No system keyring backend available. Install the optional 'keyring' "
            "dependency (`pip install 'itu-mcp[keyring]'`) or set "
            "ITU_USERNAME and ITU_PASSWORD environment variables."
        )

    def load(self) -> Credentials:
        """Load credentials from keyring/Keychain or environment variables."""
        username = self._load_profile_username()
        if username:
            kr = self._try_keyring()
            if kr is not None:
                pw = self._keyring_get_password(kr, username)
                if pw:
                    return Credentials(username=username, password=pw)

            if sys.platform == "darwin":
                pw = self._macos_get_password(username)
                if pw:
                    return Credentials(username=username, password=pw)

        env_user = os.environ.get("ITU_USERNAME", "").strip()
        env_pass = os.environ.get("ITU_PASSWORD", "")
        if env_user and env_pass:
            return Credentials(username=env_user, password=env_pass)

        raise CredentialsMissingError(
            "No ITU credentials found. Run `itu-mcp login` in your terminal "
            "to save your credentials securely in your system Keychain."
        )

    def delete(self) -> None:
        """Remove stored credentials from Keychain/keyring and profile metadata."""
        username = self._load_profile_username()
        if username:
            kr = self._try_keyring()
            if kr is not None:
                for service in self._services:
                    try:
                        kr.delete_password(service, username)
                    except Exception:
                        pass
            if sys.platform == "darwin":
                self._macos_delete_password(username)
        self._clear_profile()

    def status(self) -> dict[str, Any]:
        """Return non-sensitive credential status."""
        stored_user = self._load_profile_username()
        backend = None
        has_secret = False

        if stored_user:
            kr = self._try_keyring()
            if kr is not None and self._keyring_get_password(kr, stored_user):
                backend = "keyring"
                has_secret = True
            elif sys.platform == "darwin" and self._macos_get_password(stored_user):
                backend = "macos-keychain"
                has_secret = True

        if not has_secret and os.environ.get("ITU_USERNAME") and os.environ.get("ITU_PASSWORD"):
            stored_user = os.environ.get("ITU_USERNAME", "").strip()
            backend = "environment"
            has_secret = True

        return {
            "configured": has_secret,
            "username": stored_user,
            "backend": backend,
        }


class CookieStore:
    """Owner-only JSON cookie jar persisted under the config directory."""

    def __init__(self, cookie_file: Path = COOKIE_FILE) -> None:
        self.cookie_file = cookie_file

    def load_into(self, cookies: httpx.Cookies) -> int:
        """Load persisted cookies into an httpx.Cookies jar."""
        if not self.cookie_file.exists():
            return 0
        try:
            items = json.loads(self.cookie_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return 0

        count = 0
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            value = item.get("value")
            if not name or value is None:
                continue
            cookies.set(
                name=str(name),
                value=str(value),
                domain=item.get("domain") or "",
                path=item.get("path") or "/",
            )
            count += 1
        return count

    def save_from(self, cookies: httpx.Cookies) -> int:
        """Save httpx.Cookies jar to disk with 0600 permissions."""
        ensure_secure_dir(self.cookie_file.parent)
        serialized: list[dict[str, Any]] = []
        for cookie in cookies.jar:
            serialized.append(
                {
                    "name": cookie.name,
                    "value": cookie.value,
                    "domain": cookie.domain,
                    "path": cookie.path,
                    "secure": bool(cookie.secure),
                }
            )
        self.cookie_file.write_text(
            json.dumps(serialized, indent=2) + "\n",
            encoding="utf-8",
        )
        try:
            os.chmod(self.cookie_file, 0o600)
        except OSError:
            pass
        return len(serialized)

    def import_cookie_header(self, domain: str, cookie_header: str) -> int:
        """Import cookies from a raw browser Cookie header string (for 2FA/CAPTCHA fallback)."""
        jar = httpx.Cookies()
        self.load_into(jar)
        added = 0
        clean_domain = domain.strip().removeprefix("https://").removeprefix("http://").split("/", 1)[0]
        for pair in cookie_header.split(";"):
            part = pair.strip()
            if "=" not in part:
                continue
            name, value = part.split("=", 1)
            name = name.strip()
            value = value.strip()
            if not name:
                continue
            jar.set(name=name, value=value, domain=clean_domain, path="/")
            added += 1
        self.save_from(jar)
        return added

    def clear(self) -> None:
        try:
            if self.cookie_file.exists():
                self.cookie_file.unlink()
        except OSError:
            pass


_CHALLENGE_MARKERS = (
    "g-recaptcha",
    "h-captcha",
    "cf-turnstile",
    "turnstile",
    "recaptcha",
    "hcaptcha",
    "captcha",
    "doğrulama kodu",
    "iki aşamalı",
    "two-factor",
    "authenticator",
    "verification code",
)


def detect_challenge(html: str) -> str | None:
    """Detect whether an HTML page contains a CAPTCHA or 2FA challenge."""
    lower = html.lower()
    for marker in _CHALLENGE_MARKERS:
        if marker in lower:
            return marker
    return None


def is_login_page(url: str, html: str) -> bool:
    """Return True if the response is an ITU girisv3 login page."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host == GIRIS_HOST.lower() or "girisv3.itu.edu.tr" in host or "giris.itu.edu.tr" in host:
        return True
    lower = html.lower()
    return ("tbusername" in lower and "tbpassword" in lower) or (
        "girisv3.itu.edu.tr/login" in lower and 'type="password"' in lower
    )


def parse_girisv3_form(
    page_url: str,
    html: str,
    credentials: Credentials,
) -> tuple[str, dict[str, str]]:
    """Extract the ASP.NET WebForms login form fields and action URL from girisv3."""
    challenge = detect_challenge(html)
    if challenge:
        raise InteractiveChallengeError(
            f"ITU login presented an interactive challenge ({challenge}). "
            "Automatic login cannot bypass CAPTCHA or 2FA challenges. "
            "Log in through your browser and import your session cookies with "
            "`itu-mcp import-cookies`."
        )

    soup = BeautifulSoup(html, "html.parser")
    form = soup.find("form")
    if form is None:
        raise AuthenticationError("Could not locate login <form> on ITU login page.")

    action = form.get("action") or page_url
    post_url = urljoin(page_url, str(action))

    payload: dict[str, str] = {}
    username_field: str | None = None
    password_field: str | None = None
    submit_field: tuple[str, str] | None = None

    for inp in form.find_all("input"):
        name = inp.get("name")
        if not name:
            continue
        name_str = str(name)
        inp_type = str(inp.get("type") or "text").lower()
        value = str(inp.get("value") or "")
        lower_name = name_str.lower()

        if inp_type == "hidden":
            payload[name_str] = value
        elif inp_type == "password" or "password" in lower_name or "tbpassword" in lower_name:
            password_field = name_str
        elif inp_type in ("text", "email") and (
            "username" in lower_name
            or "tbusername" in lower_name
            or "user" in lower_name
            or username_field is None
        ):
            if "captcha" not in lower_name:
                username_field = name_str
        elif inp_type == "submit":
            if submit_field is None or "login" in lower_name or "giris" in lower_name:
                submit_field = (name_str, value or "Giriş")
        elif inp_type == "checkbox" and inp.has_attr("checked"):
            payload[name_str] = value or "on"

    if not username_field or not password_field:
        raise AuthenticationError(
            "Could not identify username/password fields on ITU login page."
        )

    payload[username_field] = credentials.short_username
    payload[password_field] = credentials.password
    if submit_field is not None:
        payload[submit_field[0]] = submit_field[1]

    return post_url, payload


def _extract_login_error(html: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    for selector in (
        ".alert-danger",
        ".validation-summary-errors",
        "#lblError",
        "[id*='Error']",
        "[id*='Hata']",
        "[class*='error']",
    ):
        el = soup.select_one(selector)
        if el:
            text = " ".join(el.get_text(" ", strip=True).split())
            if text:
                return text
    return None


class ITUSession:
    """Shared authenticated HTTP client across ITU SSO services (Ninova & OBS)."""

    def __init__(
        self,
        credential_store: CredentialStore | None = None,
        cookie_store: CookieStore | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.credential_store = credential_store or CredentialStore()
        self.cookie_store = cookie_store or CookieStore()
        self._client = httpx.Client(
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
            },
            follow_redirects=True,
            timeout=HTTP_TIMEOUT,
            transport=transport,
        )
        self.cookie_store.load_into(self._client.cookies)

    @property
    def client(self) -> httpx.Client:
        return self._client

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> ITUSession:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _perform_sso_login(self, login_response: httpx.Response) -> httpx.Response:
        creds = self.credential_store.load()
        post_url, payload = parse_girisv3_form(
            str(login_response.url),
            login_response.text,
            creds,
        )
        resp = self._client.post(
            post_url,
            data=payload,
            headers={
                "Referer": str(login_response.url),
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        resp.raise_for_status()

        if is_login_page(str(resp.url), resp.text):
            challenge = detect_challenge(resp.text)
            if challenge:
                raise InteractiveChallengeError(
                    f"ITU login requested an interactive challenge ({challenge}). "
                    "Please sign in via your browser and run `itu-mcp import-cookies`."
                )
            reason = _extract_login_error(resp.text) or "Invalid credentials or login rejected."
            raise AuthenticationError(f"ITU SSO login failed: {reason}")

        self.cookie_store.save_from(self._client.cookies)
        return resp

    def get(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        authenticate: bool = True,
    ) -> httpx.Response:
        """GET a URL and automatically complete girisv3 SSO if redirected."""
        resp = self._client.get(url, params=params, headers=headers)
        if authenticate and is_login_page(str(resp.url), resp.text):
            resp = self._perform_sso_login(resp)
            # If SSO returned to a portal root instead of the exact requested URL, fetch target again
            if urlparse(str(resp.url)).path != urlparse(url).path and not is_login_page(str(resp.url), resp.text):
                retry = self._client.get(url, params=params, headers=headers)
                if not is_login_page(str(retry.url), retry.text):
                    resp = retry
        self.cookie_store.save_from(self._client.cookies)
        return resp

    def stream_download(self, url: str) -> httpx.Response:
        """Fetch a downloadable asset, authenticating first if redirected to login."""
        resp = self._client.get(url)
        content_type = (resp.headers.get("content-type") or "").lower()
        if "text/html" in content_type and is_login_page(str(resp.url), resp.text):
            self._perform_sso_login(resp)
            resp = self._client.get(url)
        resp.raise_for_status()
        self.cookie_store.save_from(self._client.cookies)
        return resp
