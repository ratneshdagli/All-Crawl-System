#!/usr/bin/env bash
# ACS one-command setup for macOS / Linux:   bash setup.sh
# Creates .venv, installs everything, downloads the browsers, creates .env and checks every layer.
set -euo pipefail
cd "$(dirname "$0")"

PY="$(command -v python3 || command -v python || true)"
[ -n "$PY" ] || { echo "Python 3.11+ not found. Install it (python.org or your package manager) and run this again."; exit 1; }
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || { echo "Python 3.11 or newer is needed (found: $("$PY" --version))."; exit 1; }

[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
# Linux: system libraries the browsers need (asks for sudo once; skip with ACS_SKIP_DEPS=1)
if [ "$(uname)" = "Linux" ] && [ -z "${ACS_SKIP_DEPS:-}" ]; then
  .venv/bin/python -m playwright install-deps chromium firefox || echo "Could not install browser system libraries; run: sudo .venv/bin/python -m playwright install-deps"
fi
.venv/bin/python -m acs.install "$@"

echo
echo "Done. Start ACS:  .venv/bin/python start.py      then open http://127.0.0.1:8900/app/"
echo "Add to Claude Code:  claude mcp add --transport http -s user acs http://127.0.0.1:8900/mcp"
