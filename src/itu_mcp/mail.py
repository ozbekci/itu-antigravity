"""ITUMail client using standard IMAP (SSL) and SMTP (STARTTLS/SSL)."""

from __future__ import annotations

import email
import imaplib
import mimetypes
import re
import smtplib
import ssl
from email.header import decode_header, make_header
from email.message import EmailMessage, Message
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from .auth import AuthenticationError, Credentials, CredentialStore, ITUError
from .config import (
    DEFAULT_DOWNLOAD_DIR,
    IMAP_HOST,
    IMAP_PORT,
    SMTP_HOST,
    SMTP_PORT,
    SMTP_USE_SSL,
    resolve_download_path,
)


def decode_mime_header(raw: str | None) -> str:
    """Decode RFC 2047 MIME-encoded email headers safely."""
    if not raw:
        return ""
    try:
        return str(make_header(decode_header(raw))).strip()
    except Exception:
        return str(raw).strip()


def _decode_payload(part: Message) -> str:
    payload = part.get_payload(decode=True)
    if not isinstance(payload, bytes):
        return str(payload or "")
    charset = part.get_content_charset() or "utf-8"
    for enc in (charset, "utf-8", "iso-8859-9", "windows-1254", "latin-1"):
        try:
            return payload.decode(enc, errors="replace")
        except LookupError:
            continue
    return payload.decode("utf-8", errors="replace")


def extract_body_and_attachments(msg: Message) -> tuple[str, list[dict[str, Any]]]:
    """Extract clean readable text body and attachment metadata from an email Message."""
    plain_parts: list[str] = []
    html_parts: list[str] = []
    attachments: list[dict[str, Any]] = []

    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            disposition = (part.get_content_disposition() or "").lower()
            filename = decode_mime_header(part.get_filename())
            content_type = part.get_content_type()

            if disposition == "attachment" or filename:
                raw_bytes = part.get_payload(decode=True) or b""
                attachments.append(
                    {
                        "index": len(attachments),
                        "filename": filename or f"attachment_{len(attachments)}",
                        "content_type": content_type,
                        "size_bytes": len(raw_bytes),
                    }
                )
            elif content_type == "text/plain":
                plain_parts.append(_decode_payload(part))
            elif content_type == "text/html":
                html_parts.append(_decode_payload(part))
    else:
        content_type = msg.get_content_type()
        if content_type == "text/html":
            html_parts.append(_decode_payload(msg))
        else:
            plain_parts.append(_decode_payload(msg))

    if plain_parts:
        body = "\n".join(p.strip() for p in plain_parts if p.strip())
    elif html_parts:
        soup = BeautifulSoup("\n".join(html_parts), "html.parser")
        for tag in soup(["script", "style"]):
            tag.decompose()
        lines = [line.strip() for line in soup.get_text("\n").splitlines() if line.strip()]
        body = "\n".join(lines)
    else:
        body = ""

    return body, attachments


def _quote_imap_search(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


class ITUMailClient:
    """IMAP/SMTP client for @itu.edu.tr mailboxes."""

    def __init__(
        self,
        credential_store: CredentialStore | None = None,
        imap_host: str = IMAP_HOST,
        imap_port: int = IMAP_PORT,
        smtp_host: str = SMTP_HOST,
        smtp_port: int = SMTP_PORT,
        smtp_use_ssl: bool = SMTP_USE_SSL,
    ) -> None:
        self.credential_store = credential_store or CredentialStore()
        self.imap_host = imap_host
        self.imap_port = imap_port
        self.smtp_host = smtp_host
        self.smtp_port = smtp_port
        self.smtp_use_ssl = smtp_use_ssl

    def _creds(self) -> Credentials:
        return self.credential_store.load()

    def _connect_imap(self) -> imaplib.IMAP4_SSL:
        creds = self._creds()
        ctx = ssl.create_default_context()
        try:
            conn = imaplib.IMAP4_SSL(self.imap_host, self.imap_port, ssl_context=ctx)
        except OSError as exc:
            raise ITUError(
                f"Could not connect to ITU IMAP server {self.imap_host}:{self.imap_port}: {exc}"
            ) from exc

        # Try full @itu.edu.tr first, fall back to short username if server prefers it
        last_err: Exception | None = None
        for login_user in dict.fromkeys((creds.email, creds.short_username)):
            try:
                conn.login(login_user, creds.password)
                return conn
            except imaplib.IMAP4.error as exc:
                last_err = exc
        try:
            conn.logout()
        except Exception:
            pass
        raise AuthenticationError(f"ITUMail IMAP authentication failed: {last_err}")

    def list_folders(self) -> list[dict[str, str]]:
        """List available IMAP folders."""
        conn = self._connect_imap()
        try:
            status, rows = conn.list()
            if status != "OK" or not rows:
                return []
            folders: list[dict[str, str]] = []
            for row in rows:
                if not row:
                    continue
                text = row.decode("utf-8", errors="replace") if isinstance(row, bytes) else str(row)
                match = re.match(r'\((?P<flags>[^)]*)\)\s+"(?P<delim>[^"]*)"\s+(?P<name>.+)', text)
                if match:
                    name = match.group("name").strip().strip('"')
                    folders.append({"name": name, "flags": match.group("flags")})
                else:
                    folders.append({"name": text.strip(), "flags": ""})
            return folders
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    def _fetch_headers_for_uids(
        self,
        conn: imaplib.IMAP4_SSL,
        uids: list[str],
    ) -> list[dict[str, Any]]:
        if not uids:
            return []
        messages: list[dict[str, Any]] = []
        # Fetch newest first
        for uid in reversed(uids):
            status, data = conn.uid(
                "fetch",
                uid,
                "(FLAGS RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE MESSAGE-ID)])",
            )
            if status != "OK" or not data:
                continue
            header_bytes = b""
            flags_raw = ""
            size_bytes = 0
            for item in data:
                if isinstance(item, tuple):
                    meta = item[0].decode("utf-8", errors="replace") if isinstance(item[0], bytes) else str(item[0])
                    flags_raw = meta
                    size_match = re.search(r"RFC822\.SIZE\s+(\d+)", meta)
                    if size_match:
                        size_bytes = int(size_match.group(1))
                    header_bytes = item[1] if isinstance(item[1], bytes) else b""
                    break
            msg = email.message_from_bytes(header_bytes)
            messages.append(
                {
                    "uid": uid,
                    "subject": decode_mime_header(msg.get("Subject")) or "(Konu yok)",
                    "from": decode_mime_header(msg.get("From")),
                    "to": decode_mime_header(msg.get("To")),
                    "date": decode_mime_header(msg.get("Date")),
                    "is_unread": "\\Seen" not in flags_raw,
                    "size_bytes": size_bytes,
                }
            )
        return messages

    def list_messages(
        self,
        *,
        folder: str = "INBOX",
        unread_only: bool = False,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """List recent emails in a folder."""
        limit = max(1, min(limit, 100))
        conn = self._connect_imap()
        try:
            status, _ = conn.select(folder, readonly=True)
            if status != "OK":
                raise ITUError(f"Could not open mailbox folder: {folder}")
            criteria = "UNSEEN" if unread_only else "ALL"
            status, data = conn.uid("search", None, criteria)
            if status != "OK" or not data or not data[0]:
                return []
            all_uids = data[0].decode("ascii", errors="ignore").split()
            recent_uids = all_uids[-limit:]
            return self._fetch_headers_for_uids(conn, recent_uids)
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    def search_messages(
        self,
        *,
        query: str | None = None,
        sender: str | None = None,
        subject: str | None = None,
        unread_only: bool = False,
        since: str | None = None,
        folder: str = "INBOX",
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Search emails using IMAP criteria (since format: DD-Mon-YYYY, e.g. 01-Oct-2026)."""
        limit = max(1, min(limit, 100))
        conn = self._connect_imap()
        try:
            status, _ = conn.select(folder, readonly=True)
            if status != "OK":
                raise ITUError(f"Could not open mailbox folder: {folder}")

            criteria_parts: list[str] = []
            if unread_only:
                criteria_parts.append("UNSEEN")
            if sender:
                criteria_parts.extend(["FROM", _quote_imap_search(sender)])
            if subject:
                criteria_parts.extend(["SUBJECT", _quote_imap_search(subject)])
            if query:
                criteria_parts.extend(["TEXT", _quote_imap_search(query)])
            if since:
                criteria_parts.extend(["SINCE", since])
            if not criteria_parts:
                criteria_parts.append("ALL")

            status, data = conn.uid("search", None, *criteria_parts)
            if status != "OK" or not data or not data[0]:
                return []
            all_uids = data[0].decode("ascii", errors="ignore").split()
            return self._fetch_headers_for_uids(conn, all_uids[-limit:])
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    def _fetch_full_message(self, uid: str, folder: str = "INBOX") -> Message:
        conn = self._connect_imap()
        try:
            status, _ = conn.select(folder, readonly=True)
            if status != "OK":
                raise ITUError(f"Could not open mailbox folder: {folder}")
            status, data = conn.uid("fetch", str(uid), "(BODY.PEEK[])")
            if status != "OK" or not data:
                raise ITUError(f"Message UID {uid} not found in {folder}.")
            for item in data:
                if isinstance(item, tuple) and isinstance(item[1], bytes):
                    return email.message_from_bytes(item[1])
            raise ITUError(f"Empty message payload for UID {uid}.")
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    def read_message(self, uid: str, *, folder: str = "INBOX") -> dict[str, Any]:
        """Read full email content and list attachments (without marking as read)."""
        msg = self._fetch_full_message(uid, folder=folder)
        body, attachments = extract_body_and_attachments(msg)
        return {
            "uid": str(uid),
            "folder": folder,
            "subject": decode_mime_header(msg.get("Subject")) or "(Konu yok)",
            "from": decode_mime_header(msg.get("From")),
            "to": decode_mime_header(msg.get("To")),
            "cc": decode_mime_header(msg.get("Cc")),
            "date": decode_mime_header(msg.get("Date")),
            "body": body,
            "attachments": attachments,
        }

    def download_attachment(
        self,
        uid: str,
        *,
        filename: str | None = None,
        attachment_index: int = 0,
        folder: str = "INBOX",
        dest_dir: str | None = None,
    ) -> dict[str, Any]:
        """Download an email attachment to local disk and return its path."""
        msg = self._fetch_full_message(uid, folder=folder)
        found: list[tuple[str, str, bytes]] = []
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            disposition = (part.get_content_disposition() or "").lower()
            part_name = decode_mime_header(part.get_filename())
            if disposition == "attachment" or part_name:
                raw = part.get_payload(decode=True) or b""
                found.append((part_name or f"attachment_{len(found)}", part.get_content_type(), raw))

        if not found:
            raise ITUError(f"Message UID {uid} has no attachments.")

        selected: tuple[str, str, bytes] | None = None
        if filename:
            for item in found:
                if item[0].lower() == filename.lower():
                    selected = item
                    break
            if selected is None:
                available = ", ".join(item[0] for item in found)
                raise ITUError(f"Attachment '{filename}' not found. Available: {available}")
        else:
            if attachment_index < 0 or attachment_index >= len(found):
                raise ITUError(f"Invalid attachment_index {attachment_index}; message has {len(found)} attachment(s).")
            selected = found[attachment_index]

        att_name, content_type, raw_bytes = selected
        base_dir = Path(dest_dir).expanduser() if dest_dir else (DEFAULT_DOWNLOAD_DIR / "Mail")
        out_path = resolve_download_path(base_dir, att_name, subdir=f"uid_{uid}")
        out_path.write_bytes(raw_bytes)
        return {
            "path": str(out_path),
            "filename": out_path.name,
            "content_type": content_type,
            "size_bytes": len(raw_bytes),
            "uid": str(uid),
        }

    def send_message(
        self,
        *,
        to: list[str] | str,
        subject: str,
        body: str,
        cc: list[str] | str | None = None,
        reply_to: str | None = None,
        attachment_paths: list[str] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Send an email via ITU SMTP. Requires confirm=True to actually transmit."""
        to_list = [to] if isinstance(to, str) else list(to)
        to_list = [addr.strip() for addr in to_list if addr.strip()]
        if not to_list:
            raise ValueError("At least one recipient in 'to' is required.")

        cc_list: list[str] = []
        if isinstance(cc, str) and cc.strip():
            cc_list = [addr.strip() for addr in cc.split(",") if addr.strip()]
        elif isinstance(cc, list):
            cc_list = [addr.strip() for addr in cc if addr.strip()]

        creds = self._creds()
        preview = {
            "from": creds.email,
            "to": to_list,
            "cc": cc_list,
            "subject": subject,
            "body_preview": body[:500],
            "attachments": attachment_paths or [],
        }

        if not confirm:
            return {
                "status": "confirmation_required",
                "message": (
                    "Email was NOT sent because confirm=True was not set. "
                    "Show this preview to the user and re-call mail_send with "
                    "confirm=True only after they explicitly approve."
                ),
                "preview": preview,
            }

        msg = EmailMessage()
        msg["From"] = creds.email
        msg["To"] = ", ".join(to_list)
        if cc_list:
            msg["Cc"] = ", ".join(cc_list)
        if reply_to:
            msg["Reply-To"] = reply_to
        msg["Subject"] = subject
        msg.set_content(body)

        for att in attachment_paths or []:
            att_path = Path(att).expanduser().resolve()
            if not att_path.is_file():
                raise ITUError(f"Attachment file does not exist: {att_path}")
            mime_type, _ = mimetypes.guess_type(str(att_path))
            maintype, subtype = (mime_type or "application/octet-stream").split("/", 1)
            msg.add_attachment(
                att_path.read_bytes(),
                maintype=maintype,
                subtype=subtype,
                filename=att_path.name,
            )

        ctx = ssl.create_default_context()
        all_recipients = to_list + cc_list
        try:
            if self.smtp_use_ssl or self.smtp_port == 465:
                with smtplib.SMTP_SSL(self.smtp_host, self.smtp_port, context=ctx, timeout=30) as server:
                    server.login(creds.email, creds.password)
                    server.send_message(msg, from_addr=creds.email, to_addrs=all_recipients)
            else:
                with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=30) as server:
                    server.ehlo()
                    server.starttls(context=ctx)
                    server.ehlo()
                    server.login(creds.email, creds.password)
                    server.send_message(msg, from_addr=creds.email, to_addrs=all_recipients)
        except smtplib.SMTPAuthenticationError as exc:
            raise AuthenticationError(f"ITUMail SMTP authentication failed: {exc}") from exc
        except (smtplib.SMTPException, OSError) as exc:
            raise ITUError(f"Failed to send email via {self.smtp_host}:{self.smtp_port}: {exc}") from exc

        return {
            "status": "sent",
            "from": creds.email,
            "to": to_list,
            "cc": cc_list,
            "subject": subject,
        }
