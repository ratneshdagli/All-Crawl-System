# ACS benchmarks

No scraper vendor's own numbers, ours included, should be taken on trust. So these suites use **other people's data and
other people's scoring rules**, run every engine on one machine, and keep the raw pages so a score can be checked.

## The suites

| Suite | Question it answers | Data | Scoring | Who made it, and the catch |
|---|---|---|---|---|
| `extraction.py` | How clean is the text taken from a saved page? (no network) | [article-extraction-benchmark](https://github.com/scrapinghub/article-extraction-benchmark), 181 pages | Its own evaluator (4-word shingles) | Scrapinghub (Zyte). Articles only |
| `run.py --suite lexbench` | Did the tool deliver what the task needs from a live page? | [LexBench-Web-Fetch](https://huggingface.co/datasets/Lexmount/LexBench-Web-Fetch), 532 tasks ([paper](https://arxiv.org/abs/2612.28703)) | [Webstone](https://github.com/lexmount/webstone) 0.12.0 `score_attempt`, main-content scope | Lexmount, who sell a fetch product |
| `run.py --suite quality` | How much of the wanted text comes back from a live page? | [Firecrawl's dataset](https://huggingface.co/datasets/firecrawl/scrape-content-dataset-v1), 1000 pages | The window recall/precision/F1 of [scrape-evals](https://github.com/firecrawl/scrape-evals) | **Made by Firecrawl**, one of the engines compared |
| `run.py --suite protected` | Does the tool get past bot walls? | [web-data-frontier-benchmark](https://github.com/usestring/web-data-frontier-benchmark), 100 URLs | 2xx and the expected text | string.ai, who sell an unblocking service |

The licences of the two copied evaluators are next to them in `third_party/`. Datasets are downloaded at pinned versions
(except the protected list, which follows its repository's main branch) into `benchmarks/data/`, which is not committed.

## Run them

```bash
pip install -e ".[full]" && python -m acs.install     # engines and browsers
python benchmarks/extraction.py                        # offline, about a minute
python benchmarks/run.py --suite quality --n 100 --passes 2 --engines httpx,curl_cffi,trafilatura,playwright,crawl4ai,scrapling,acs
python benchmarks/run.py --suite lexbench --n 100 --engines curl_cffi,playwright,crawl4ai,scrapling,acs
python benchmarks/report.py benchmarks/results/<folder>
```

Add `firecrawl` to `--engines` when a Firecrawl answers at `FIRECRAWL_URL`. Scoring `lexbench` needs
[uv](https://docs.astral.sh/uv/), which runs Webstone in a throwaway environment.

Each run folder holds `report.md`, `report.html`, `results.csv`, `summary.json`, one `<engine>.jsonl` record per request
(status, latency, layer used, layers tried, error) and, locally only, the raw pages.

## Fairness rules

- Same machine, network, URL list, order seed, 90-second limit per URL and concurrency for every engine.
- Each engine runs in its own process; peak RAM is that process tree. A Firecrawl or Camoufox server running elsewhere
  is **not** counted, which flatters it.
- One attempt per URL. Failed requests count in every score and in latency.
- ACS runs with no saved cookies, no worker machine, and without your Chrome or any paid vision layer. Its social
  shortcuts are limited to the ones that need no login. A second pass (`--passes 2`) shows what per-site memory changes.
- Scoring is deterministic text matching. No language model judges anything.
- LexBench: an engine that returns a PDF or Office file as raw bytes scores as having returned no text.

## What these numbers cannot tell you

- Live pages change and bot walls react to your IP address. Rerun on your own network before relying on a result.
- One run is one sample. Differences of a few points between engines are noise at 100 URLs.
- Login-gated content, forms and multi-step tasks are not measured.
- None of the live suites is a neutral, widely adopted standard. We know of none.
