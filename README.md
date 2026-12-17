<div align="center">

# ACS · All-Crawl-System

**One local service that gets the web for your AI agent: search, crawl, research, extract, download and transcribe.
When one method is blocked, it moves up to the next.**

![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-14%20tools-6E56CF)
![FastAPI](https://img.shields.io/badge/REST-FastAPI-009688?logo=fastapi&logoColor=white)
![Docker](https://img.shields.io/badge/docker-compose-2496ED?logo=docker&logoColor=white)
![Platforms](https://img.shields.io/badge/runs%20on-Windows%20%7C%20macOS%20%7C%20Linux-555)

</div>

---

## Why

AI agents fail on the real web. Pages are drawn by JavaScript, sit behind bot walls ("Just a moment..."), need a login,
or are YouTube videos instead of text. An agent ends up with a 403, an empty page or a captcha.

ACS handles that in one call. You ask for a page and it starts with the fastest, cheapest method. If the result looks
blocked or empty, it moves to a stealthier one, up to your own Chrome browser with your logins. The agent gets clean
text, markdown, JSON, a screenshot or a file, plus an error that says what went wrong and what to try next.

```mermaid
flowchart LR
    A[Agent asks for a URL] --> B[curl_cffi<br/>browser fingerprint]
    B -->|blocked / empty| C[Playwright · Patchright<br/>headless browsers]
    C -->|blocked| D[Scrapling · Crawl4AI<br/>stealth browsers]
    D -->|blocked| E[Camoufox<br/>anti-detect Firefox]
    E -->|blocked| F[Firecrawl]
    F -->|blocked| G[Your real Chrome<br/>via the ACS extension]
    B & C & D & E & F & G -->|real content| H[text · markdown · JSON · screenshot · file]
```

## What it can do

| MCP tool | REST | What you get |
|---|---|---|
| `crawl` | `POST /crawl` | One page as text, markdown, HTML, screenshot, metrics or links. YouTube links return the transcript |
| `crawl_batch` | `POST /crawl/batch` | Many URLs in parallel, within a size budget that fits an agent's context |
| `search` | `POST /search` | Web search: SearXNG, falling back to DuckDuckGo, then Bing. `kind="video"` searches YouTube itself and returns channel, length and views |
| `research` | `POST /research` | Search, then read the top results in parallel. `mode="answer"` writes a short answer from those pages only, with [1] [2] citations |
| `extract` | `POST /extract` | Structured JSON from a page, described in plain words ("all product names and prices") |
| `download` | `POST /download` | A file, a video or MP3 from about 1,800 sites (yt-dlp), or a full transcript |
| `screenshot` | `POST /crawl` (`task=screenshot`) | A PNG of the page, desktop or mobile |
| `page_metrics` | `POST /crawl` (`task=metrics`) | SEO and performance data: titles, headings, images, structured data, page weight, request count |
| `discover_endpoints` | `POST /crawl` (`task=endpoints`) | Every page URL of a site, plus the hidden JSON/API calls its pages make, with sample fields |
| `social` | – | Read posts from Reddit, X, YouTube and others, using your logged-in browser |
| `run_agent` | `POST /agent` | A browsing agent that clicks, types and scrolls to finish a task on a site |
| `browser` | `POST /ext/browser` | Drives your own Chrome like a person: tabs that stay open, a tree of the page's elements, real clicks and typing, file upload, console and network logs, screenshots. Local only ([details](#control-your-chrome-like-a-person-browser)) |
| `ask_google` | `POST /ext/ask_google` | Asks Google AI Mode in your own Chrome and returns its answer |
| `clear_cookies` | `DELETE /cookies/{domain}` | Forget a stale saved login for a site |
| `health` | `GET /health` | Which layers work on this machine, what is missing and the exact command to fix it |

Also included: a web dashboard (`/app/`), async jobs with live progress (`/crawl/async`, `/jobs/{id}`), whole-site crawls
(`/crawl/site`), scheduled re-crawls (`/schedule`), a response cache, cookie reuse per site, detailed logs, and a second
machine as an extra layer (`force_layer="remote"`).

**A second PC takes the heavy work, and this PC takes it back when that one is full.** With a second machine running ACS
(`ACS_WORKER_URL`), browser work that needs no login (Playwright, Patchright, Crawl4AI, Camoufox, Scrapling, webcmd) moves
there when this PC is at its peak (no free browser slot, RAM above 88 %), so nothing waits or crashes here. If the worker
is down, full or does not answer, the same layer runs here instead, and nothing fails because of it. `ACS_OFFLOAD=auto`
sends such work to the worker first, even when this PC has room. Your logged-in Chrome (`chrome`, `cdp`), proxies, local addresses, form-filling steps and sites with a saved
login cookie never leave this PC. `GET /health` shows what the worker last said and how often work moved (`offload`).
Switch it off with `ACS_OFFLOAD=off`.

**YouTube transcripts keep working when YouTube rate-limits the caption files.** ACS spaces caption requests a few
seconds apart, and when YouTube still answers 429 it reads the transcript panel from the watch page: in your Chrome on
your PC, in an anonymous headless browser (no login) on the public endpoint. The title, channel, length and
auto-caption flag come back either way.

## Quick start

You need **Python 3.11+** and **Git**. Chrome is optional; it adds the last and strongest layer.

```bash
git clone https://github.com/ratneshdagli/All-Crawl-System.git
cd All-Crawl-System
```

**Windows**

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
.venv\Scripts\python.exe start.py
```

**macOS / Linux**

```bash
bash setup.sh
.venv/bin/python start.py
```

Then open **http://127.0.0.1:8900/app/**. The setup script creates `.venv`, installs everything, downloads the browsers,
creates `.env` and prints which layers are ready. It is safe to run again.

<details>
<summary><b>Docker instead</b> (ACS + SearXNG + self-hosted Firecrawl in one command)</summary>

```bash
cp .env.example .env          # optional: add keys
docker compose up -d --build  # first build takes a while (browsers)
curl http://127.0.0.1:8900/health
```

ACS listens on `127.0.0.1:8900`, SearXNG on `:8080` and Firecrawl on `:3002`. The Chrome-extension layer is not
available inside Docker, because it needs a Chrome on the same machine.
</details>

<details>
<summary><b>Manual install</b></summary>

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m acs.install            # browsers, Camoufox, .env, layer check   (--docker also starts SearXNG)
python start.py                  # or: python -m uvicorn acs.server:app --port 8900
```
</details>

## Connect your AI agent

ACS serves MCP at **`http://127.0.0.1:8900/mcp`** (streamable HTTP). Keep `start.py` running. Every agent session then
shares one ACS: one cache, one browser limit, one set of saved logins.

**Claude Code**

```bash
claude mcp add --transport http -s user acs http://127.0.0.1:8900/mcp
```

Opening this folder in Claude Code needs no command: the bundled `.mcp.json` already points there.

**Cursor, Windsurf, Claude Desktop and other MCP clients**

```json
{ "mcpServers": { "acs": { "type": "http", "url": "http://127.0.0.1:8900/mcp" } } }
```

**Codex**, or any client that only supports stdio, can run ACS as its own process instead:

```toml
[mcp_servers.acs]
command = "/path/to/All-Crawl-System/.venv/bin/python"   # Windows: ...\.venv\Scripts\python.exe
args = ["-m", "acs.mcp_server"]
env = { PYTHONPATH = "/path/to/All-Crawl-System" }
```

**Plain HTTP**

```bash
curl -s -X POST http://127.0.0.1:8900/crawl -H "Content-Type: application/json" \
     -d '{"url": "https://example.com", "task": "markdown"}'

curl -s -X POST http://127.0.0.1:8900/research -H "Content-Type: application/json" \
     -d '{"query": "what is camoufox", "mode": "answer"}'
```

## Use your own Chrome (optional, strongest layer)

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and pick the `extension/` folder.

ACS can then open pages in a background tab of your real Chrome, with your logins and a real fingerprint. It can also
hand your cookies for one site to a download (for example a members-only video). The extension only talks to
`127.0.0.1` and authenticates with a secret in `extension/acs_token.js`, which setup creates. Never share that file.
Page reads use at most 2 tabs at a time and close them when done; `browser` sessions keep at most 8, which stay open until you or the agent closes them.

### Control your Chrome like a person (`browser`)

With the extension loaded, the `browser` tool gives any MCP agent what a browser-control extension gives: tabs that stay
open between calls, a compact tree of the page's elements with short refs (`[e12] button "Sign in"`), real mouse and
keyboard input, file upload, console and network logs, screenshots and JavaScript.

```text
browser("open", url="https://example.com/jobs")
browser("click", target="text=Apply")            # returns what changed on the page, no second call needed
browser("upload", target="e17", files=["C:\\Users\\you\\Documents\\resume.pdf"])
browser("steps", steps=[{"action": "type", "target": "e4", "text": "hello"}, {"action": "submit", "target": "e9"}])
```

Beyond the basics: one call can run many steps; every action returns the changes (or the new page) so an agent needs
fewer round trips; elements can be named by ref, `css=`, `text=`, `role=button[name=Save]` or x/y; it works from
any model, not one vendor's.

Guards, enforced in `acs/browser.py` and the extension: refused on the public endpoint; private and local addresses
(including `127.1`, `*.localhost` and names that do not resolve) refused unless `allow_private=true`, and checked again
after every action so a page cannot bounce the agent onto one; `click` refuses form-submit buttons (use `submit` on
purpose) and clicks that would land inside another site's iframe; password, card, PIN and one-time-code fields cannot
be typed into, not even key by key (set `ACS_BROWSER_ALLOW_SENSITIVE=1` to lift that); uploads only come from your
Documents, Downloads, Desktop, Pictures, Videos and Music folders (or the folders in `ACS_UPLOAD_DIRS`) and never
secrets, login files, databases or ACS's own files; typed text, keys and JavaScript never reach the log. Running
JavaScript in a page (`eval`) is **off** because it can read your logins: set `ACS_BROWSER_EVAL=1` in `.env` to allow
it. It acts as you, so only point an agent at it that you trust, and only for things you asked for.

**Is this a duplicate of Claude in Chrome?** They can sit side by side in one Chrome: ACS keeps its tabs in its own
window and Claude in Chrome keeps its own tab group. Use Claude in Chrome when you chat with Claude and want it to
use your browser. Use ACS's `browser` when the agent is not Claude (any local MCP client), when a script should drive
your Chrome, or when you want its guards and the rest of ACS (search, crawl, extract) in one tool.

## Settings

Everything is optional and lives in `.env` (see [`.env.example`](.env.example)). Without any key, ACS still crawls,
searches, downloads and gets transcripts.

| Setting | What it turns on |
|---|---|
| `GROQ_API_KEY`, `GEMINI_API_KEY` | AI features: cited answers, `extract`, `run_agent`, the Gemini vision layer. Both have free tiers ([Groq](https://console.groq.com), [Google AI Studio](https://aistudio.google.com)) |
| `ANTHROPIC_API_KEY` | The Claude vision layer (reads a screenshot when the HTML is useless) |
| `FIRECRAWL_URL` / `FIRECRAWL_CLOUD_KEY` | A self-hosted Firecrawl, or hosted Firecrawl as a last resort for the hardest bot walls (uses credits) |
| `SEARXNG_URL` | Your SearXNG for search (default `http://127.0.0.1:8080`) |
| `CAMOUFOX_URL` | A Camoufox server on another machine (otherwise Camoufox runs locally) |
| `ACS_WORKER_URL` | A second machine running ACS: the `remote` layer, and where browser work is sent (see above) |
| `ACS_OFFLOAD` | `spill` (default: this PC first, the worker only when this PC is at its peak) \| `auto` (worker first, this PC when the worker cannot) \| `off` |
| `ACS_MAX_BROWSERS`, `ACS_MAX_MEMORY_PCT` | How hard ACS may push this machine (defaults: 2 browsers, 96 % RAM) |
| `ACS_SOFT_MEMORY_PCT` | The "peak" mark: above this % of RAM a machine counts as full and new browser work goes to the other PC (default 88 %) |

**It will not freeze your computer.** Every ACS process on the machine shares one limit: at most 2 browsers at once,
2 tabs in your Chrome, and no new browser once RAM is nearly full. Extra requests wait their turn. Work that times out
is killed together with all its child processes. `GET /health` shows the limits and the current free memory.

## Security

- The REST API and MCP endpoint bind to **127.0.0.1** and have no login. Do not expose port 8900 to a network.
- Every fetch, and every redirect hop, is checked against private and local addresses. A page cannot make ACS
  read your router, your other services or cloud metadata.
- `python -m acs.mcp_http` is a separate internet-facing variant. It uses a secret URL path and fewer layers, and
  blocks private addresses, downloads to disk and your Chrome. Put it behind a tunnel (for example Tailscale Funnel or
  Cloudflare Tunnel) to use ACS from claude.ai.
- Secrets (`.env`, `.mcp_secret`, `extension/acs_token.js`), cookies, downloads and logs live in ignored files and
  folders. They are never committed or copied into the Docker image.

Use ACS on content you are allowed to access, and respect each site's terms. ACS does not solve CAPTCHAs: when a page
demands one, it returns that page and says so.

## How it is built

```
acs/
  server.py          FastAPI: REST, dashboard (/app/), MCP at /mcp, Chrome-extension bridge
  mcp_server.py      the 14 MCP tools (also runs stand-alone over stdio)
  mcp_http.py        internet-facing MCP variant (secret path, restricted)
  router.py          picks the layer chain, detects blocks and empty pages, escalates, caches
  layers/            one file per fetch method: curl_cffi, httpx, playwright, patchright, scrapling,
                     crawl4ai, camoufox, webcmd, firecrawl, vision, gemini_vision, cdp, chrome, remote, ...
  research.py        search with fallbacks, parallel reading, cited answers
  download.py        yt-dlp downloads and transcripts, with the Chrome transcript-panel fallback
  agent.py           the multi-step browsing agent
  utils/             block detection, machine limits, network guard, cookie sessions, metrics, logs
extension/           Chrome extension (Manifest V3) that lets ACS drive your real Chrome
tests/               pytest suite
docker-compose.yml   ACS + SearXNG + Firecrawl stack
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| A layer shows `--` in setup or `/health` | `/health` → `missing` prints the exact fix. Re-run `python -m acs.install` after fixing |
| `search` says SearXNG is unreachable | Fine: it falls back to DuckDuckGo and Bing. For SearXNG run `python -m acs.install --docker` |
| An answer says *"Busy: this PC is out of free RAM"* | Close something heavy and call again, or lower `ACS_MAX_BROWSERS` |
| `chrome` layer unavailable | Load the extension (see above) and keep Chrome open |
| YouTube transcript slow (60–90 s) | YouTube is rate-limiting caption files. ACS is reading the transcript panel in a browser instead |
| The MCP client cannot connect | Make sure `start.py` is running, then check `curl http://127.0.0.1:8900/health` |

Logs: `logs/ops-server.jsonl` records every tool call with its arguments, timing and result. `logs/errors-server.log`
records warnings and tracebacks.

## For AI agents setting this up

1. Clone, then run `setup.ps1` (Windows) or `bash setup.sh` (macOS/Linux). Both stop with a clear message if Python is too old.
2. Start the server in the background: `.venv/bin/python start.py` (Windows: `.venv\Scripts\python.exe start.py`).
3. Confirm with `GET http://127.0.0.1:8900/health`: `status` should be `ok`; `missing` lists optional layers and their fixes.
4. Register `http://127.0.0.1:8900/mcp` as an HTTP MCP server, then call the `health` tool.
5. Run `python -m pytest -q tests`: all tests should pass with no keys and no network services.

## Tests

```bash
python -m pytest -q tests
```

## License

[MIT](LICENSE)
