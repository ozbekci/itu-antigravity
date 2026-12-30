"""Tests for the MCP JSON-RPC 2.0 server."""

from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from itu_mcp.auth import Credentials, CredentialStore
from itu_mcp.mail import ITUMailClient
from itu_mcp.server import TOOLS, ITUMCPServer


class FakeCredStore(CredentialStore):
    def load(self) -> Credentials:
        return Credentials("ogrenci21@itu.edu.tr", "secret")

    def status(self) -> dict:
        return {"configured": True, "username": "ogrenci21", "backend": "test"}


class MCPServerTests(unittest.TestCase):
    def setUp(self) -> None:
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("ITU_ENABLE_MAIL_SEND", None)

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
        self.assertEqual(len(tool_names), len(TOOLS) - 1)
        self.assertIn("ninova_download_file", tool_names)
        self.assertIn("obs_get_schedule", tool_names)
        self.assertNotIn("mail_send", tool_names)

    def test_instructions_reach_every_client(self) -> None:
        server = ITUMCPServer(credential_store=FakeCredStore())
        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        off = server.handle_request(init)
        assert off is not None
        self.assertIn("Never ask for the user's ITU password", off["result"]["instructions"])
        self.assertIn("turned off", off["result"]["instructions"])
        os.environ["ITU_ENABLE_MAIL_SEND"] = "1"
        on = server.handle_request(init)
        assert on is not None
        self.assertIn("confirm=true only after they approve", on["result"]["instructions"])

    def test_mail_send_is_refused_unless_enabled(self) -> None:
        mail = mock.Mock()
        server = ITUMCPServer(credential_store=FakeCredStore(), mail_client=mail)
        resp = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "mail_send",
                    "arguments": {"to": ["a@itu.edu.tr"], "subject": "s", "body": "b", "confirm": True},
                },
            }
        )
        assert resp is not None
        self.assertTrue(resp["result"]["isError"])
        mail.send_message.assert_not_called()

    def test_tool_schemas_are_portable_and_annotated(self) -> None:
        for tool in TOOLS:
            self.assertNotIn("oneOf", json.dumps(tool["inputSchema"]))
        read_only = {t["name"]: t["annotations"]["readOnlyHint"] for t in TOOLS}
        self.assertFalse(read_only["mail_send"])
        self.assertTrue(read_only["mail_search"])

    def test_batch_request_is_rejected_without_crashing(self) -> None:
        resp = ITUMCPServer(credential_store=FakeCredStore()).handle_request([])  # type: ignore[arg-type]
        assert resp is not None
        self.assertEqual(resp["error"]["code"], -32600)

    def test_mcp_tool_call_auth_status_and_mail_preview(self) -> None:
        os.environ["ITU_ENABLE_MAIL_SEND"] = "1"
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


if __name__ == "__main__":
    unittest.main()
