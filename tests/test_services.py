"""Tests for Ninova, OBS/Kepler, and ITUMail modules."""

from __future__ import annotations

import email
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path

import httpx

from itu_antigravity.auth import CookieStore, Credentials, CredentialStore, ITUSession
from itu_antigravity.mail import ITUMailClient, decode_mime_header, extract_body_and_attachments
from itu_antigravity.ninova import (
    NinovaClient,
    parse_announcements_html,
    parse_assignment_detail_html,
    parse_assignments_html,
    parse_courses_html,
    parse_files_html,
)
from itu_antigravity.obs import OBSClient


class FakeCredStore(CredentialStore):
    def __init__(self) -> None:
        self._creds = Credentials("ogrenci21@itu.edu.tr", "secret")

    def load(self) -> Credentials:
        return self._creds

    def status(self) -> dict:
        return {"configured": True, "username": "ogrenci21", "backend": "test"}


class NinovaTests(unittest.TestCase):
    def test_parse_courses_and_files_and_download(self) -> None:
        kampus_html = """
        <div class="menuErisimAgaci">
          <ul>
            <li><a href="/Sinif/12345">BLG 335E - Analysis of Algorithms I</a></li>
            <li><a href="/Sinif/67890">MAT 271E - Probability and Statistics</a></li>
            <li><a href="/Sinif/12345/Duyurular">Duyurular</a></li>
          </ul>
        </div>
        """
        courses = parse_courses_html(kampus_html)
        self.assertEqual(len(courses), 2)
        self.assertEqual(courses[0]["id"], "12345")
        self.assertEqual(courses[0]["code"], "BLG 335E")
        self.assertEqual(courses[0]["class_files_url"], "https://ninova.itu.edu.tr/Sinif/12345/SinifDosyalari")

        files_html = """
        <table class="veriListesi">
          <tr><td><img src="/img/klasor.png"/><a href="/Sinif/12345/SinifDosyalari?g=10">Hafta 1 Slaytları</a></td><td>-</td><td>01.10.2026</td></tr>
          <tr><td><img src="/img/pdf.png"/><a href="/Sinif/12345/SinifDosyalari?d=99">lecture01.pdf</a></td><td>2.4 MB</td><td>01.10.2026</td></tr>
        </table>
        """
        files = parse_files_html(files_html, "https://ninova.itu.edu.tr/Sinif/12345/SinifDosyalari")
        self.assertEqual(len(files), 2)
        self.assertEqual(files[0]["kind"], "folder")
        self.assertEqual(files[1]["kind"], "file")
        self.assertEqual(files[1]["name"], "lecture01.pdf")

        # Download test with RFC 5987 Turkish filename
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                content=b"%PDF-1.4 fake pdf",
                headers={
                    "Content-Type": "application/pdf",
                    "Content-Disposition": "attachment; filename*=UTF-8''%C3%96dev_1.pdf",
                },
            )

        with tempfile.TemporaryDirectory() as tmp:
            with ITUSession(
                credential_store=FakeCredStore(),
                cookie_store=CookieStore(Path(tmp) / "cookies.json"),
                transport=httpx.MockTransport(handler),
            ) as session:
                client = NinovaClient(session)
                res = client.download_file(
                    "https://ninova.itu.edu.tr/Sinif/12345/SinifDosyalari?d=99",
                    course_name="BLG 335E",
                    dest_dir=tmp,
                )
                saved = Path(res["path"])
                self.assertTrue(saved.exists())
                self.assertEqual(saved.name, "Ödev_1.pdf")
                self.assertEqual(saved.read_bytes(), b"%PDF-1.4 fake pdf")

    def test_parse_announcements_and_assignments(self) -> None:
        ann_html = """
        <div class="duyuruGoruntuleme">
          <div class="duyuru-sinif-adi">BLG 335E</div>
          <h3 class="duyuruBaslik">Vize Sınavı Yeri</h3>
          <span class="duyuruTarih">15.11.2026</span>
          <div class="duyuruIcerik">Sınav BBF 3102 dersliğinde yapılacaktır.</div>
        </div>
        """
        anns = parse_announcements_html(ann_html, "https://ninova.itu.edu.tr/Kampus1")
        self.assertEqual(len(anns), 1)
        self.assertEqual(anns[0]["title"], "Vize Sınavı Yeri")
        self.assertEqual(anns[0]["course"], "BLG 335E")

        odev_html = """
        <table class="veriListesi">
          <tr><td><a href="/Sinif/12345/Odev/42">Homework 1</a></td><td>01.10.2026</td><td>15.10.2026 23:59</td><td>Teslim Edilmedi</td></tr>
        </table>
        """
        hw = parse_assignments_html(odev_html, "https://ninova.itu.edu.tr/Sinif/12345/Odevler")
        self.assertEqual(len(hw), 1)
        self.assertEqual(hw[0]["title"], "Homework 1")
        self.assertEqual(hw[0]["due_date"], "15.10.2026 23:59")

        detail_html = """
        <div class="odevDetay">
          <h2>Homework 1</h2>
          <p>Implement mergesort and quicksort.</p>
          <a href="/Sinif/12345/Odev/42/Dosya/hw1.pdf">hw1.pdf</a>
        </div>
        """
        detail = parse_assignment_detail_html(detail_html, "https://ninova.itu.edu.tr/Sinif/12345/Odev/42")
        self.assertEqual(detail["title"], "Homework 1")
        self.assertEqual(len(detail["attachments"]), 1)
        self.assertTrue(detail["attachments"][0]["url"].endswith("/hw1.pdf"))


class OBSTests(unittest.TestCase):
    def test_jwt_and_authenticated_json_profile(self) -> None:
        import base64

        fake_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.signature123"
        fake_pdf_b64 = base64.b64encode(b"%PDF-1.4 fake transcript").decode("ascii")

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url.endswith("/ogrenci/auth/jwt"):
                return httpx.Response(200, text=fake_jwt)
            if url.endswith("/api/ogrenci/KisiselBilgiler/"):
                self.assertEqual(request.headers.get("Authorization"), f"Bearer {fake_jwt}")
                return httpx.Response(200, json={"kisiselBilgiler": {"ad": "Adil", "soyad": "Test"}})
            if url.endswith("/api/ogrenci/OgrenciProgamListesi/"):
                return httpx.Response(
                    200,
                    json={"ogrenciProgramBilgiListesi": [{"ogrenciProgramId": 42, "programAdi": "Bilgisayar Müh."}]},
                )
            if url.endswith("/api/ogrenci/AkademikDurum/42"):
                return httpx.Response(200, json={"akademikDurum": {"gano": 3.45}})
            if url.endswith("/api/ogrenci/DanismanBilgi"):
                return httpx.Response(200, json={"ogrenciDanismanBilgiList": [{"ad": "Prof. Dr. X"}]})
            if url.endswith("/api/ogrenci/DonemListesi/"):
                return httpx.Response(
                    200,
                    json={"ogrenciDonemListesi": [{"akademikDonemId": 806, "akademikDonemAdi": "2026-2027 Güz"}]},
                )
            if url.endswith("/api/ogrenci/sinif/KayitliSinifListesi/806"):
                return httpx.Response(200, json={"kayitSinifResultList": [{"crn": "10101", "dersKodu": "BLG 335E"}]})
            if url.endswith("/api/ogrenci/Belgeler/TranskriptOnizleme"):
                return httpx.Response(200, json={"belgeAsByteArray": fake_pdf_b64})
            if "DersProgramSearch" in url:
                return httpx.Response(200, json=[{"crn": "10101", "dersKodu": "BLG 335E"}])
            return httpx.Response(404)

        with tempfile.TemporaryDirectory() as tmp:
            with ITUSession(
                credential_store=FakeCredStore(),
                cookie_store=CookieStore(Path(tmp) / "cookies.json"),
                transport=httpx.MockTransport(handler),
            ) as session:
                obs = OBSClient(session)
                prof = obs.get_profile()
                self.assertEqual(prof["format"], "json")
                self.assertEqual(prof["academic_status"][0]["status"]["gano"], 3.45)

                courses = obs.get_courses()
                self.assertEqual(courses["semester_id"], 806)
                self.assertEqual(courses["courses"][0]["crn"], "10101")

                tr = obs.get_transcript(dest_dir=tmp)
                self.assertTrue(Path(tr["path"]).exists())
                self.assertEqual(Path(tr["path"]).read_bytes(), b"%PDF-1.4 fake transcript")

                pub = obs.search_public_course_schedule("BLG")
                self.assertEqual(pub["department"], "BLG")
                self.assertEqual(pub["data"][0]["crn"], "10101")

                with self.assertRaises(ValueError):
                    obs.inspect_endpoint("https://evil.example.com/steal")


class MailTests(unittest.TestCase):
    def test_mime_decode_and_body_and_send_confirmation_guard(self) -> None:
        self.assertEqual(decode_mime_header("=?UTF-8?B?xLBUw5wgRHV5dXJ1?="), "İTÜ Duyuru")

        msg = EmailMessage()
        msg["Subject"] = "BLG 335E Ödev"
        msg["From"] = "hoca@itu.edu.tr"
        msg["To"] = "ogrenci21@itu.edu.tr"
        msg.set_content("Merhaba, ekteki PDF dosyasını inceleyin.")
        msg.add_attachment(b"hello pdf", maintype="application", subtype="pdf", filename="odev.pdf")

        parsed = email.message_from_bytes(msg.as_bytes())
        body, attachments = extract_body_and_attachments(parsed)
        self.assertIn("ekteki PDF", body)
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments[0]["filename"], "odev.pdf")

        # Safety guard: confirm=False must NOT send
        client = ITUMailClient(credential_store=FakeCredStore())
        res = client.send_message(
            to="hoca@itu.edu.tr",
            subject="Soru",
            body="Merhaba hocam",
            confirm=False,
        )
        self.assertEqual(res["status"], "confirmation_required")
        self.assertEqual(res["preview"]["to"], ["hoca@itu.edu.tr"])


if __name__ == "__main__":
    unittest.main()
