"""Tests for MCP JSON-RPC 2.0 server and Antigravity plugin manifest."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from itu_antigravity.auth import Credentials, CredentialStore
from itu_antigravity.mail import ITUMailClient
from itu_antigravity.server import TOOLS, ITUMCPServer

REPO_ROOT = Path(__file__).resolve().parents[1]


class FakeCredStore(CredentialStore):
    def load(self) -> Credentials:
        return Credentials("ogrenci21@itu.edu.tr", "secret")

    def status(self) -> dict:
        return {"configured": True, "username": "ogrenci21", "backend": "test"}


class MCPServerTests(unittest.TestCase):
    def test_mcp_handshake_and_tools_list(self) -> None:
        server = ITUMCPServer(credential_store=FakeCredStore())
        init_resp = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26", "clientInfo": {"name": "test"}},
            }
        )
        assert init_resp is not None
        self.assertEqual(init_resp["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "itu-campus")

        # Notification returns None
        self.assertIsNone(
            server.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )

        tools_resp = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert tools_resp is not None
        tool_names = [t["name"] for t in tools_resp["result"]["tools"]]
        self.assertEqual(len(tool_names), len(TOOLS))
        self.assertIn("ninova_download_file", tool_names)
        self.assertIn("obs_get_schedule", tool_names)
        self.assertIn("mail_send", tool_names)

    def test_mcp_tool_call_auth_status_and_mail_preview(self) -> None:
        creds = FakeCredStore()
        server = ITUMCPServer(
            credential_store=creds,
            mail_client=ITUMailClient(credential_store=creds),
        )

        status_resp = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "itu_auth_status", "arguments": {}},
            }
        )
        assert status_resp is not None
        self.assertFalse(status_resp["result"]["isError"])
        payload = json.loads(status_resp["result"]["content"][0]["text"])
        self.assertTrue(payload["configured"])

        send_resp = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "mail_send",
                    "arguments": {
                        "to": "hoca@itu.edu.tr",
                        "subject": "Test",
                        "body": "Body",
                    },
                },
            }
        )
        assert send_resp is not None
        self.assertFalse(send_resp["result"]["isError"])
        send_payload = json.loads(send_resp["result"]["content"][0]["text"])
        self.assertEqual(send_payload["status"], "confirmation_required")

        unknown_resp = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "nonexistent_tool", "arguments": {}},
            }
        )
        assert unknown_resp is not None
        self.assertTrue(unknown_resp["result"]["isError"])

    def test_plugin_manifest_and_assets_valid(self) -> None:
        manifest = json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "itu")
        self.assertEqual(len(manifest["suggestedPrompts"]), 3)
        self.assertTrue((REPO_ROOT / manifest["logo"]).is_file())

        mcp_cfg = json.loads((REPO_ROOT / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertIn("itu-campus", mcp_cfg["mcpServers"])

        self.assertTrue((REPO_ROOT / "skills" / "itu" / "SKILL.md").is_file())
        self.assertTrue((REPO_ROOT / "rules" / "AGENTS.md").is_file())


if __name__ == "__main__":
    unittest.main()
