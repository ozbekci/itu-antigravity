"""Tests for registering the server with AI clients. Never touches the real home folder."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from itu_mcp import clients
from itu_mcp.clients import InstallError, ServerSpec, build_spec, codex_toml, install

SPEC = ServerSpec("/opt/itü mcp/itu-mcp", (), {"ITU_ENABLE_MAIL_SEND": "1"})


class ClientInstallTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"APPDATA": str(self.home / "AppData")})
        env.start()
        self.addCleanup(env.stop)
        for name in ("CODEX_HOME", "XDG_CONFIG_HOME"):
            os.environ.pop(name, None)

    def test_json_clients_keep_other_settings_and_back_up(self) -> None:
        path = self.home / ".cursor" / "mcp.json"
        path.parent.mkdir()
        original = '{"theme": "koyu", "mcpServers": {"other": {"command": "x"}}}'
        path.write_text(original, encoding="utf-8")
        path.chmod(0o600)

        install("cursor", SPEC, self.home)
        install("cursor", SPEC, self.home)

        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["theme"], "koyu")
        self.assertEqual(set(data["mcpServers"]), {"other", "itu-campus"})
        self.assertEqual(data["mcpServers"]["itu-campus"], SPEC.as_json())
        self.assertTrue(path.with_name("mcp.json.bak").exists())
        if os.name == "posix":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_unreadable_json_is_left_alone(self) -> None:
        path = self.home / ".cursor" / "mcp.json"
        path.parent.mkdir()
        for text in ('{"a": 1, // yorum\n}', "[]", '{"mcpServers": []}'):
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(InstallError):
                install("cursor", SPEC, self.home)
            self.assertEqual(path.read_text(encoding="utf-8"), text)

    def test_vscode_uses_its_own_format(self) -> None:
        entry = json.loads(Path(install("vscode", SPEC, self.home)).read_text(encoding="utf-8"))
        self.assertEqual(entry["servers"]["itu-campus"]["type"], "stdio")

    def test_claude_desktop(self) -> None:
        path = Path(install("claude-desktop", SPEC, self.home))
        self.assertEqual(path.name, "claude_desktop_config.json")
        self.assertIn("itu-campus", json.loads(path.read_text(encoding="utf-8"))["mcpServers"])

    def test_codex_replaces_only_its_own_tables(self) -> None:
        path = self.home / ".codex" / "config.toml"
        path.parent.mkdir()
        path.write_text(
            'model = "x"  # not\n\n[mcp_servers.itu-campus]\ncommand = "old"\n\n'
            '[mcp_servers.itu-campus.env]\nOLD = "1"\n\n[mcp_servers.itu-campus-2]\ncommand = "keep"\n',
            encoding="utf-8",
        )
        install("codex", SPEC, self.home)
        once = path.read_text(encoding="utf-8")
        install("codex", SPEC, self.home)
        self.assertEqual(path.read_text(encoding="utf-8"), once)
        self.assertIn('model = "x"  # not', once)
        self.assertIn('[mcp_servers.itu-campus-2]\ncommand = "keep"', once)
        self.assertNotIn("old", once)
        self.assertNotIn("OLD", once)

    def test_codex_output_is_valid_toml(self) -> None:
        try:
            import tomllib
        except ImportError:
            self.skipTest("tomllib needs Python 3.11+")
        spec = ServerSpec('C:\\Kullanıcı "a"\\itu-mcp.exe', ("-m", "x"), {"A": "1"})
        server = tomllib.loads(codex_toml(spec))["mcp_servers"]["itu-campus"]
        self.assertEqual(server, {"command": spec.command, "args": ["-m", "x"], "env": {"A": "1"}})

    def test_antigravity_gets_the_plugin_bundle(self) -> None:
        plugin = Path(install("antigravity", SPEC, self.home))
        manifest = json.loads((plugin / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "itu")
        self.assertTrue((plugin / manifest["logo"]).is_file())
        self.assertTrue((plugin / "rules" / "AGENTS.md").is_file())
        self.assertTrue((plugin / "skills" / "itu" / "SKILL.md").is_file())
        config = json.loads((plugin / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["mcpServers"]["itu-campus"]["command"], SPEC.command)

    def test_claude_code_uses_its_cli(self) -> None:
        done = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(clients.shutil, "which", return_value="/bin/claude"), mock.patch.object(
            clients.subprocess, "run", return_value=done
        ) as run:
            install("claude-code", SPEC, self.home)
        self.assertEqual(
            run.call_args.args[0],
            ["/bin/claude", "mcp", "add", "itu-campus", "--scope", "user",
             "--env", "ITU_ENABLE_MAIL_SEND=1", "--", SPEC.command],
        )
        with mock.patch.object(clients.shutil, "which", return_value=None):
            with self.assertRaises(InstallError):
                install("claude-code", SPEC, self.home)

    def test_mail_sending_is_opt_in(self) -> None:
        self.assertNotIn("ITU_ENABLE_MAIL_SEND", build_spec().env)
        self.assertEqual(build_spec(enable_mail_send=True).env["ITU_ENABLE_MAIL_SEND"], "1")


if __name__ == "__main__":
    unittest.main()
