"""Tests for credential storage, girisv3 SSO login, cookie store, and safe paths."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx

from itu_mcp.auth import (
    AuthenticationError,
    CookieStore,
    Credentials,
    CredentialStore,
    InteractiveChallengeError,
    ITUSession,
    parse_girisv3_form,
)
from itu_mcp.config import default_config_dir, resolve_download_path, sanitize_filename

SAMPLE_GIRIS_HTML = """
<!DOCTYPE html>
<html>
<body>
  <form method="post" action="./Login.aspx?subsys=ninova" id="form1">
    <input type="hidden" name="__VIEWSTATE" value="abc123VIEWSTATE" />
    <input type="hidden" name="__VIEWSTATEGENERATOR" value="GEN999" />
    <input type="hidden" name="__EVENTVALIDATION" value="VAL777" />
    <input type="text" name="ctl00$ContentPlaceHolder1$tbUserName" />
    <input type="password" name="ctl00$ContentPlaceHolder1$tbPassword" />
    <input type="submit" name="ctl00$ContentPlaceHolder1$btnLogin" value="Giriş" />
  </form>
</body>
</html>
"""


class FakeCredStore(CredentialStore):
    def __init__(self, creds: Credentials) -> None:
        self._creds = creds

    def load(self) -> Credentials:
        return self._creds

    def status(self) -> dict:
        return {"configured": True, "username": self._creds.short_username, "backend": "test"}


class LegacyNameTests(unittest.TestCase):
    """Logins saved while the project was called itu-antigravity must keep working."""

    def test_config_dir_falls_back_to_legacy_only_when_needed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.assertEqual(default_config_dir(home).name, "itu-mcp")
            (home / ".config" / "itu-antigravity").mkdir(parents=True)
            self.assertEqual(default_config_dir(home).name, "itu-antigravity")
            (home / ".config" / "itu-mcp").mkdir()
            self.assertEqual(default_config_dir(home).name, "itu-mcp")

    def test_password_is_read_from_and_deleted_under_both_names(self) -> None:
        saved = {("itu-antigravity", "ogrenci21"): "old"}
        kr = mock.Mock()
        kr.get_password.side_effect = lambda service, user: saved.get((service, user))
        kr.delete_password.side_effect = lambda service, user: saved.pop((service, user))
        with tempfile.TemporaryDirectory() as tmp:
            store = CredentialStore(profile_file=Path(tmp) / "profile.json")
            store._save_profile_username("ogrenci21")
            with mock.patch.object(store, "_try_keyring", return_value=kr), mock.patch.object(
                store, "_macos_delete_password"
            ):
                self.assertEqual(store.load().password, "old")
                saved[("itu-mcp", "ogrenci21")] = "new"
                self.assertEqual(store.load().password, "new")
                store.delete()
        self.assertEqual(saved, {})


class AuthTests(unittest.TestCase):
    def test_credentials_repr_hides_password(self) -> None:
        creds = Credentials(username="ogrenci21@itu.edu.tr", password="SuperSecretPassword!")
        self.assertEqual(creds.short_username, "ogrenci21")
        self.assertEqual(creds.email, "ogrenci21@itu.edu.tr")
        self.assertNotIn("SuperSecretPassword!", repr(creds))

    def test_parse_girisv3_form_preserves_hidden_fields(self) -> None:
        creds = Credentials(username="ogrenci21@itu.edu.tr", password="pw")
        post_url, payload = parse_girisv3_form(
            "https://girisv3.itu.edu.tr/Login.aspx?subsys=ninova",
            SAMPLE_GIRIS_HTML,
            creds,
        )
        self.assertEqual(post_url, "https://girisv3.itu.edu.tr/Login.aspx?subsys=ninova")
        self.assertEqual(payload["__VIEWSTATE"], "abc123VIEWSTATE")
        self.assertEqual(payload["__EVENTVALIDATION"], "VAL777")
        self.assertEqual(payload["ctl00$ContentPlaceHolder1$tbUserName"], "ogrenci21")
        self.assertEqual(payload["ctl00$ContentPlaceHolder1$tbPassword"], "pw")
        self.assertEqual(payload["ctl00$ContentPlaceHolder1$btnLogin"], "Giriş")

    def test_detects_captcha_challenge(self) -> None:
        creds = Credentials(username="ogrenci21", password="pw")
        captcha_html = '<form><div class="g-recaptcha"></div><input type="password" name="tbPassword"/></form>'
        with self.assertRaises(InteractiveChallengeError):
            parse_girisv3_form("https://girisv3.itu.edu.tr/Login.aspx", captcha_html, creds)

    def test_sso_redirect_login_and_cookie_persistence(self) -> None:
        logged_in = {"ok": False}

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == "https://ninova.itu.edu.tr/Kampus1":
                if not logged_in["ok"]:
                    return httpx.Response(
                        302,
                        headers={"Location": "https://girisv3.itu.edu.tr/Login.aspx?subsys=ninova"},
                    )
                return httpx.Response(200, text="<html><body>Kampus Dashboard</body></html>")
            if url.startswith("https://girisv3.itu.edu.tr/Login.aspx") and request.method == "GET":
                return httpx.Response(200, text=SAMPLE_GIRIS_HTML)
            if url.startswith("https://girisv3.itu.edu.tr/Login.aspx") and request.method == "POST":
                body = request.content.decode("utf-8")
                if "tbUserName=ogrenci21" in body and "__VIEWSTATE=abc123VIEWSTATE" in body:
                    logged_in["ok"] = True
                    return httpx.Response(
                        302,
                        headers={
                            "Location": "https://ninova.itu.edu.tr/Kampus1",
                            "Set-Cookie": "NINOVA_AUTH=session_tok; Domain=ninova.itu.edu.tr; Path=/",
                        },
                    )
                return httpx.Response(200, text='<div class="alert-danger">Hatalı şifre</div>')
            return httpx.Response(404)

        with tempfile.TemporaryDirectory() as tmp:
            cookie_file = Path(tmp) / "cookies.json"
            cstore = CookieStore(cookie_file)
            creds = Credentials("ogrenci21", "correct")
            with ITUSession(
                credential_store=FakeCredStore(creds),
                cookie_store=cstore,
                transport=httpx.MockTransport(handler),
            ) as session:
                resp = session.get("https://ninova.itu.edu.tr/Kampus1")
                self.assertIn("Kampus Dashboard", resp.text)

            self.assertTrue(cookie_file.exists())
            mode = stat.S_IMODE(os.stat(cookie_file).st_mode)
            self.assertEqual(mode, 0o600)

    def test_invalid_login_raises_auth_error(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(200, text=SAMPLE_GIRIS_HTML)
            return httpx.Response(
                200,
                text='<html><body><form><input name="tbUserName"/><input type="password" name="tbPassword"/><div class="alert-danger">Kullanıcı adı veya şifre hatalı</div></form></body></html>',
            )

        with tempfile.TemporaryDirectory() as tmp:
            cstore = CookieStore(Path(tmp) / "cookies.json")
            creds = Credentials("ogrenci21", "wrong")
            with ITUSession(
                credential_store=FakeCredStore(creds),
                cookie_store=cstore,
                transport=httpx.MockTransport(handler),
            ) as session:
                with self.assertRaises(AuthenticationError):
                    session.get("https://girisv3.itu.edu.tr/Login.aspx")

    def test_cookie_import_and_path_traversal_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cstore = CookieStore(Path(tmp) / "cookies.json")
            added = cstore.import_cookie_header("https://ninova.itu.edu.tr/Kampus1", "ASP.NET_SessionId=xyz; Auth=123")
            self.assertEqual(added, 2)
            jar = httpx.Cookies()
            self.assertEqual(cstore.load_into(jar), 2)

            out = resolve_download_path(Path(tmp) / "dl", "../../etc/passwd", subdir="../BLG 335E")
            self.assertTrue(str(out).startswith(str((Path(tmp) / "dl").resolve())))
            self.assertEqual(out.name, "passwd")
            self.assertEqual(sanitize_filename("Hafta 01: Giriş?.pdf"), "Hafta 01_ Giriş_.pdf")


if __name__ == "__main__":
    unittest.main()
