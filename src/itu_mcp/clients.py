"""Register the ITU MCP server with AI clients (Claude, Cursor, VS Code, Codex, Antigravity)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from importlib.resources import as_file, files
from pathlib import Path
from typing import Any, Callable

from .config import MAIL_SEND_ENV

SERVER_NAME = "itu-campus"


class InstallError(Exception):
    """Raised when a client's configuration could not be updated."""


@dataclass(frozen=True)
class ServerSpec:
    """How a client should launch the server."""

    command: str
    args: tuple[str, ...]
    env: dict[str, str]

    def as_json(self) -> dict[str, Any]:
        entry: dict[str, Any] = {"command": self.command, "args": list(self.args)}
        if self.env:
            entry["env"] = dict(self.env)
        return entry


def build_spec(enable_mail_send: bool = False) -> ServerSpec:
    """Describe this installation using absolute paths, since GUI apps do not share the shell PATH."""
    env: dict[str, str] = {}
    if sys.platform == "win32":
        env["PYTHONUTF8"] = "1"
    if enable_mail_send:
        env[MAIL_SEND_ENV] = "1"

    # Not resolved: a venv's python is a symlink to the system one.
    script = Path(sys.executable).parent / ("itu-mcp.exe" if sys.platform == "win32" else "itu-mcp")
    if script.is_file():
        return ServerSpec(str(script), (), env)
    return ServerSpec(sys.executable, ("-m", "itu_mcp", "mcp"), env)


def _app_support(home: Path) -> Path:
    if sys.platform == "darwin":
        return home / "Library" / "Application Support"
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    return Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")


def _write_config(path: Path, text: str) -> None:
    """Replace a config file atomically, keeping a .bak copy of the previous one."""
    target = path.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".itu-mcp.tmp")
    if target.exists():
        shutil.copy2(target, target.with_name(target.name + ".bak"))
        # Start from a copy so the file keeps its permissions.
        shutil.copy2(target, tmp)
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, target)


def _install_json(path: Path, key: str, entry: dict[str, Any]) -> str:
    data: Any = {}
    if path.exists():
        raw = path.read_text(encoding="utf-8-sig")
        if raw.strip():
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise InstallError(
                    f"{path} düz JSON olarak okunamadı ({exc}); dosyaya dokunulmadı. "
                    "`itu-mcp config` çıktısını elle ekleyin."
                ) from exc
    if not isinstance(data, dict) or not isinstance(data.get(key, {}), dict):
        raise InstallError(f"{path} beklenen biçimde değil; dosyaya dokunulmadı.")
    data.setdefault(key, {})[SERVER_NAME] = entry
    _write_config(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return str(path)


def codex_toml(spec: ServerSpec) -> str:
    # JSON strings and string arrays are also valid TOML.
    def dump(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False)

    lines = [
        f"[mcp_servers.{SERVER_NAME}]",
        f"command = {dump(spec.command)}",
        f"args = {dump(list(spec.args))}",
    ]
    if spec.env:
        lines += ["", f"[mcp_servers.{SERVER_NAME}.env]"]
        lines += [f"{name} = {dump(value)}" for name, value in spec.env.items()]
    return "\n".join(lines) + "\n"


def _strip_codex_section(text: str) -> str:
    """Drop our own tables from a Codex config, leaving every other line as it was."""
    ours = re.compile(rf'^\s*\[\s*mcp_servers\s*\.\s*"?{re.escape(SERVER_NAME)}"?\s*(\.[^\]]*)?\]')
    kept: list[str] = []
    skipping = False
    for line in text.splitlines(keepends=True):
        if re.match(r"^\s*\[", line):
            skipping = bool(ours.match(line))
        if not skipping:
            kept.append(line)
    return "".join(kept)


def _install_codex(home: Path, spec: ServerSpec) -> str:
    path = Path(os.environ.get("CODEX_HOME") or home / ".codex") / "config.toml"
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    rest = _strip_codex_section(existing).rstrip()
    _write_config(path, (rest + "\n\n" if rest else "") + codex_toml(spec))
    return str(path)


def _install_claude_code(_home: Path, spec: ServerSpec) -> str:
    claude = shutil.which("claude")
    if claude is None:
        raise InstallError("`claude` komutu bulunamadı. Önce Claude Code'u kurun.")
    # `mcp add` refuses to overwrite; removing fails harmlessly on a first install.
    subprocess.run(
        [claude, "mcp", "remove", SERVER_NAME, "--scope", "user"],
        capture_output=True,
        text=True,
    )
    cmd = [claude, "mcp", "add", SERVER_NAME, "--scope", "user"]
    for name, value in spec.env.items():
        cmd += ["--env", f"{name}={value}"]
    cmd += ["--", spec.command, *spec.args]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise InstallError(f"claude mcp add başarısız: {(result.stderr or result.stdout).strip()}")
    return "Claude Code (user scope)"


def _install_antigravity(home: Path, spec: ServerSpec) -> str:
    plugin_dir = home / ".gemini" / "config" / "plugins" / "itu"
    with as_file(files("itu_mcp") / "antigravity") as bundle:
        shutil.copytree(
            bundle,
            plugin_dir,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(".DS_Store"),
        )
    _install_json(plugin_dir / "mcp_config.json", "mcpServers", spec.as_json())
    return str(plugin_dir)


def _install_claude_desktop(home: Path, spec: ServerSpec) -> str:
    path = _app_support(home) / "Claude" / "claude_desktop_config.json"
    return _install_json(path, "mcpServers", spec.as_json())


def _install_cursor(home: Path, spec: ServerSpec) -> str:
    return _install_json(home / ".cursor" / "mcp.json", "mcpServers", spec.as_json())


def _install_vscode(home: Path, spec: ServerSpec) -> str:
    path = _app_support(home) / "Code" / "User" / "mcp.json"
    return _install_json(path, "servers", {"type": "stdio", **spec.as_json()})


CLIENTS: dict[str, Callable[[Path, ServerSpec], str]] = {
    "claude-code": _install_claude_code,
    "claude-desktop": _install_claude_desktop,
    "cursor": _install_cursor,
    "vscode": _install_vscode,
    "codex": _install_codex,
    "antigravity": _install_antigravity,
}


def install(client: str, spec: ServerSpec, home: Path | None = None) -> str:
    """Register the server with a client and return where it was written."""
    try:
        return CLIENTS[client](home or Path.home(), spec)
    except OSError as exc:
        raise InstallError(f"{client} ayarı yazılamadı: {exc}") from exc


def generic_config(spec: ServerSpec) -> str:
    """The mcpServers JSON most other MCP clients accept."""
    return json.dumps({"mcpServers": {SERVER_NAME: spec.as_json()}}, ensure_ascii=False, indent=2)
