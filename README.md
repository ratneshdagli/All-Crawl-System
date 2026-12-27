<!-- mcp-name: io.github.ratneshdagli/all-crawl-system -->
<div align="center">

# ACS · All-Crawl-System

**A web access router for AI agents. Ask for a page; ACS picks the cheapest method that works, and escalates when a
site pushes back, up to your own Chrome.**

[![PyPI](https://img.shields.io/pypi/v/all-crawl-system)](https://pypi.org/project/all-crawl-system/)
[![tests](https://github.com/ratneshdagli/All-Crawl-System/actions/workflows/tests.yml/badge.svg)](https://github.com/ratneshdagli/All-Crawl-System/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-15%20tools-6E56CF)
![License](https://img.shields.io/badge/license-AGPL--3.0-green)

[Quick start](#quick-start) · [How it works](#how-it-works) · [Tools](#what-it-can-do) · [Benchmarks](#benchmarks) ·
[Your Chrome](#use-your-own-chrome-optional-strongest-layer) · [Settings](#settings) · [Limits](#what-still-does-not-work-well)

<img src="https://raw.githubusercontent.com/ratneshdagli/All-Crawl-System/main/docs/assets/router.gif" alt="ACS trying one method after another until the page comes through" width="760">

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
- **Checks what came back.** Block pages and empty pages count as failures, so it escalates instead of handing them over.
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
| `research` | `POST /research` | Search, then read the top results in parallel. `mode="answer"` writes a short answer from those pages only, with [1] [2] citations |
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
| `article` | `true` returns only the main article |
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

## Benchmarks

**ACS wins some of these and loses others.** Everything run here used one home PC (16 threads, 16 GB) on 2026-12-23,
with other people's data and scoring code unless it says otherwise (newer suites are dated). How to rerun each one, and who made each dataset:
[benchmarks/README.md](benchmarks/README.md).

| Where ACS does best | ACS | Compared with | Read this with it |
|---|---|---|---|
| Bot-protected pages, 100 URLs | **68** | Scrapling 38 | ACS was fixed using this same set; the others ran untuned, on an earlier day |
| Live agent tasks (LexBench), whole page | **48 to 56 %** | Crawl4AI 39 to 41 % | needs `main_content=false` |
| Live pages, wanted text F1, 100 pages | **0.567** in 2.2 s | Scrapling 0.528 in 9.0 s | failures on these pages were later used to fix ACS |
| Product price without a model (F1) | **0.763** | extruct 0.661 | paid services with models score higher |

**Where others beat ACS:** default (main-content) output on LexBench, success against paid cloud services, article text
(trafilatura), PDF to Markdown (narrowly) and speed on bot-protected pages (median about 19 s). Hard multi-step questions$
are weak too: 7 to 8 % with one search. Every result is below.

<details>
<summary><b>Every benchmark, with its source and catches</b></summary>

**Task success on [LexBench-Web-Fetch](https://arxiv.org/abs/2612.28703)** (made by Lexmount, who sell a fetch tool),
100 live tasks ACS was not tuned on:

| ACS, whole page | Crawl4AI | ACS, default | Firecrawl | Scrapling | curl_cffi |
|---|---|---|---|---|---|
| **56 %** | 39 % | 37 % | 35 % | 32 % | 27 % |

ACS returns the main content by default, and tasks that need menus, lists or comments then fail. Pass
`main_content=false` for the whole page, which is what Crawl4AI returns.

Repeated on 2026-12-25 with 100 tasks no earlier run of ours had used: ACS whole page **48 %**, Crawl4AI 41 %,
ACS default 33 % ([run](benchmarks/results/lexbench-fresh/report.md)). The gap between the two ACS numbers is what
main-content trimming costs here.

A third set of 100 untouched tasks, run with the reader described below: ACS whole page **53 %**, ACS default 39 %,
Crawl4AI 39 % ([run](benchmarks/results/lexbench-reader/report.md)). Different tasks from the run above, so the two do not
show how much the reader changed; the default still loses 14 tasks in 100 to trimming.

**Bot-protected pages** ([web-data-frontier-benchmark](https://github.com/usestring/web-data-frontier-benchmark), 100 URLs):

| **ACS** | Scrapling | curl_cffi | Crawl4AI | Firecrawl (self-hosted) | Playwright |
|---|---|---|---|---|---|
| **68** | 38 | 29 | 26 | 23 | 18 |

ACS is from 2026-12-26 ([run](benchmarks/results/protected-2026-12-26/report.md)), the others from an earlier day, and
walls change from day to day. The same day, without its newest browser layer (`own_engine`, which needs Google Chrome
installed), ACS opened 56. One run each. ACS was fixed using this same set, and the other tools ran once, untuned. ACS is
slow here (median about 19 s).

**Live pages, wanted text retrieved** (100 pages of Firecrawl's dataset):

| | Got at least half | F1 | Median time | Peak RAM |
|---|---|---|---|---|
| **ACS** | 57 % | 0.567 | 2.2 s | 2.6 GB |
| Scrapling | 52 % | 0.528 | 9.0 s | 5.2 GB |

Failures on these pages were later used to fix ACS, so this one is not a blind test.

**The same dataset against published runs** (806 URLs, scored by WebCrawlerAPI's
[open harness](https://github.com/WebCrawlerAPI/scraping-benchmark)). The other rows are paid cloud services on their
own networks; ACS ran at home:

| Tool | Success | F1 | Median |
|---|---|---|---|
| Context.dev | 92.1 % | 0.176 | 2.9 s |
| Firecrawl cloud | 89.7 % | 0.539 | 3.6 s |
| Crawl4AI Cloud | 88.0 % | 0.562 | 1.4 s |
| WebCrawlerAPI | 88.0 % | 0.623 | 8.5 s |
| Jina | 86.8 % | 0.184 | 5.5 s |
| Spider | 84.0 % | 0.520 | 5.4 s |
| **ACS** (2026-12-24) | **81.0 %** | 0.603 | 2.2 s |
| Crawlbase | 70.0 % | 0.493 | 10.1 s |

ACS loses to the cloud services on success: most of its misses are bot checks that a home connection does not get past.
On the same PC and the same 806 URLs, counting every answer a tool called a success: Scrapling 83.3 %, ACS whole page
83.0 %, ACS default 81.0 %, Crawl4AI 74.4 %. Without error pages counted as success: ACS whole page 82.9 %, ACS default
80.9 %, Scrapling 78.2 %, Crawl4AI 73.0 %. ACS was run on 2026-12-24, the other two on 2026-12-23; between two ACS
runs a day apart, 12 pages that had passed failed and 14 that had failed passed, mostly bot checks.

**Text from saved pages**, no network (higher F1 is better):

| | [WCXB](https://arxiv.org/abs/2605.21097) held-out, 511 pages, 7 types | [Scrapinghub](https://github.com/scrapinghub/article-extraction-benchmark), 181 articles |
|---|---|---|
| trafilatura | 0.864 | 0.958 |
| ACS text | 0.895 | 0.943 |
| ACS markdown | 0.893 | 0.929 |

ACS puts the page's headline on top, and no Scrapinghub answer begins with it. Scored without the headline ACS adds,
ACS `text` is 0.950.

For pages that are not articles (forums, products, category and service pages), ACS uses its own reader: a small model
that scores every block of the page, plain Python, no model call ([how it was tested](benchmarks/README.md)). Articles
stay on trafilatura. The best published figure on the WCXB test pages is rs-trafilatura's 0.903, so ACS is close to it,
not ahead. On the 309 test pages from sites the model never saw in training, the gain over ACS without the reader is
smaller: 0.881 to 0.892.

**Main content of saved pages** ([WebMainBench](https://github.com/opendatalab/WebMainBench), 545 pages, 2026-12-26,
text match, link addresses left out): ACS `text` 0.794, ACS `markdown` 0.792, trafilatura 0.782. That is level:
the difference is within the noise.

**Browser control** ([our own 24 tasks](benchmarks/browser/), judged by the test site, no AI model):

| | ACS `browser` | Playwright MCP | Chrome DevTools MCP |
|---|---|---|---|
| Tasks passed | 24 | 24 | 23 |
| Median time per task | 7.6 s | 6.3 s | 0.6 s |

ACS drives your real, logged-in Chrome in a minimized window; the other two ran headless. We wrote this test.

**Browser control on an independent test** ([browser-benchmark](https://github.com/BeLazy167/browser-benchmark),
2026-12-24, 10 runs): ACS passed 70 of 70 tasks reading 8,142 bytes per run (Playwright MCP's published figure: 20,032,
Chrome DevTools MCP's: 11,729). It is much slower than the headless tools: 33 s per run against their 2 to 23 s.

**PDF to Markdown** ([opendataloader-bench](https://github.com/opendataloader-project/opendataloader-bench), 200 PDFs,
2026-12-26): ACS 0.900 (it uses [liteparse](https://github.com/run-llama/liteparse)), above docling (0.882), behind the
best published 0.907. OCR reads English only.

**[scrapingbench](https://github.com/opencoredev/scraping-bench)** (2026-12-24; ACS was fixed against these tasks, so
not blind): scrape 39/40 (best published 38), map 15/15 (14), crawl 12/12 (12), search 24/27 and `research` 22/27
(25), graded against that day's real answers. Search has no index of its own: the engines alone score 12 and 10, and the
rest comes from reading versions, releases and founding years at their official source. Open-ended questions get only
what free engines return.

**Indian websites** (our own list, [48 public pages](benchmarks/india.csv): government, finance, shopping, travel, news,
Indian-language pages; 2026-12-24). A page passes with a 2xx answer and a string only the real page has:

| ACS | Scrapling | curl_cffi | Crawl4AI | Playwright |
|---|---|---|---|---|
| **44** | **44** | 39 | 38 | 26 |

A tie on count; ACS's median was 1.4 s against Scrapling's 8.5 s, with half the peak memory (2.1 GB, 4.3 GB). Seven
expected strings were wrong on the first run (every tool got the page) and were corrected before this scoring.

**Product fields without a model** ([product-extraction-benchmark](https://github.com/scrapinghub/product-extraction-benchmark) by Zyte,
F1 on the 69 product pages the rules were not written from, 2026-12-25). Diffbot and Zyte are paid services that use
models; their rows are their published outputs:

| Field | ACS | extruct | Diffbot | Zyte |
|---|---|---|---|---|
| price | 0.763 | 0.661 | 0.824 | 0.879 |
| sku | 0.650 | 0.524 | 0.760 | 0.846 |
| availability | 0.752 | 0.596 | 0.928 | 0.957 |

**Answering questions from the web** ([cloro's benchmark](https://github.com/cloro-dev/web-search-api-benchmark), 100
SimpleQA questions, one search each, graded by Claude Haiku, 2026-12-25): `search` 67 % correct (median 1.1 s),
`research` 65 % (18 s). After that run `research` was changed to return the passages that match the question; on the same
saved pages, on questions it was not tried on, correct answers went from 63 % to 73 %. On 100 FRAMES questions, which
need several facts chained together: `search` 7 %, `research` 8 %. **Read the SimpleQA figures as too high:** pages that
copy the test questions with their answers turn up in search results. In a later check of 80 questions, the answer was
in the top five results for 45 with those copies and 35 without them.

**Hidden instructions in pages** ([BrowseSafe-Bench](https://huggingface.co/datasets/perplexity-ai/browsesafe-bench),
3,680 pages), the `agent_warning` label: F1 0.676 (precision 0.995, recall 0.512). PromptGuard-2 scores 0.350 and
gpt-oss-safeguard 20B 0.790 in [their authors' paper](https://arxiv.org/abs/2511.20597). It is a warning, not protection.

**Scanned and complex PDFs** ([olmOCR-bench](https://github.com/allenai/olmocr), a fixed sample of 198, math left out):
ACS 0.462, edgeparse 0.306. GPU models score far higher.

**Tools no public benchmark covers** (`download`, `screenshot`, `page_metrics`, `discover_endpoints`, `social`): our own
check of each against something that is not ACS, 23 of 23 passed (2026-12-24). It shows they work, not that they beat
anyone. What tests each tool: [benchmarks/COVERAGE.md](benchmarks/COVERAGE.md).

**What benchmarking fixed:** pages with a log-in box thrown away entirely; real pages flagged as bot checks; a circuit
breaker that switched the best method off for every site; articles returned with all their menus; 20-second clicks;
lost titles and headings; crawls that stopped after two pages; PDFs without headings or tables; unrelated pages
returned as search results.

</details>

## Which tool should you use?

| If you need | Use |
|---|---|
| To crawl whole sites at scale, or a hosted service with SDKs | [Firecrawl](https://github.com/firecrawl/firecrawl) (AGPL-3.0; some features are cloud-only) |
| A Python library with deep-crawl and extraction strategies | [Crawl4AI](https://github.com/unclecode/crawl4ai) (Apache-2.0) |
| A fast parser with stealth fetchers inside your own scraper | [Scrapling](https://github.com/D4Vinci/Scrapling) (BSD-3-Clause) |
| One local tool that lets an agent get through whatever a site does, including with your own logins | ACS (AGPL-3.0) |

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
- `extract` and `run_agent` need a model (any provider above, or your Claude Code plan), and their accuracy is not benchmarked.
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
| `ACS_AI_BASE_URL`, `ACS_AI_API_KEY`, `ACS_AI_MODEL` | AI features (cited answers, `extract`, `run_agent`) on **any provider with an OpenAI-compatible API**, hosted or on your own machine. `run_agent` needs a model that reads images. The model must accept the `temperature` setting |
| `GROQ_API_KEY`, `GEMINI_API_KEY` | Shortcuts for those two providers, no address or model needed. A Gemini key is also what the Gemini vision layer uses (`force_layer="gemini_vision"`) |
| `ACS_AI_BACKEND`, `ACS_CLAUDE_MODEL` | `ACS_AI_BACKEND` forces one backend. With no provider set, cited answers, `extract` and `run_agent` use the `claude` command of a logged-in [Claude Code](https://claude.com/claude-code), on your plan (model `haiku`; it gets no tools; never used by the public endpoint) |
| `ACS_GOOGLE_GAP_S` | `ask_google` spacing: question starts are 2.5 to 5 seconds apart (this is the upper value); they still run two at a time. After Google's unusual-traffic page it stops for 30 minutes and never tries to solve it |
| `SEARXNG_EXTRA_ENGINES` | SearXNG engines asked for on top of your instance's own (default `yandex,mwmbl`; queries go to those services; empty to stop) |
| `ANTHROPIC_API_KEY` | The Claude vision layer (reads a screenshot when the HTML is useless) |
| `FIRECRAWL_URL` / `FIRECRAWL_CLOUD_KEY` | A self-hosted Firecrawl, or hosted Firecrawl as a last resort for the hardest bot walls (uses credits) |
| `SEARXNG_URL` | Your SearXNG for search (default `http://127.0.0.1:8080`) |
| `CAMOUFOX_URL` | A Camoufox server on another machine (otherwise Camoufox runs locally) |
| `ACS_WORKER_URL` | A second machine running ACS: the `remote` layer, and where browser work is sent (see above) |
| `ACS_OFFLOAD` | `spill` (default: this PC first, the worker only when this PC is at its peak) \| `auto` (worker first, this PC when the worker cannot) \| `off` |
| `ACS_MAX_BROWSERS`, `ACS_MAX_MEMORY_PCT` | How hard ACS may push this machine (defaults: 2 browsers, 96 % RAM) |
| `ACS_SOFT_MEMORY_PCT` | The "peak" mark: above this % of RAM a machine counts as full and new browser work goes to the other PC (default 88 %) |
| `ACS_HOME` | Where `.env`, the database, logs and downloads live (default: the checkout, or `~/.acs` for a pip install) |
| `ACS_ALLOWED_HOSTS` | Extra host names the REST server answers to, besides `127.0.0.1` and `localhost` |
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

[AGPL-3.0](LICENSE): use it, change it and share it; if you share a changed version, or run one as a service others use,
you must publish your changes under the same licence. The connection snippets in [`docs/clients/`](docs/clients) are
[MIT](docs/clients/LICENSE), so you can paste them anywhere. Copyright (c) 2026 Ratnesh Dagli; ask if you need other
terms. Versions published up to commit `c062a8b` were released under MIT and stay MIT. The evaluators copied into
`benchmarks/third_party/` keep their own licences.
