# ACS (All-Crawl-System): notes for coding agents

- Setup: `setup.ps1` (Windows) or `bash setup.sh` (macOS/Linux) creates `.venv` and installs everything. Start with
  `.venv/bin/python start.py` (Windows: `.venv\Scripts\python.exe start.py`). Health: `GET http://127.0.0.1:8900/health`.
- The MCP endpoint is `http://127.0.0.1:8900/mcp` (registered in `.mcp.json`). It needs the server running.
- Tests: `python -m pytest -q tests`. They need no API keys or network services; keep it that way (stub external calls).
- Import `acs` before anything else in scripts: `acs/__init__.py` loads `.env` and installs a Windows socket fix.
- Never commit `.env`, `.mcp_secret`, `extension/acs_token.js`, `data/` or `logs/` (all gitignored).
- Every fetch must pass `acs.utils.netguard` (no private/local addresses). Browser work must go through
  `acs.utils.limits` so the machine is never overloaded.
- Errors returned to agents should say what happened and what to do next, in plain words.
- `browser()` drives the owner's own Chrome. Its guards live in `acs/browser.py` (public refusal, private addresses, upload folders, eval off). Never expose it on the public endpoint or weaken a guard to make a task pass.
