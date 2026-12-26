"""ITU OBS / Kepler read-only client (profile, schedule, grades, transcript, public course catalog)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .auth import ITUError, ITUSession
from .config import KEPLER_BASE_URL, OBS_BASE_URL


def _parse_html_tables(html: str) -> list[dict[str, Any]]:
    """Fallback parser that converts HTML tables into structured row dictionaries."""
    soup = BeautifulSoup(html, "html.parser")
    records: list[dict[str, Any]] = []
    for table in soup.find_all("table"):
        headers = [
            " ".join(th.get_text(" ", strip=True).split())
            for th in table.find_all("th")
        ]
        for tr in table.find_all("tr"):
            cells = [" ".join(td.get_text(" ", strip=True).split()) for td in tr.find_all("td")]
            if not cells:
                continue
            if headers and len(headers) == len(cells):
                records.append(dict(zip(headers, cells)))
            else:
                records.append({f"col_{idx}": val for idx, val in enumerate(cells)})
    return records


def _extract_jwt_from_response(text: str) -> str | None:
    """Extract a raw JWT string from either plain text, JSON, or HTML script."""
    stripped = text.strip().strip('"')
    if re.match(r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$", stripped):
        return stripped
    match = re.search(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", text)
    return match.group(0) if match else None


class OBSClient:
    """Strictly read-only client for ITU OBS / Kepler student portal."""

    def __init__(
        self,
        session: ITUSession,
        obs_base_url: str = OBS_BASE_URL,
        kepler_base_url: str = KEPLER_BASE_URL,
    ) -> None:
        self.session = session
        self.obs_base_url = obs_base_url.rstrip("/")
        self.kepler_base_url = kepler_base_url.rstrip("/")
        self._jwt_token: str | None = None

    def _ensure_jwt(self) -> str | None:
        """Obtain Kepler JWT bearer token from the authenticated OBS session."""
        if self._jwt_token:
            return self._jwt_token

        for candidate in (
            f"{self.obs_base_url}/ogrenci/auth/jwt",
            f"{self.kepler_base_url}/ogrenci/auth/jwt",
            f"{self.obs_base_url}/ogrenci/",
        ):
            try:
                resp = self.session.get(candidate)
                if resp.status_code == 200:
                    token = _extract_jwt_from_response(resp.text)
                    if token:
                        self._jwt_token = token
                        return token
            except Exception:
                continue
        return None

    def _api_get(self, candidate_urls: list[str], *, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Try candidate OBS/Kepler read-only GET endpoints and return parsed JSON or HTML fallback."""
        token = self._ensure_jwt()
        headers = {"Accept": "application/json, text/html;q=0.8"}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        errors: list[str] = []
        for url in candidate_urls:
            try:
                resp = self.session.get(url, params=params, headers=headers)
                if resp.status_code == 401 and token:
                    # Refresh JWT once if expired
                    self._jwt_token = None
                    token = self._ensure_jwt()
                    if token:
                        headers["Authorization"] = f"Bearer {token}"
                        resp = self.session.get(url, params=params, headers=headers)

                if resp.status_code >= 400:
                    errors.append(f"{url} -> HTTP {resp.status_code}")
                    continue

                ctype = (resp.headers.get("content-type") or "").lower()
                if "application/json" in ctype:
                    return {"source_url": str(resp.url), "format": "json", "data": resp.json()}

                # Some Kepler endpoints return JSON without application/json header
                text = resp.text.strip()
                if text.startswith("{") or text.startswith("["):
                    try:
                        return {"source_url": str(resp.url), "format": "json", "data": resp.json()}
                    except Exception:
                        pass

                tables = _parse_html_tables(resp.text)
                if tables:
                    return {"source_url": str(resp.url), "format": "html_table", "data": tables}

                errors.append(f"{url} -> non-JSON/empty table response")
            except Exception as exc:
                errors.append(f"{url} -> {exc}")

        raise ITUError(
            "Could not fetch data from OBS/Kepler endpoints. "
            "ITU may have updated the internal route; run `itu-antigravity debug obs` to inspect. "
            f"Attempts: {'; '.join(errors)}"
        )

    def get_profile(self) -> dict[str, Any]:
        """Fetch student profile information (department, advisor, GPA/GANO, term)."""
        return self._api_get(
            [
                f"{self.kepler_base_url}/api/ogrenci/bilgi",
                f"{self.obs_base_url}/api/ogrenci/bilgi",
                f"{self.obs_base_url}/ogrenci/Bilgi",
            ]
        )

    def get_courses(self) -> dict[str, Any]:
        """Fetch registered courses/CRNs for the active semester."""
        return self._api_get(
            [
                f"{self.kepler_base_url}/api/ders-kayit/ogrenci-dersleri",
                f"{self.obs_base_url}/api/ders-kayit/ogrenci-dersleri",
                f"{self.kepler_base_url}/api/ogrenci/alinan-dersler",
                f"{self.obs_base_url}/ogrenci/DersKayitBilgileri",
            ]
        )

    def get_schedule(self) -> dict[str, Any]:
        """Fetch student's weekly course schedule."""
        return self._api_get(
            [
                f"{self.kepler_base_url}/api/ogrenci/ders-programi",
                f"{self.obs_base_url}/api/ogrenci/ders-programi",
                f"{self.obs_base_url}/ogrenci/DersProgrami",
            ]
        )

    def get_grades(self) -> dict[str, Any]:
        """Fetch semester grades and exam scores."""
        return self._api_get(
            [
                f"{self.kepler_base_url}/api/ogrenci/donem-ici-notlar",
                f"{self.obs_base_url}/api/ogrenci/donem-ici-notlar",
                f"{self.kepler_base_url}/api/ogrenci/notlar",
                f"{self.obs_base_url}/ogrenci/NotGoruntuleme",
            ]
        )

    def get_transcript(self) -> dict[str, Any]:
        """Fetch academic transcript summary and GPA breakdown."""
        return self._api_get(
            [
                f"{self.kepler_base_url}/api/ogrenci/transkript",
                f"{self.obs_base_url}/api/ogrenci/transkript",
                f"{self.obs_base_url}/ogrenci/Transkript",
            ]
        )

    def search_public_course_schedule(
        self,
        department_code: str,
        *,
        level: str = "LS",
    ) -> dict[str, Any]:
        """Query ITU's public OBS course schedule by department code (e.g. BLG, MAT, FIZ). No login needed."""
        dept = department_code.strip().upper()
        if not dept:
            raise ValueError("department_code is required (e.g. 'BLG', 'MAT', 'FIZ').")

        # ITU public schedule endpoints (works without authentication)
        # Step 1: look up department branch id from public list if available
        branches_url = f"{self.obs_base_url}/public/DersProgram/SearchBransKoduByProgramSeviye"
        branch_id: str | None = None
        try:
            b_resp = self.session.get(
                branches_url,
                params={"programSeviyeTipiAnahtari": level},
                authenticate=False,
            )
            if b_resp.status_code == 200:
                items = b_resp.json()
                for item in items:
                    code = str(item.get("dersBransKodu") or item.get("kod") or "").upper()
                    if code == dept:
                        branch_id = str(item.get("bransKoduId") or item.get("id"))
                        break
        except Exception:
            branch_id = None

        search_url = f"{self.obs_base_url}/public/DersProgram/DersProgramSearch"
        params: dict[str, Any] = {"ProgramSeviyeTipiAnahtari": level}
        if branch_id:
            params["dersBransKoduId"] = branch_id
        else:
            params["dersBransKodu"] = dept

        resp = self.session.get(search_url, params=params, authenticate=False)
        resp.raise_for_status()
        ctype = (resp.headers.get("content-type") or "").lower()
        if "application/json" in ctype or resp.text.strip().startswith(("{", "[")):
            return {
                "department": dept,
                "level": level,
                "source_url": str(resp.url),
                "format": "json",
                "data": resp.json(),
            }
        return {
            "department": dept,
            "level": level,
            "source_url": str(resp.url),
            "format": "html_table",
            "data": _parse_html_tables(resp.text),
        }

    def inspect_endpoint(self, path_or_url: str) -> dict[str, Any]:
        """Read-only diagnostic GET against an OBS/Kepler path for troubleshooting route changes."""
        url = (
            path_or_url
            if path_or_url.startswith(("http://", "https://"))
            else urljoin(self.kepler_base_url + "/", path_or_url.lstrip("/"))
        )
        # Strictly restrict to ITU OBS/Kepler domains
        if not any(url.startswith(prefix) for prefix in (self.obs_base_url, self.kepler_base_url)):
            raise ValueError("inspect_endpoint only allows ITU OBS/Kepler URLs.")
        token = self._ensure_jwt()
        headers = {"Accept": "application/json, text/html;q=0.8"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        resp = self.session.get(url, headers=headers)
        return {
            "url": str(resp.url),
            "status_code": resp.status_code,
            "content_type": resp.headers.get("content-type", ""),
            "preview": resp.text[:2000],
        }
