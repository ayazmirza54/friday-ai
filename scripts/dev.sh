#!/usr/bin/env bash
# Set up (first run) and start Jarvis in development mode on Linux, WSL2 or macOS.
#   ./scripts/dev.sh          desktop app (Tauri); starts the backend itself
#   ./scripts/dev.sh --web    backend + browser UI at http://127.0.0.1:1420
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
python="$root/backend/.venv/bin/python"

if [ ! -x "$python" ]; then
  python3 -m venv "$root/backend/.venv"
  "$python" -m pip install --upgrade pip
  "$python" -m pip install -e "$root/backend[dev]"
fi

cd "$root/frontend"
[ -d node_modules ] || npm install
if [ "${1:-}" = "--web" ]; then
  (cd "$root/backend" && exec "$python" -m jarvis) &
  backend=$!
  trap 'kill "$backend" 2>/dev/null || true' EXIT
  npm run dev
else
  npm run tauri dev
fi
