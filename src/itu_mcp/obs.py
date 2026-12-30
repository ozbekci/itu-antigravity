"""ITU OBS / Kepler read-only client (profile, schedule, grades, attendance, transcript, public catalog)."""

from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .auth import ITUError, ITUSession
from .config import DEFAULT_DOWNLOAD_DIR, KEPLER_BASE_URL, OBS_BASE_URL, resolve_download_path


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

    def _get_json(self, path: str, *, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Perform an authenticated read-only GET against an OBS API JSON endpoint."""
        url = urljoin(self.obs_base_url + "/", path.lstrip("/"))
        token = self._ensure_jwt()
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        resp = self.session.get(url, params=params, headers=headers)
        if resp.status_code == 401:
            # Refresh JWT once if expired
            self._jwt_token = None
            token = self._ensure_jwt()
            if token:
                headers["Authorization"] = f"Bearer {token}"
                resp = self.session.get(url, params=params, headers=headers)

        if resp.status_code >= 400:
            raise ITUError(f"OBS API request failed: {url} -> HTTP {resp.status_code}")

        try:
            data = resp.json()
        except Exception as exc:
            raise ITUError(f"OBS API returned non-JSON response for {url}: {exc}") from exc

        if isinstance(data, dict):
            return data
        return {"data": data}

    def list_semesters(self) -> list[dict[str, Any]]:
        """List academic semesters available for the student."""
        payload = self._get_json("/api/ogrenci/DonemListesi/")
        raw_list = payload.get("ogrenciDonemListesi") or []
        return [item for item in raw_list if isinstance(item, dict) and item.get("akademikDonemId", -1) > -1]

    def _resolve_semester_id(self, semester_id: int | str | None = None) -> int:
        if semester_id is not None:
            return int(semester_id)
        semesters = self.list_semesters()
        if not semesters:
            raise ITUError("No active academic semesters found on OBS.")
        # ITU frontend selects the last valid semester entry in ogrenciDonemListesi
        return int(semesters[-1]["akademikDonemId"])

    def list_programs(self) -> list[dict[str, Any]]:
        """List the student's academic program(s) (major / double major / minor)."""
        payload = self._get_json("/api/ogrenci/OgrenciProgamListesi/")
        return list(payload.get("ogrenciProgramBilgiListesi") or [])

    def get_profile(self) -> dict[str, Any]:
        """Fetch student personal info, programs, academic status (GPA/GANO), and advisor."""
        personal = self._get_json("/api/ogrenci/KisiselBilgiler/")
        programs = self.list_programs()

        academic_status: list[dict[str, Any]] = []
        for prog in programs:
            prog_id = prog.get("ogrenciProgramId")
            if prog_id is not None:
                try:
                    st = self._get_json(f"/api/ogrenci/AkademikDurum/{prog_id}")
                    academic_status.append(
                        {
                            "program": prog.get("programAdi"),
                            "program_id": prog_id,
                            "status": st.get("akademikDurum", st),
                        }
                    )
                except ITUError:
                    pass

        advisor: Any = None
        try:
            adv_resp = self._get_json("/api/ogrenci/DanismanBilgi")
            advisor = adv_resp.get("ogrenciDanismanBilgiList", adv_resp)
        except ITUError:
            pass

        semesters = []
        try:
            semesters = self.list_semesters()
        except ITUError:
            pass

        return {
            "source_url": f"{self.obs_base_url}/api/ogrenci/KisiselBilgiler/",
            "format": "json",
            "personal_info": personal.get("kisiselBilgiler", personal),
            "programs": programs,
            "academic_status": academic_status,
            "advisor": advisor,
            "semesters": semesters,
        }

    def get_courses(self, semester_id: int | str | None = None) -> dict[str, Any]:
        """Fetch registered courses/CRNs for the active (or specified) semester."""
        donem_id = self._resolve_semester_id(semester_id)
        payload = self._get_json(f"/api/ogrenci/sinif/KayitliSinifListesi/{donem_id}")
        return {
            "source_url": f"{self.obs_base_url}/api/ogrenci/sinif/KayitliSinifListesi/{donem_id}",
            "format": "json",
            "semester_id": donem_id,
            "courses": payload.get("kayitSinifResultList") or [],
        }

    def get_schedule(self, semester_id: int | str | None = None) -> dict[str, Any]:
        """Fetch student's weekly class schedule for the active (or specified) semester."""
        donem_id = self._resolve_semester_id(semester_id)
        payload = self._get_json(f"/api/ogrenci/Takvim/DersTakvimi/{donem_id}")
        return {
            "source_url": f"{self.obs_base_url}/api/ogrenci/Takvim/DersTakvimi/{donem_id}",
            "format": "json",
            "semester_id": donem_id,
            "schedule": payload.get("kayitSinifResultList") or [],
        }

    def get_final_exams(self, semester_id: int | str | None = None) -> dict[str, Any]:
        """Fetch the student's final exam calendar for the active (or specified) semester."""
        donem_id = self._resolve_semester_id(semester_id)
        payload = self._get_json("/api/ogrenci/Takvim/FinalTakvimi", params={"donemId": donem_id})
        if payload.get("statusCode"):
            raise ITUError(f"OBS final exam calendar is not available: {payload.get('resultMessage')}")
        exams = [
            {
                "course_code": exam.get("dersKodu"),
                "course_name": exam.get("dersAdiTR"),
                "crn": exam.get("crn"),
                "start": exam.get("baslangicTarihi"),
                "end": exam.get("bitisTarihi"),
                "rooms": [
                    {"building": room.get("binaAdi"), "room": room.get("derslikKodu")}
                    for room in exam.get("finalMekanList") or []
                ],
            }
            for exam in payload.get("finalBilgiList") or []
        ]
        return {
            "source_url": f"{self.obs_base_url}/api/ogrenci/Takvim/FinalTakvimi?donemId={donem_id}",
            "format": "json",
            "semester_id": donem_id,
            "final_exams": sorted(exams, key=lambda exam: exam["start"] or ""),
        }

    def get_grades(self, semester_id: int | str | None = None) -> dict[str, Any]:
        """Fetch in-term grades, letter grades, and attendance for the active (or specified) semester."""
        donem_id = self._resolve_semester_id(semester_id)
        in_term = self._get_json(f"/api/ogrenci/Sinif/SinifDonemIciNotListesi/{donem_id}")

        letter_grades: Any = []
        try:
            lg = self._get_json(f"/api/ogrenci/Sinif/SinifHarfNotuListesi/{donem_id}")
            letter_grades = lg.get("sinifHarfNotuResultList") or []
        except ITUError:
            pass

        attendance: Any = []
        try:
            att = self._get_json(f"/api/ogrenci/Sinif/SinifOgrenciYoklama/{donem_id}")
            attendance = att.get("sinifOgrenciYoklama") or []
        except ITUError:
            pass

        return {
            "source_url": f"{self.obs_base_url}/api/ogrenci/Sinif/SinifDonemIciNotListesi/{donem_id}",
            "format": "json",
            "semester_id": donem_id,
            "in_term_grades": in_term.get("sinifDonemIciNotListesi") or [],
            "term_average": in_term.get("ortalama"),
            "letter_grades": letter_grades,
            "attendance": attendance,
        }

    def get_transcript(
        self,
        *,
        language: str = "tr",
        dest_dir: str | None = None,
    ) -> dict[str, Any]:
        """Fetch official transcript PDF preview and save locally so the agent can read it."""
        lang = language.lower().strip()
        endpoint = (
            "/api/ogrenci/Belgeler/TranskriptIngilizceOnizleme"
            if lang in ("en", "eng", "english")
            else "/api/ogrenci/Belgeler/TranskriptOnizleme"
        )
        payload = self._get_json(endpoint)
        b64_data = payload.get("belgeAsByteArray")
        if not b64_data:
            raise ITUError(f"OBS transcript endpoint returned no PDF document: {payload.get('resultMessage')}")

        pdf_bytes = base64.b64decode(b64_data)
        base_dir = Path(dest_dir).expanduser() if dest_dir else (DEFAULT_DOWNLOAD_DIR / "OBS")
        filename = "Transkript_EN.pdf" if lang in ("en", "eng", "english") else "Transkript_TR.pdf"
        out_path = resolve_download_path(base_dir, filename)
        out_path.write_bytes(pdf_bytes)

        return {
            "source_url": f"{self.obs_base_url}{endpoint}",
            "format": "pdf",
            "language": "en" if lang in ("en", "eng", "english") else "tr",
            "path": str(out_path),
            "filename": out_path.name,
            "size_bytes": len(pdf_bytes),
        }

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

    def inspect_endpoint(self, path_or_url: str | None = None) -> dict[str, Any]:
        """Read-only diagnostic GET against OBS/Kepler (discovers SPA /api/ routes if path omitted)."""
        if not path_or_url:
            resp = self.session.get(f"{self.obs_base_url}/ogrenci/")
            soup = BeautifulSoup(resp.text, "html.parser")
            scripts: list[str] = []
            for s in soup.find_all("script", src=True):
                src = str(s["src"]).strip()
                if src:
                    scripts.append(urljoin(str(resp.url), src))

            api_paths: set[str] = set()
            api_hosts: set[str] = set()
            for script_url in scripts[:15]:
                if any(vendor in script_url.lower() for vendor in ("jquery", "bootstrap", "polyfill", "vendor", "chunk-vendors")):
                    continue
                try:
                    js_resp = self.session.get(script_url, authenticate=False)
                    if js_resp.status_code != 200:
                        continue
                    text = js_resp.text
                    for m in re.findall(r"https?://[a-z0-9.-]*itu\.edu\.tr(?:/[a-zA-Z0-9_./:-]*)?", text):
                        api_hosts.add(m)
                    for m in re.findall(r"""["'`](/api/[a-zA-Z0-9_./:-]+)["'`]""", text):
                        api_paths.add(m)
                    for m in re.findall(r"""["'`](/ogrenci/[a-zA-Z0-9_./:-]+)["'`]""", text):
                        api_paths.add(m)
                except Exception:
                    continue

            jwt_ok = self._ensure_jwt() is not None
            return {
                "url": str(resp.url),
                "status_code": resp.status_code,
                "jwt_obtained": jwt_ok,
                "scripts": scripts,
                "discovered_hosts": sorted(api_hosts)[:40],
                "discovered_routes": sorted(api_paths)[:120],
            }

        url = (
            path_or_url
            if path_or_url.startswith(("http://", "https://"))
            else urljoin(self.obs_base_url + "/", path_or_url.lstrip("/"))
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
