"""ITU Ninova e-learning client (courses, announcements, assignments, files, downloads)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from .auth import ITUError, ITUSession
from .config import DEFAULT_DOWNLOAD_DIR, NINOVA_BASE_URL, resolve_download_path, sanitize_filename


def _clean_text(node: Tag | None) -> str:
    if node is None:
        return ""
    return " ".join(node.get_text(" ", strip=True).split())


def _normalize_course_url(course_url: str, base_url: str = NINOVA_BASE_URL) -> str:
    url = urljoin(base_url + "/", course_url.strip())
    # Strip known sub-page suffixes so we get the root class URL
    for suffix in (
        "/Duyurular",
        "/SinifDosyalari",
        "/DersDosyalari",
        "/Odevler",
        "/Notlar",
        "/Yoklama",
    ):
        if url.lower().endswith(suffix.lower()):
            url = url[: -len(suffix)]
    return url.rstrip("/")


def _extract_filename_from_disposition(header_val: str | None) -> str | None:
    if not header_val:
        return None
    # RFC 5987 filename*=UTF-8''...
    m_star = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", header_val)
    if m_star:
        return unquote(m_star.group(1).strip().strip('"'))
    m_plain = re.search(r'filename\s*=\s*"?([^";]+)"?', header_val)
    if m_plain:
        return unquote(m_plain.group(1).strip())
    return None


def parse_courses_html(html: str, base_url: str = NINOVA_BASE_URL) -> list[dict[str, Any]]:
    """Parse enrolled courses from Ninova's /Kampus1 dashboard HTML."""
    soup = BeautifulSoup(html, "html.parser")
    courses: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    # Ninova renders courses inside .menuErisimAgaci or links matching /Sinif/<id> or /tr/dersler/.../Sinif/<id>
    candidates = soup.select(".menuErisimAgaci a[href], .dersListesi a[href], a[href]")
    for link in candidates:
        href = str(link.get("href") or "").strip()
        if not href:
            continue
        if not re.search(r"/(?:Sinif|sinif)/\d+", href) and not re.search(r"/tr/dersler/[^/]+/[^/]+", href):
            continue
        # The dashboard also links to single announcements and assignments (/Sinif/123/Duyuru/9)
        if re.search(r"/Sinif/\d+(?:\.\d+)?/(?:Duyuru|Odev)/", href, re.I):
            continue
        # Skip sub-page links like /Sinif/123/Duyurular
        if re.search(r"/(Duyurular|SinifDosyalari|DersDosyalari|Odevler|Notlar|Yoklama|Tartisma)", href, re.I):
            continue

        full_url = _normalize_course_url(href, base_url)
        if full_url in seen_urls:
            continue
        seen_urls.add(full_url)

        label = _clean_text(link)
        # Extract full course name and non-truncated class title from Ninova's sibling <script> Tip(...)
        course_title = ""
        class_title = label
        li_node = link.find_parent("li")
        if li_node is not None:
            script_el = li_node.find("script")
            if script_el and script_el.string:
                script_text = script_el.string
                m_course = re.search(r"font-weight:bold[^>]*>([^<]+)<", script_text)
                if m_course:
                    course_title = " ".join(m_course.group(1).split())
                m_title = re.search(r"var\s+title\s*=\s*'([^']+)'", script_text)
                if m_title:
                    class_title = " ".join(m_title.group(1).split())

        # Check outer parent <li> (Ninova wraps classes inside a parent course <li> with course code)
        outer_text = ""
        if li_node is not None:
            outer_li = li_node.find_parent("ul")
            if outer_li is not None and outer_li.parent is not None:
                # Direct text/span of outer course node before the nested <ul>
                first_span = outer_li.parent.find(["span", "a"], recursive=False)
                if first_span:
                    outer_text = _clean_text(first_span)

        search_pool = " ".join(part for part in (outer_text, course_title, class_title, label) if part)
        code_match = re.search(r"\b([A-ZÇĞİÖŞÜ]{2,5}\s*\d{3}[A-Z]?)\b", search_pool)
        code = code_match.group(1) if code_match else ""
        id_match = re.search(r"/(?:Sinif|sinif)/(\d+(?:\.\d+)?)", full_url)
        course_id = id_match.group(1) if id_match else Path(urlparse(full_url).path).name

        if course_title and class_title and course_title.lower() not in class_title.lower():
            display_name = f"{course_title} ({class_title})"
        else:
            display_name = course_title or class_title or course_id
        if code and code not in display_name:
            display_name = f"{code} - {display_name}"

        courses.append(
            {
                "id": course_id,
                "code": code,
                "name": display_name,
                "class_label": class_title,
                "url": full_url,
                "announcements_url": f"{full_url}/Duyurular",
                "assignments_url": f"{full_url}/Odevler",
                "class_files_url": f"{full_url}/SinifDosyalari",
                "course_files_url": f"{full_url}/DersDosyalari",
            }
        )

    return courses


def parse_announcements_html(
    html: str,
    page_url: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Parse Ninova global or course-level announcements."""
    soup = BeautifulSoup(html, "html.parser")
    results: list[dict[str, Any]] = []

    # Dashboard table: title link + course name in the first cell, date in the second
    for row in soup.select("table[id*='gvDuyuru'] tr"):
        link_el = row.select_one("a[href*='/Duyuru/']")
        if link_el is None:
            continue
        cells = row.find_all("td", recursive=False)
        title = _clean_text(link_el)
        results.append(
            {
                "title": title,
                "date": _clean_text(cells[-1]) if len(cells) > 1 else "",
                "author": "",
                "body": "",
                "url": urljoin(page_url, str(link_el["href"])),
                "course": _clean_text(cells[0]).removeprefix(title).strip() if cells else "",
            }
        )
    if results:
        return results[:limit]

    blocks = soup.select(
        ".duyuruGoruntule, .duyuruGoruntuleme, .duyuru, .announcement, .duyuruKutusu, table.veriListesi tr"
    )
    for block in blocks:
        if len(results) >= limit:
            break
        if block.name == "tr":
            cells = block.find_all("td")
            if not cells:
                continue
            title_el = block.find("a") or cells[0]
            title = _clean_text(title_el)
            body = " | ".join(_clean_text(c) for c in cells[1:] if _clean_text(c))
            date_text = _clean_text(cells[-1]) if len(cells) >= 2 else ""
            link_el = block.find("a", href=True)
            link = urljoin(page_url, str(link_el["href"])) if link_el else page_url
            if title:
                results.append(
                    {
                        "title": title,
                        "date": date_text,
                        "author": "",
                        "body": body,
                        "url": link,
                    }
                )
            continue

        title_el = block.select_one("h2, h3, h4, .duyuruBaslik, .baslik, strong, a")
        date_el = block.select_one(".duyuruTarih, .tarih, time, .date")
        author_el = block.select_one(".duyuruYazar, .yazar, .author")
        if author_el is None:
            # Ninova uses the same class for the date (first) and the author (last)
            stamps = [el for el in block.select("span.tarih") if _clean_text(el)]
            if len(stamps) > 1:
                author_el = stamps[-1]
        course_el = block.select_one(".duyuru-sinif-adi, .sinifAdi")
        body_el = block.select_one(".duyuruIcerik, .icerik, .duyuruMetin, p")
        link_el = block.find("a", href=True)

        title = _clean_text(title_el)
        body = _clean_text(body_el) or _clean_text(block)
        if not title and not body:
            continue

        entry: dict[str, Any] = {
            "title": title or body[:80],
            "date": _clean_text(date_el),
            "author": _clean_text(author_el),
            "body": body,
            "url": urljoin(page_url, str(link_el["href"])) if link_el else page_url,
        }
        if course_el:
            entry["course"] = _clean_text(course_el)
        results.append(entry)

    return results[:limit]


def parse_announcement_body(html: str) -> str:
    """Return the full text of a single announcement page (lists cut it off with '...')."""
    body = BeautifulSoup(html, "html.parser").select_one(".duyuruGoruntule .icerik")
    if body is None:
        return ""
    return "\n".join(line.strip() for line in body.get_text("\n").splitlines() if line.strip())


_NINOVA_DATE = re.compile(r"\d{1,2} \w+ \d{4} \d{1,2}:\d{2}")


def parse_assignments_html(html: str, page_url: str) -> list[dict[str, Any]]:
    """Parse Ninova /Odevler table into structured assignments."""
    soup = BeautifulSoup(html, "html.parser")
    assignments: list[dict[str, Any]] = []

    # Current layout: one cell per assignment with labelled dates and upload counts
    for row in soup.select("table[id*='gvOdev'] tr"):
        link_el = row.select_one("h2 a[href*='/Odev/']")
        if link_el is None:
            continue
        dates = _NINOVA_DATE.findall(_clean_text(row))
        counts = [_clean_text(el) for el in row.select("strong.uyari")]
        numbers = [int(c) for c in counts if c.isdigit()]
        requested, uploaded = numbers[:2] if len(numbers) >= 2 else (None, None)
        if requested is None:
            status = ""
        elif requested == 0:
            status = "no file upload requested"
        else:
            status = f"{uploaded}/{requested} files uploaded"
        assignments.append(
            {
                "title": _clean_text(link_el),
                "url": urljoin(page_url, str(link_el["href"])),
                "start_date": dates[0] if dates else "",
                "due_date": dates[1] if len(dates) > 1 else "",
                "status": status,
                "files_requested": requested,
                "files_uploaded": uploaded,
            }
        )
    if assignments:
        return assignments

    for row in soup.select("table.veriListesi tr"):
        cells = row.find_all("td")
        if len(cells) < 2:
            continue
        link_el = row.find("a", href=True)
        title = _clean_text(link_el) if link_el else _clean_text(cells[0])
        if not title:
            continue
        url = urljoin(page_url, str(link_el["href"])) if link_el else page_url
        col_texts = [_clean_text(c) for c in cells]
        assignments.append(
            {
                "title": title,
                "url": url,
                "start_date": col_texts[1] if len(col_texts) > 1 else "",
                "due_date": col_texts[2] if len(col_texts) > 2 else "",
                "status": col_texts[3] if len(col_texts) > 3 else "",
                "columns": col_texts,
            }
        )

    return assignments


def parse_assignment_detail_html(html: str, page_url: str) -> dict[str, Any]:
    """Parse a single Ninova assignment detail page including description and attached files."""
    soup = BeautifulSoup(html, "html.parser")
    # .orta .ic is tried on its own because the page-wide .icerik wrapper comes before it
    main = (
        soup.select_one(".orta .ic")
        or soup.select_one(".odevDetay, #content, .icerik, main")
        or soup.body
        or soup
    )
    title_el = main.select_one("h1, h2, h3, .baslik")
    title = _clean_text(title_el)

    files: list[dict[str, str]] = []
    seen: set[str] = set()
    for a in main.find_all("a", href=True):
        href = str(a["href"])
        # Real attachments look like /Sinif/1/Odev/2?g8998724
        if re.search(r"\?g\d+$", href) or re.search(r"/Dosya/|\.(?:pdf|zip|docx?|pptx?|xlsx?)$", href, re.I):
            abs_url = urljoin(page_url, href)
            if abs_url in seen:
                continue
            seen.add(abs_url)
            files.append({"name": _clean_text(a) or Path(urlparse(abs_url).path).name, "url": abs_url})

    # Clean up nav/script noise
    clone = BeautifulSoup(str(main), "html.parser")
    for tag in clone(["script", "style", "nav"]):
        tag.decompose()
    description = "\n".join(line.strip() for line in clone.get_text("\n").splitlines() if line.strip())

    return {
        "title": title,
        "url": page_url,
        "description": description[:6000],
        "attachments": files,
    }


def parse_files_html(html: str, page_url: str) -> list[dict[str, Any]]:
    """Parse Ninova SinifDosyalari / DersDosyalari file & folder listings."""
    soup = BeautifulSoup(html, "html.parser")
    items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    rows = soup.select("table.veriListesi tr, table tr")
    for row in rows:
        cells = row.find_all("td")
        if not cells:
            continue
        link_el = row.find("a", href=True)
        if not link_el:
            continue
        href = str(link_el["href"]).strip()
        if not href or href.startswith("#") or href.lower().startswith("javascript:"):
            continue
        # Skip page chrome such as the logout link, and the root/parent folder links (?u123)
        parsed = urlparse(href)
        if not re.search(r"/(?:Sinif|Ders)Dosyalari/?$", parsed.path, re.I) or re.match(r"u\d+$", parsed.query):
            continue
        abs_url = urljoin(page_url, href)
        if abs_url in seen_urls:
            continue
        seen_urls.add(abs_url)

        name = _clean_text(link_el)
        if not name or name in ("..", "Üst Klasör"):
            continue

        row_html = str(row).lower()
        img = row.find("img")
        img_src = str(img.get("src") or "").lower() if img else ""
        is_folder = (
            "klasor" in img_src
            or "folder" in img_src
            or "klasor" in row_html
            or ("?g=" in href.lower() and not re.search(r"\.[a-z0-9]{2,5}$", name.lower()))
        )

        col_texts = [_clean_text(c) for c in cells]
        items.append(
            {
                "name": name,
                "kind": "folder" if is_folder else "file",
                "url": abs_url,
                "size": col_texts[1] if len(col_texts) > 1 else "",
                "modified": col_texts[2] if len(col_texts) > 2 else "",
            }
        )

    return items


class NinovaClient:
    """Client for ITU Ninova e-learning platform."""

    def __init__(self, session: ITUSession, base_url: str = NINOVA_BASE_URL) -> None:
        self.session = session
        self.base_url = base_url.rstrip("/")

    def list_courses(self) -> list[dict[str, Any]]:
        """List active term courses on Ninova."""
        url = f"{self.base_url}/Kampus1"
        resp = self.session.get(url)
        resp.raise_for_status()
        return parse_courses_html(resp.text, base_url=self.base_url)

    def get_announcements(
        self,
        *,
        course_url: str | None = None,
        limit: int = 20,
        full_text: bool = False,
    ) -> list[dict[str, Any]]:
        """Fetch global Ninova announcements or a specific course's announcements."""
        if course_url:
            root = _normalize_course_url(course_url, self.base_url)
            target = f"{root}/Duyurular"
        else:
            target = f"{self.base_url}/Kampus1"
        resp = self.session.get(target)
        resp.raise_for_status()
        announcements = parse_announcements_html(resp.text, str(resp.url), limit=limit)
        if full_text:
            for item in announcements:
                if "/Duyuru/" in item["url"] and (not item["body"] or item["body"].endswith("...")):
                    page = self.session.get(item["url"])
                    if page.status_code == 200:
                        item["body"] = parse_announcement_body(page.text) or item["body"]
        return announcements

    def list_assignments(self, course_url: str) -> list[dict[str, Any]]:
        """List assignments for a Ninova course."""
        root = _normalize_course_url(course_url, self.base_url)
        target = f"{root}/Odevler"
        resp = self.session.get(target)
        resp.raise_for_status()
        return parse_assignments_html(resp.text, str(resp.url))

    def get_assignment_detail(self, assignment_url: str) -> dict[str, Any]:
        """Get full details and attachment links for a specific Ninova assignment."""
        target = urljoin(self.base_url + "/", assignment_url)
        resp = self.session.get(target)
        resp.raise_for_status()
        return parse_assignment_detail_html(resp.text, str(resp.url))

    def list_files(
        self,
        course_url: str | None = None,
        *,
        section: str = "class",
        folder_url: str | None = None,
    ) -> list[dict[str, Any]]:
        """List files and subfolders in SinifDosyalari ('class') or DersDosyalari ('course')."""
        if folder_url:
            target = urljoin(self.base_url + "/", folder_url)
        elif course_url:
            root = _normalize_course_url(course_url, self.base_url)
            suffix = "DersDosyalari" if section.lower() in ("course", "ders") else "SinifDosyalari"
            target = f"{root}/{suffix}"
        else:
            raise ValueError("Either course_url or folder_url must be provided.")

        resp = self.session.get(target)
        resp.raise_for_status()
        return parse_files_html(resp.text, str(resp.url))

    def download_file(
        self,
        file_url: str,
        *,
        course_name: str | None = None,
        filename: str | None = None,
        dest_dir: str | None = None,
    ) -> dict[str, Any]:
        """Download a Ninova file to local disk and return its absolute path."""
        target = urljoin(self.base_url + "/", file_url)
        resp = self.session.stream_download(target)

        content_type = (resp.headers.get("content-type") or "application/octet-stream").split(";")[0].strip()
        resolved_name = (
            filename
            or _extract_filename_from_disposition(resp.headers.get("content-disposition"))
            or unquote(Path(urlparse(str(resp.url)).path).name)
            or "ninova_file"
        )
        base_dir = Path(dest_dir).expanduser() if dest_dir else (DEFAULT_DOWNLOAD_DIR / "Ninova")
        subdir = sanitize_filename(course_name, "General") if course_name else None
        out_path = resolve_download_path(base_dir, resolved_name, subdir=subdir)
        out_path.write_bytes(resp.content)

        return {
            "path": str(out_path),
            "filename": out_path.name,
            "size_bytes": len(resp.content),
            "content_type": content_type,
            "source_url": str(resp.url),
        }

    def get_course_overview(self, course_url: str) -> dict[str, Any]:
        """Fetch a course's main page navigation links and summary."""
        root = _normalize_course_url(course_url, self.base_url)
        resp = self.session.get(root)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        title = _clean_text(soup.select_one("h1, h2, .sinifBaslik, title"))
        sections: list[dict[str, str]] = []
        seen: set[str] = set()
        for a in soup.select(".menu a[href], .solMenu a[href], nav a[href]"):
            href = urljoin(str(resp.url), str(a["href"]))
            if root in href and href not in seen:
                seen.add(href)
                sections.append({"label": _clean_text(a), "url": href})
        return {
            "title": title,
            "url": root,
            "sections": sections,
            "announcements_url": f"{root}/Duyurular",
            "assignments_url": f"{root}/Odevler",
            "class_files_url": f"{root}/SinifDosyalari",
            "course_files_url": f"{root}/DersDosyalari",
        }
