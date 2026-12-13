#!/usr/bin/env bash
# Install the `city` command for VS Code / Codespaces / Render
# code-server terminals. Idempotent; no sudo; user-local bin only.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CITY_DIR="$(cd "$HERE/.." && pwd)"
BIN_DIR="${HOME}/.local/bin"
mkdir -p "$BIN_DIR"
cp "$HERE/bin/city" "$BIN_DIR/city"
chmod +x "$BIN_DIR/city"
# Record where the OS lives so `city` works from any folder.
PROFILE="${HOME}/.bashrc"
LINE="export APEX_CITY_DIR=\"$CITY_DIR\""
grep -qxF "$LINE" "$PROFILE" 2>/dev/null || echo "$LINE" >> "$PROFILE"
export APEX_CITY_DIR="$CITY_DIR"
echo "city installed -> $BIN_DIR/city (APEX_CITY_DIR=$CITY_DIR)"
echo "Open a new terminal, then run: city status"
"$BIN_DIR/city" --no-color status | head -5
