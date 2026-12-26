#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLUGIN_DIR="${HOME}/.gemini/config/plugins/itu"
VENV_DIR="${REPO_DIR}/.venv"

echo "==> Creating Python virtual environment in ${VENV_DIR}"
python3 -m venv "${VENV_DIR}"

echo "==> Installing itu-antigravity (editable)"
"${VENV_DIR}/bin/pip" install --upgrade pip >/dev/null
"${VENV_DIR}/bin/pip" install -e "${REPO_DIR}"

MCP_BIN="${VENV_DIR}/bin/itu-mcp"
CLI_BIN="${VENV_DIR}/bin/itu-antigravity"

echo "==> Installing Antigravity plugin bundle to ${PLUGIN_DIR}"
mkdir -p "${PLUGIN_DIR}/assets" "${PLUGIN_DIR}/rules" "${PLUGIN_DIR}/skills/itu"
cp "${REPO_DIR}/plugin.json" "${PLUGIN_DIR}/plugin.json"
cp "${REPO_DIR}/README.md" "${PLUGIN_DIR}/README.md"
cp "${REPO_DIR}/assets/logo.svg" "${PLUGIN_DIR}/assets/logo.svg"
cp "${REPO_DIR}/rules/AGENTS.md" "${PLUGIN_DIR}/rules/AGENTS.md"
cp "${REPO_DIR}/skills/itu/SKILL.md" "${PLUGIN_DIR}/skills/itu/SKILL.md"

cat > "${PLUGIN_DIR}/mcp_config.json" <<EOF
{
  "mcpServers": {
    "itu-campus": {
      "command": "${MCP_BIN}",
      "args": []
    }
  }
}
EOF

echo ""
echo "Kurulum tamamlandi!"
echo "  - Plugin klasoru : ${PLUGIN_DIR}"
echo "  - CLI araci      : ${CLI_BIN}"
echo "  - MCP sunucusu   : ${MCP_BIN}"
echo ""
echo "Sonraki adim — ITU hesabini Keychain'e guvenli kaydet:"
echo "  ${CLI_BIN} login"
echo "  ${CLI_BIN} test"
