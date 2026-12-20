#!/usr/bin/env sh
set -eu

REPO="${VERTICALFOX_REPO:-christorange/VerticalFox}"
REF="${VERTICALFOX_REF:-main}"
INSTALL_BIN="${VERTICALFOX_BIN:-$HOME/.local/bin/verticalfox}"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required to run the VerticalFox installer." >&2
  exit 1
fi

SCRIPT_DIR=""
if [ -f "$0" ]; then
  SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
fi

mkdir -p "$(dirname "$INSTALL_BIN")"

if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/cli/verticalfox.py" ] && [ -f "$SCRIPT_DIR/manifest.json" ]; then
  cp "$SCRIPT_DIR/cli/verticalfox.py" "$INSTALL_BIN"
  chmod +x "$INSTALL_BIN"
  if [ "$#" -eq 0 ]; then
    exec python3 "$INSTALL_BIN" install --source "$SCRIPT_DIR"
  fi
  exec python3 "$INSTALL_BIN" "$@"
fi

RAW_CLI="https://raw.githubusercontent.com/${REPO}/${REF}/cli/verticalfox.py"
curl -fsSL "$RAW_CLI" -o "$INSTALL_BIN"
chmod +x "$INSTALL_BIN"

if [ "$#" -eq 0 ]; then
  exec python3 "$INSTALL_BIN" install --remote --repo "$REPO" --ref "$REF"
fi
exec python3 "$INSTALL_BIN" "$@"
