"""Configuration, endpoints, and safe filesystem helpers for itu-mcp."""

from __future__ import annotations

import os
import re
from pathlib import Path

APP_NAME = "itu-mcp"
KEYCHAIN_SERVICE = "itu-mcp"

# Name the project had before 0.2.0. Logins and cookies saved under it keep working.
LEGACY_APP_NAME = "itu-antigravity"
LEGACY_KEYCHAIN_SERVICE = "itu-antigravity"


def default_config_dir(home: Path) -> Path:
    """Return the config folder, reusing the pre-rename one if only that exists."""
    current = home / ".config" / APP_NAME
    legacy = home / ".config" / LEGACY_APP_NAME
    return legacy if legacy.is_dir() and not current.exists() else current


CONFIG_DIR = Path(
    os.environ.get("ITU_CONFIG_DIR") or default_config_dir(Path.home())
).expanduser()
COOKIE_FILE = CONFIG_DIR / "cookies.json"
PROFILE_FILE = CONFIG_DIR / "profile.json"

DEFAULT_DOWNLOAD_DIR = Path(
    os.environ.get("ITU_DOWNLOAD_DIR", str(Path.home() / "Documents" / "ITU"))
).expanduser()

# ITU Service URLs
GIRIS_HOST = os.environ.get("ITU_GIRIS_HOST", "girisv3.itu.edu.tr")
NINOVA_BASE_URL = os.environ.get("ITU_NINOVA_URL", "https://ninova.itu.edu.tr").rstrip("/")
OBS_BASE_URL = os.environ.get("ITU_OBS_URL", "https://obs.itu.edu.tr").rstrip("/")
KEPLER_BASE_URL = os.environ.get("ITU_KEPLER_URL", "https://kepler-beta.itu.edu.tr").rstrip("/")

# ITU Mail settings
IMAP_HOST = os.environ.get("ITU_IMAP_HOST", "imap.itu.edu.tr")
IMAP_PORT = int(os.environ.get("ITU_IMAP_PORT", "993"))
SMTP_HOST = os.environ.get("ITU_SMTP_HOST", "smtp.itu.edu.tr")
SMTP_PORT = int(os.environ.get("ITU_SMTP_PORT", "587"))
SMTP_USE_SSL = os.environ.get("ITU_SMTP_SSL", "false").lower() in ("1", "true", "yes")

# Agents set mail_send's `confirm` flag themselves, so sending is opt-in.
MAIL_SEND_ENV = "ITU_ENABLE_MAIL_SEND"


def mail_send_enabled() -> bool:
    """Whether the user has opted in to letting agents send email."""
    return os.environ.get(MAIL_SEND_ENV, "").strip().lower() in ("1", "true", "yes")


# OBS can take over 20 seconds to answer, notably for the final exam calendar.
HTTP_TIMEOUT = float(os.environ.get("ITU_HTTP_TIMEOUT", "60"))
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def ensure_secure_dir(path: Path) -> Path:
    """Create a directory with owner-only permissions (0700)."""
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def sanitize_filename(name: str, fallback: str = "file") -> str:
    """Sanitize a filename or folder segment to prevent path traversal and invalid chars."""
    # Strip any directory separators
    base = Path(name).name.strip()
    # Replace control chars and unsafe characters
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", base)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned or cleaned in (".", ".."):
        return fallback
    return cleaned[:200]


def resolve_download_path(
    base_dir: Path,
    filename: str,
    subdir: str | None = None,
) -> Path:
    """Resolve a safe download path strictly inside base_dir."""
    root = base_dir.expanduser().resolve()
    target_dir = root
    if subdir:
        safe_parts = [sanitize_filename(part, "item") for part in Path(subdir).parts if part not in ("", "/", "\\", ".", "..")]
        if safe_parts:
            target_dir = root.joinpath(*safe_parts)
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = sanitize_filename(filename, "download.bin")
    candidate = (target_dir / safe_name).resolve()
    if root not in candidate.parents and candidate != root:
        raise ValueError("Refusing to write outside download root.")
    return candidate
