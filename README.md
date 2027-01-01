<!-- mcp-name: io.github.ratneshdagli/all-crawl-system -->
<div align="center">

# ACS · All-Crawl-System

**A web access router for AI agents. Ask for a page; ACS picks the cheapest method that works, and escalates when a
site pushes back, up to your own Chrome.**

[![PyPI](https://img.shields.io/pypi/v/all-crawl-system)](https://pypi.org/project/all-crawl-system/)
[![tests](https://github.com/ratneshdagli/All-Crawl-System/actions/workflows/tests.yml/badge.svg)](https://github.com/ratneshdagli/All-Crawl-System/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-15%20tools-6E56CF)
![License](https://img.shields.io/badge/license-MIT-green)
[![Glama](https://glama.ai/mcp/servers/ratneshdagli/All-Crawl-System/badges/score.svg)](https://glama.ai/mcp/servers/ratneshdagli/All-Crawl-System)

[Quick start](#quick-start) · [How it works](#how-it-works) · [Tools](#what-it-can-do) · [Benchmarks](#benchmarks) ·
[Your Chrome](#use-your-own-chrome-optional-strongest-layer) · [Settings](#settings) · [Limits](#what-still-does-not-work-well)

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/router.gif" alt="A real benchmark run: five methods are blocked on a Wayfair page, the sixth gets it" width="760">

| Test | ACS | Next best open tool |
|---|---|---|
| 100 bot-protected pages opened ([web-data-frontier](#benchmarks)) | 🥇 **68%** | Scrapling 38%, Crawl4AI 26%, Firecrawl self-hosted 23% |
| 100 live fetch tasks ([LexBench](#benchmarks), whole-page mode) | 🥇 **56%** | Crawl4AI 39% |
| Facts read from a given page ([scrapingbench](#benchmarks)) | 🥇 **39/40** | first of 11, paid services included |

<sub>Run on one home PC. Paid services lead on bot-protected pages, where ACS is 9th of 18:
[full scoreboard, losses included](#benchmarks).</sub>

</div>

---

## Quick start

```bash
pip install all-crawl-system          # light: HTTP fetching, search, MCP. No browser download
acs mcp                               # the MCP server; your agent's client starts this for you
```

Add it to any MCP client with command `acs` and argument `mcp`:

```json
{ "mcpServers": { "acs": { "command": "acs", "args": ["mcp"] } } }
```

(In Claude Code: `claude mcp add acs -- acs mcp`.)

**Using it at work?** ACS is free and [MIT](#license) licensed, companies included.

Then ask your agent to read any page. Prefer a server you can also call over HTTP?

```bash
acs serve                             # REST, dashboard at http://127.0.0.1:8900/app/, MCP at /mcp
curl -s -X POST http://127.0.0.1:8900/crawl -H "Content-Type: application/json" \
     -d '{"url": "https://example.com", "task": "markdown"}'
```

Want browsers, PDFs and video downloads: `pip install "all-crawl-system[full]"`, then `acs install`.

Docker, no Python needed (small image: HTTP fetching and search):

```bash
docker run -p 127.0.0.1:8900:8900 ghcr.io/ratneshdagli/all-crawl-system:lite
```

## Highlights

- **One call, many methods.** Fast HTTP first, then headless and stealth browsers, then your own Chrome.
- **Checks what came back.** Block pages and empty pages it recognises count as failures, so it escalates; a doubtful answer says so.
- **Built for agents.** 15 MCP tools and a REST API; errors say what happened and what to do next.
- **More than pages.** Search, cited research, structured extraction, PDFs, video transcripts, downloads, screenshots.
- **Your own browser, with guards.** Real clicks and typing in your logged-in Chrome, local only.
- **Bring any model.** Any OpenAI-compatible provider, Gemini, a local model, or your Claude Code plan.
- **Works with any MCP client**, and over plain HTTP without one.
- **Runs on your machine.** No account and no API key needed for crawling, search, downloads and transcripts.

## Why

AI agents fail on the real web. Pages are drawn by JavaScript, sit behind bot walls ("Just a moment..."), need a login,
or are videos instead of text. The agent gets a 403, an empty page or a captcha, and usually cannot tell which.

Good tools already solve parts of this: [curl_cffi](https://github.com/lexiforest/curl_cffi),
[Playwright](https://playwright.dev), [Scrapling](https://github.com/D4Vinci/Scrapling),
[Crawl4AI](https://github.com/unclecode/crawl4ai), [Camoufox](https://github.com/daijro/camoufox),
[Firecrawl](https://github.com/firecrawl/firecrawl). **ACS does not replace them. It chooses between them**, checks
whether what came back is real content, remembers what worked per site, and tells the agent what happened in plain words.

## How it works

```mermaid
flowchart TD
    agent([AI agent]) -->|MCP or REST| router{ACS router}
    router --> l1[1. curl_cffi<br/>fast HTTP]
    l1 -->|blocked / empty| l2[2. own_engine, Playwright,<br/>Patchright]
    l2 -->|blocked| l3[3. Scrapling, Crawl4AI,<br/>Camoufox]
    l3 -->|blocked| l4[4. Firecrawl<br/>optional]
    l4 -->|blocked| l5[5. Your Chrome<br/>optional]
    l1 & l2 & l3 & l4 & l5 --> check[block and empty-page checks<br/>clean text / markdown]
    check --> agent
    router -.->|busy machine| w[(second PC<br/>optional)]
```

The chain is shortened here; `health` lists every layer on your machine. ACS remembers which one worked for each site and
starts there next time. `force_layer` picks one by hand.

## Install: take as much as you need

| Level | You get | Install |
|---|---|---|
| **1. Light** | Fast HTTP fetch, search, clean text and markdown, MCP. About 75 MB | `pip install all-crawl-system` |
| **2. Full** | Adds headless and stealth browsers, PDFs, video downloads | `pip install "all-crawl-system[full]"` then `acs install` |
| **3. Everything local** | Adds SearXNG and a self-hosted Firecrawl | `git clone`, then `docker compose up -d --build` |
| **4. Your own Chrome** | Adds your logins and a real fingerprint, and the `browser` tool | Level 2, then [load the extension](#use-your-own-chrome-optional-strongest-layer) |

Then run `acs serve` (REST, dashboard at `http://127.0.0.1:8900/app/`, MCP at `/mcp`), or let your MCP client start
`acs mcp` itself. `acs health` says which layers work on your machine and how to fix the rest.

<details>
<summary><b>From a checkout</b> (developing, or one-command setup)</summary>

```bash
git clone https://github.com/ratneshdagli/All-Crawl-System.git
cd All-Crawl-System
bash setup.sh                                   # Windows: powershell -ExecutionPolicy Bypass -File setup.ps1
.venv/bin/python start.py                       # Windows: .venv\Scripts\python.exe start.py
```
</details>

<details>
<summary><b>Docker</b></summary>

```bash
docker run -p 127.0.0.1:8900:8900 ghcr.io/ratneshdagli/all-crawl-system:lite   # published small image
docker build --target lite -t acs:lite .                                        # or build it yourself

cp .env.example .env && docker compose up -d --build     # ACS with browsers + SearXNG + Firecrawl
```

Keep the `127.0.0.1:` in front of the port: the API has no login. Your-own-Chrome is not available inside Docker.
</details>

## Connect your AI agent

| Client | How |
|---|---|
| Any MCP client | command `acs`, argument `mcp` (stdio), or the address `http://127.0.0.1:8900/mcp` (server running) |
| Claude Code | `claude mcp add --transport http -s user acs http://127.0.0.1:8900/mcp` (server running), or `claude mcp add acs -- acs mcp` |
| Claude Desktop | [docs/clients/claude-desktop.json](docs/clients/claude-desktop.json) |
| Cursor | [docs/clients/cursor.json](docs/clients/cursor.json) |
| VS Code | [docs/clients/vscode.json](docs/clients/vscode.json) |

## What it can do

15 MCP tools, each also a REST endpoint where marked.

| MCP tool | REST | What you get |
|---|---|---|
| `crawl` | `POST /crawl` | One page as text, markdown, HTML, screenshot, metrics or links. YouTube links return the transcript |
| `crawl_batch` | `POST /crawl/batch` | Many URLs in parallel, within a size budget that fits an agent's context |
| `search` | `POST /search` | Web search: SearXNG, falling back to DuckDuckGo, then Bing. `kind="video"` searches YouTube itself and returns channel, length and views |
| `research` | `POST /research` | Search, then read the top results in parallel. `mode="answer"` writes a short answer from those pages only, with [1] [2] citations; `mode="deep"` can search twice more first, for multi-step questions |
| `extract` | `POST /extract` | Structured JSON from a page, described in plain words ("all product names and prices"). Values not written on the page are listed in `not_on_page` |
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

### Options for `crawl`

| Option | What it does |
|---|---|
| `task` | `text` (default), `markdown`, `visible_text`, `html`, `screenshot`, `metrics`, `endpoints` |
| `main_content` | `false` returns the whole page, menus and footers included |
| `article` | `true` returns only the article's body, without reader comments |
| `comments` | `false` leaves the reader-comment section out (kept by default) |
| `question`, `part` | Only the passages that answer a question, or what was folded away |
| `scroll`, `actions`, `wait_ms` | Scroll, click and wait before reading |
| `force_layer`, `proxy`, `mobile` | Choose the method, the route or the device |
| `max_html_chars`, `save_to` | How much comes back, or write it to a file |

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

**Nothing you ask for is silently cut.** `text` and `markdown` remove menus, sidebars and footers; pass
`main_content=false` to get the whole page. `task=visible_text` and `task=html` also return everything. Over MCP,
`max_html_chars` sets how much comes back at once (the reply says when there is more, and `0` means no limit).

**Ask a page, or open what was left out.** `crawl(url, task="markdown", question="what is the fee for international
cards?")` returns only the passages that answer, searched over the whole page. A normal reply from a page that is not an
article also lists what was left out under `folded`; `part=2` returns that part without fetching the page again.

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
any model, not one vendor's. Clicks move and pause like a person's; `fast=True` skips that, for your own and test
sites.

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

## Benchmarks

Other people's datasets and scoring code unless it says otherwise. ACS ran on one home PC (16 threads, 16 GB) from December
2026 on; other tools' published figures come from their own machines and dates.
Where ACS comes first and where it comes near last are both here.

### Scoreboard

| Benchmark | What it tests | Leader | ACS | ACS rank |
|---|---|---|---|---|
| [web-data-frontier](https://github.com/usestring/web-data-frontier-benchmark), open tools ² | 100 bot-protected pages | **ACS** 68% | 68% | 🥇 **1 of 6** |
| [web-data-frontier](https://github.com/usestring/web-data-frontier-benchmark), paid services ² | the same pages | string 99.8% | 68% | 9 of 18 |
| [scrapingbench](https://github.com/opencoredev/scraping-bench) scrape ² | facts from a given page | **ACS** 39/40 | 39/40 | 🥇 **1 of 11** |
| [scrapingbench](https://github.com/opencoredev/scraping-bench) map ² | finding a site's pages | **ACS** 15/15 | 15/15 | 🥇 **1 of 4** |
| [scrapingbench](https://github.com/opencoredev/scraping-bench) crawl ² | reading across a site | **ACS** 12/12 | 12/12 | 🥇 1 of 4, tied |
| [scrapingbench](https://github.com/opencoredev/scraping-bench) search ² | current facts from the web | TinyFish 25/27 | 24/27 | 🥈 2 of 8 |
| [LexBench-Web-Fetch](https://arxiv.org/abs/2612.28703) | live tasks an agent has to finish, whole page | **ACS** 56% | 48 to 56% | 🥇 **1 of 5** |
| [WCXB](https://arxiv.org/abs/2605.21097), held-out | main text of 511 pages, 7 types | rs-trafilatura 0.903 | 0.895 | 🥈 2 of 3 |
| [opendataloader-bench](https://github.com/opendataloader-project/opendataloader-bench) | PDF to Markdown, 200 files | opendataloader hybrid 0.907 | 0.903 (links left out; 0.900 with them) | 🥈 2 of 14 |
| [Firecrawl scrape-content](https://huggingface.co/datasets/firecrawl/scrape-content-dataset-v1) | wanted text from 100 live pages | Scrapling 0.660 | 0.617 | 🥈 2 of 8 |
| [WebCrawlerAPI harness](https://github.com/WebCrawlerAPI/scraping-benchmark), F1 | text quality, 806 URLs, against paid clouds | **ACS** 0.641 ³ | 0.641 | 🥇 **1 of 8** |
| [WebCrawlerAPI harness](https://github.com/WebCrawlerAPI/scraping-benchmark), success | pages opened, same run | Context.dev 92.1% | 81.1% ³ | 7 of 8 |
| [Zyte product extraction](https://github.com/scrapinghub/product-extraction-benchmark) | product price, without a model | Zyte 0.879 | 0.832 | 🥈 2 of 4 |
| [browser-benchmark](https://github.com/BeLazy167/browser-benchmark), bytes | how much an agent has to read | **ACS** 5,040 | 5,040 | 🥇 **1 of 12** |
| [browser-benchmark](https://github.com/BeLazy167/browser-benchmark), time | how long seven browser tasks take | agent-browser 2.2 s | 6.7 s with `fast=True` (19 s without) | 7 of 12 |
| [Scrapinghub articles](https://github.com/scrapinghub/article-extraction-benchmark) | article text, 181 pages | AutoExtract 0.970 | 0.960 with `article=true` (0.943 by default) | 🥉 3 of 35 |
| [SimpleQA](https://github.com/cloro-dev/web-search-api-benchmark) ¹ | short factual questions, one search | cloro 96.5% | 67% | 10 of 11 |
| [FRAMES](https://github.com/cloro-dev/web-search-api-benchmark) ¹ | multi-step questions, one search | cloro 79.1% | 8% | 10 of 11, level with last |
| [BrowseSafe-Bench](https://huggingface.co/datasets/perplexity-ai/browsesafe-bench) | spotting instructions hidden in pages | gpt-oss-safeguard 20B 0.790 | 0.676 | behind (no model used) |
| [WebMainBench](https://github.com/opendatalab/WebMainBench) | main content, 545 pages | mineru-html 0.862 | 0.794 | 🥈 2 of 6 |
| [Indian websites](benchmarks/india.csv), our own list | 48 public pages | ACS and Scrapling, 44 | 44 | 🥇 1 of 5, tied |

¹ ACS ran the first 100 questions with free search engines (the better of `search` and `research` for each); the published figures use the full sets and paid services.

² ACS: its latest of several runs (bot pages: 2026-12-26; the other open tools: 2026-12-23), search answers checked
against that day's. Others: one run each.

³ ACS run of 2027-01-01. The harness averages F1 over the pages that returned something, and ACS failed on more of them
(110 of 806) than any other tool in that table. Counting each failed page as zero, ACS would be
second, behind WebCrawlerAPI.

On multi-step questions `research` with `mode="deep"` answers more: 36 of 98 FRAMES questions against 16 for
`mode="answer"` (81 of 99 against 72 on SimpleQA), and it gets more of the multi-step ones wrong (8 against 2). Those
are other questions than the scoreboard's, so the figures do not compare ([details](benchmarks/README.md)).

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/lexbench.svg" alt="LexBench-Web-Fetch: ACS whole page 56%, Crawl4AI 39%, ACS default 37%, Firecrawl 35%, Scrapling 32%, curl_cffi 27%" width="700">

**Other checks:**

| Benchmark | ACS |
|---|---|
| [olmOCR-bench](https://github.com/allenai/olmocr), 198 scanned and complex PDFs | 0.462 (edgeparse 0.306; GPU models score far higher) |
| [Browser tasks](benchmarks/browser/), our own 24 | 24 of 24 (Playwright MCP 24, Chrome DevTools MCP 23) |
| [Tools with no public benchmark](benchmarks/COVERAGE.md), our own check | 23 of 23 |

### Chart by chart

<details>
<summary><b>Bot-protected pages: web-data-frontier</b></summary>
<br>

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/frontier-tools.svg" alt="Pages opened of 100: ACS 68, Scrapling 38, curl_cffi 29, Crawl4AI 26, Firecrawl 23, Playwright 18" width="700">

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/frontier-paid.svg" alt="Success: string 99.8%, scrapedo 91.2%, ACS 68% (9th of 18), zyte 67.4%" width="700">

Made by string, who sell an unblocking service. ACS opened 56 without its own browser engine; its median page took about 19 s. ACS tried each page once; the paid services five times.

</details>

<details>
<summary><b>scrapingbench: scrape, search, map, crawl</b></summary>
<br>

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/sb-scrape.svg" alt="Scrape: ACS 39, Context.dev 38, Spider 38, String 38" width="700">

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/sb-search.svg" alt="Search: TinyFish 25, ACS 24, Linkup 23, Context.dev 23" width="700">

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/sb-map.svg" alt="Map: ACS 15, String 14, Firecrawl 13, Context.dev 12" width="700">

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/sb-crawl.svg" alt="Crawl: ACS 12, Scrapfly 12, Firecrawl 12, Context.dev 11" width="700">

This is the model-free measure, whether the answer is in what the tool returned. The benchmark's headline score puts a model on top, which we did not run. Against the answer key frozen on 2026-10-19, ACS's search score is 15 of 27.

</details>

<details>
<summary><b>Fetching for agents: LexBench, live pages</b></summary>
<br>

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/live-pages.svg" alt="Firecrawl dataset F1: Scrapling 0.660, ACS 0.617, Firecrawl 0.584, Crawl4AI 0.580" width="700">

**LexBench** (the chart under the scoreboard) is made by Lexmount, who sell a fetch tool. ACS returns the main content by default; pass `main_content=false` for the whole page, which is what Crawl4AI returns. Two more sets of 100 tasks no earlier run had used: ACS whole page 48% and 53%, Crawl4AI 41% and 39%.

**The Firecrawl dataset** is made by Firecrawl, one of the tools compared. On a second 100 pages ACS scored 0.567 and Scrapling 0.528.

</details>

<details>
<summary><b>Against paid cloud services: WebCrawlerAPI harness, 806 URLs</b></summary>
<br>

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/harness-f1.svg" alt="F1: ACS 0.641, WebCrawlerAPI 0.623, Crawl4AI Cloud 0.562" width="700">

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/harness-success.svg" alt="Success: Context.dev 92.1%, Firecrawl cloud 89.7%, ACS 81.1%" width="700">

The other rows are the runs that harness publishes, on those companies' own networks; ACS ran at home. Most of its misses are bot checks a home connection does not get past. Context.dev's main-content run scores 0.567.

</details>

<details>
<summary><b>Text from saved pages: WCXB, WebMainBench, Scrapinghub</b></summary>
<br>

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/wcxb.svg" alt="WCXB F1: rs-trafilatura 0.903, ACS 0.895, trafilatura 0.864" width="700">

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/webmain.svg" alt="WebMainBench: mineru-html 0.862, ACS 0.794, trafilatura 0.783" width="700">

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/articles.svg" alt="Scrapinghub F1: AutoExtract 0.970, trafilatura 0.958, ACS article=true 0.960 (3rd of 35)" width="700">

ACS puts the page's headline on top and no Scrapinghub answer begins with it; without the headline ACS scores 0.950.

</details>

<details>
<summary><b>Documents and products: PDF, price</b></summary>
<br>

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/pdf.svg" alt="opendataloader-bench: hybrid 0.907, LiteParse with PaddleOCR 0.901, ACS 0.903 with links left out, 0.900 with them, nutrient 0.885" width="700">

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/product-price.svg" alt="Price F1: Zyte 0.879, ACS 0.832, Diffbot 0.824, extruct 0.661" width="700">

ACS reads PDFs with [liteparse](https://github.com/run-llama/liteparse) and Tesseract (English only), so the PDF score rests on their work; the 0.901 is the figure in their README.

</details>

<details>
<summary><b>Browser control: browser-benchmark</b></summary>
<br>

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/browser-bytes.svg" alt="Bytes read per flow: ACS 5,040, e2e 5,994, Playwright MCP 20,032" width="700">

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/browser-speed.svg" alt="Seconds per flow: agent-browser 2.2, ACS fast=True 6.7, Playwright MCP 8.5" width="700">

ACS passed 70 of 70 tasks. It drives your own logged-in Chrome in a minimized window; the others run headless on another machine, so compare times loosely. By default it moves like a person (19 s); `fast=True` skips that (6.7 s).

</details>

<details>
<summary><b>Search and answers: SimpleQA, FRAMES</b></summary>
<br>

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/simpleqa.svg" alt="SimpleQA: cloro 96.5%, ACS 67%" width="700">

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/bench/frames.svg" alt="FRAMES: cloro 79.1%, ACS 8%" width="700">

ACS has no search index of its own: it asks free engines. Pages that copy SimpleQA's questions with their answers turn up in search results, so read those figures as too high.

</details>

How to rerun each one and who made each dataset: [benchmarks/README.md](benchmarks/README.md#results).

## Which tool should you use?

| If you need | Use |
|---|---|
| To crawl whole sites at scale, or a hosted service with SDKs | [Firecrawl](https://github.com/firecrawl/firecrawl) (AGPL-3.0; some features are cloud-only) |
| A Python library with deep-crawl and extraction strategies | [Crawl4AI](https://github.com/unclecode/crawl4ai) (Apache-2.0) |
| A fast parser with stealth fetchers inside your own scraper | [Scrapling](https://github.com/D4Vinci/Scrapling) (BSD-3-Clause) |
| One local tool that lets an agent get through whatever a site does, including with your own logins | ACS (MIT) |

ACS runs several of these inside it, so their limits are partly its limits.

## What still does not work well

**Unsolved for everyone, ACS included**

- **Bot walls.** No method here passes all of them, and a datacentre or flagged IP address fails more often than any
  code can fix.
- **"200 OK" with nothing in it.** A [2026 study](https://arxiv.org/abs/2611.00884) found about one in five successful
  static fetches lacks the main content.
- **Pages that are not articles.** Extractors score far lower on product, collection and listing pages than on articles
  ([WCXB](https://arxiv.org/abs/2605.21097)).
- **No neutral live benchmark.** The public ones are mostly built by companies selling a scraper.
- **Prompt injection.** A page can contain instructions aimed at your agent. Fetching cannot make that safe.

**ACS's own limits**

- One machine (plus an optional second). It is not a mass crawler.
- Browsers need a lot of RAM; on a small machine, slow sites can run out of the time budget before the strongest layer.
- The DNS-rebinding guard does not cover your Chrome, Camoufox, Firecrawl, Jina or yt-dlp ([SECURITY.md](SECURITY.md)).
- `search` is weak: it has no index of its own, and free engines rate-limit one home address after a burst of queries.
  A SearXNG instance with working engines (`SEARXNG_URL`) helps.
- `extract` and `run_agent` need a model (any provider above, or your Claude Code plan), and their accuracy is not benchmarked. `run_agent` takes `accurate` (off by default): a "success" is checked once more, with `sonnet` on the Claude backend, for one more model call. It can also refuse work that was right.
- The Scrapling layer tries to pass Cloudflare's "verify you are human" check. Other CAPTCHAs are not solved: the page
  is returned as such, unless you configure a paid solver.
- A page that looks unfinished is rendered once; content that appears only after scrolling or clicking can still be missed.
- Its main-content cleanup drops things some tasks need. Pass `main_content=false` or `task=html` for everything,
  or `article=true` for only the main article, even on a thread or listing page.

## Settings

Everything is optional and lives in `.env` (see [`.env.example`](.env.example)). Without any key, ACS still crawls,
searches, downloads and gets transcripts.

| Setting | What it turns on |
|---|---|
| `ACS_AI_BASE_URL`, `ACS_AI_API_KEY`, `ACS_AI_MODEL` | AI features (cited answers, `extract`, `run_agent`) on **any provider with an OpenAI-compatible API**, hosted or on your own machine. `run_agent` works from the page as text, so the model need not read images. The model must accept the `temperature` setting |
| `GROQ_API_KEY`, `GEMINI_API_KEY` | Shortcuts for those two providers, no address or model needed. A Gemini key is also what the Gemini vision layer uses (`force_layer="gemini_vision"`) |
| `ACS_AI_BACKEND`, `ACS_CLAUDE_MODEL` | `ACS_AI_BACKEND` forces one backend. With no provider set, cited answers, `extract` and `run_agent` use the `claude` command of a logged-in [Claude Code](https://claude.com/claude-code), on your plan (model `haiku`; it gets no tools; never used by the public endpoint) |
| `ACS_GOOGLE_GAP_S` | `ask_google` spacing: question starts are 2.5 to 5 seconds apart (this is the upper value); they still run two at a time. After Google's unusual-traffic page it stops for 30 minutes and never tries to solve it |
| `SEARXNG_EXTRA_ENGINES` | SearXNG engines asked for on top of your instance's own (default `yandex,mwmbl`; queries go to those services; empty to stop) |
| `ANTHROPIC_API_KEY` | The Claude vision layer (reads a screenshot when the HTML is useless) |
| `FIRECRAWL_URL` / `FIRECRAWL_CLOUD_KEY` | A self-hosted Firecrawl, or hosted Firecrawl as a last resort for the hardest bot walls (uses credits) |
| `SEARXNG_URL` | Your SearXNG for search (default `http://127.0.0.1:8080`) |
| `CAMOUFOX_URL` | A Camoufox server on another machine (otherwise Camoufox runs locally) |
| `ACS_BLOOD_URL` / `ACS_BLOOD_TOKEN` | Optional [Blood Browser](https://github.com/context-dot-dev/blood-browser), a small browser ACS usually tries before the Chrome-based ones, to save time; if its page is not clean ACS carries on as usual. Start it with `docker run -d --restart unless-stopped --memory 1g -p 127.0.0.1:9333:9222 -e BLOOD_BROWSER_TOKEN=<token> ghcr.io/context-dot-dev/blood-browser serve --host=0.0.0.0` then set `ACS_BLOOD_URL=http://127.0.0.1:9333` and the same token. Redirects and page requests to private addresses are blocked by Blood Browser's own guard, not ACS's. It is new and has had no security audit, so run it only in a container |
| `ACS_WORKER_URL` | A second machine running ACS: the `remote` layer, and where browser work is sent (see above) |
| `ACS_OFFLOAD` | `spill` (default: this PC first, the worker only when this PC is at its peak) \| `auto` (worker first, this PC when the worker cannot) \| `off` |
| `ACS_MAX_BROWSERS`, `ACS_MAX_MEMORY_PCT` | How hard ACS may push this machine (defaults: 2 browsers, 96 % RAM) |
| `ACS_SOFT_MEMORY_PCT` | The "peak" mark: above this % of RAM a machine counts as full and new browser work goes to the other PC (default 88 %) |
| `ACS_HOME` | Where `.env`, the database, logs and downloads live (default: the checkout, or `~/.acs` for a pip install) |
| `ACS_ALLOWED_HOSTS` | Extra host names the REST server answers to, besides `127.0.0.1` and `localhost` |
| `ACS_PDF_LINKS` | `0` leaves link addresses out of the text read from PDFs |
| `ACS_PIN_DNS` | `0` switches off the DNS-rebinding guard |
| `CAPTCHA_API_KEY`, `CAPTCHA_PROVIDER` | Send CAPTCHA widgets to a paid solving service (off unless set) |

**It will not freeze your computer.** Every ACS process on the machine shares one limit: at most 2 browsers at once,
2 tabs in your Chrome, and no new browser once RAM is nearly full. Extra requests wait their turn. Work that times out
is killed together with all its child processes. `GET /health` shows the limits and the current free memory.

## Project layout

```
acs/
  router.py          picks the layer chain, detects blocks and empty pages, escalates, caches
  layers/            one file per fetch method
  server.py          FastAPI: REST, dashboard, MCP at /mcp, Chrome-extension bridge
  mcp_server.py      the MCP tools (also runs stand-alone over stdio)
  mcp_http.py        internet-facing MCP variant (secret path, restricted)
  cli.py             the `acs` command
  utils/             block detection, machine limits, network guard, DNS pinning, sessions, logs
extension/           Chrome extension (Manifest V3) that lets ACS drive your real Chrome
benchmarks/          reproducible benchmarks and their results
docs/                client configs and assets
tests/               pytest suite (no keys or network services needed)
```

## Security

The REST API and `/mcp` bind to `127.0.0.1` and have no login: do not expose port 8900. Every URL and redirect hop is
checked against private addresses. Details, and what is not covered, are in [SECURITY.md](SECURITY.md).
`python -m acs.mcp_http` is the restricted variant for use behind a tunnel. Use ACS on content you are allowed to access.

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

## Development

```bash
pip install -e ".[full,test]"
python -m pytest -q tests
```

## For AI agents setting this up

1. Clone, then run `setup.ps1` (Windows) or `bash setup.sh` (macOS/Linux). Both stop with a clear message if Python is too old.
2. Start the server in the background: `.venv/bin/python start.py` (Windows: `.venv\Scripts\python.exe start.py`).
3. Confirm with `GET http://127.0.0.1:8900/health`: `status` should be `ok`; `missing` lists optional layers and their fixes.
4. Register `http://127.0.0.1:8900/mcp` as an HTTP MCP server, then call the `health` tool.
5. Run `python -m pytest -q tests`: all tests should pass with no keys and no network services.

## Contributing

Bug reports with a URL that fails are the most useful thing you can send. Run `python -m pytest -q tests` before a pull request.

## License

[MIT](LICENSE). The evaluators copied into `benchmarks/third_party/` keep their own licences.
