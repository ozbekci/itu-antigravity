#!/usr/bin/env bash
# Usage: ./scripts/install.sh [client ...] [--enable-mail-send]
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${REPO_DIR}/.venv"
BIN="${VENV_DIR}/bin/itu-mcp"

echo "==> Creating Python virtual environment in ${VENV_DIR}"
python3 -m venv "${VENV_DIR}"

echo "==> Installing itu-mcp (editable)"
"${VENV_DIR}/bin/pip" install --upgrade pip >/dev/null
"${VENV_DIR}/bin/pip" install -e "${REPO_DIR}"

if [ "$#" -gt 0 ]; then
  echo "==> Adding the server to: $*"
  "${BIN}" install "$@"
fi

echo ""
echo "Kurulum tamamlandi!"
if [ "$#" -eq 0 ]; then
  echo "Yapay zeka aracina ekle (claude-code, claude-desktop, cursor, vscode, codex, antigravity):"
  echo "  \"${BIN}\" install claude-code"
fi
echo "ITU hesabini guvenli kaydet ve test et:"
echo "  \"${BIN}\" login"
echo "  \"${BIN}\" test"
