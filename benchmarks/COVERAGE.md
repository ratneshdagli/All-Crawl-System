# What is measured, tool by tool

Every MCP tool, what tests it, and whether anyone outside this project wrote that test. Numbers and their limits are in
[README.md](README.md). "Ours" means we wrote it: it shows the tool works, not that it beats anyone.

| Tool | Outside benchmark | Our own check | Not measured |
|---|---|---|---|
| `crawl` | WCXB, Scrapinghub, WebMainBench, LexBench, scrape-evals, the 806-page public set, the protected set, scrapingbench scrape, opendataloader-bench (PDF) | India list | |
| `crawl_batch` | scrapingbench crawl | | throughput against crawler frameworks |
| `crawl`, `research` (`agent_warning`) | BrowseSafe-Bench (hidden instructions) | | |
| `discover_endpoints` | scrapingbench map | `services.py` | quality of the hidden API list |
| `search`, `research` | cloro SimpleQA (67% / 73%) and FRAMES (7% / 8%, one search; see README); scrapingbench search (we do badly) | | |
| `browser` | browser-benchmark (BeLazy167) | `browser/run.py`, 24 tasks | agent tasks that need a model |
| `screenshot`, `page_metrics`, `download`, `social` | none found | `services.py` | |
| `health`, `clear_cookies` | none | unit tests | |
| `extract`, `run_agent`, `ask_google` | several, all graded by a language model | | **not measured**: needs a model API key |

## Benchmarks we found and have not run

| Benchmark | Why not |
|---|---|
| Model-graded agent and extraction sets (WebVoyager-style, MCP-Universe, MCP-RADAR, LLMStructBench, WebLists) | need a model API key |
| ParseBench | built for OCR and vision models (olmOCR-bench was run on a sample, see README.md) |
| techinz/browsers-benchmark (anti-bot) | not run yet |
| Crawler throughput tests | each measures its own server and hardware, so results do not compare |

Vendors also publish their own numbers (Firecrawl, context.dev and others). Where their pages and scorer are public we
run them on one machine instead of quoting them.
