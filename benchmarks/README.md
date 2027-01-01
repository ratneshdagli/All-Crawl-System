# ACS benchmarks

No scraper vendor's own numbers, ours included, should be taken on trust. So these suites use **other people's data and
other people's scoring rules**, run every engine on one machine, and keep the raw pages so a score can be checked.

## The suites

| Suite | Question it answers | Data | Scoring | Who made it, and the catch |
|---|---|---|---|---|
| `extraction.py` | How clean is the text taken from a saved page? (no network) | [article-extraction-benchmark](https://github.com/scrapinghub/article-extraction-benchmark), 181 pages | Its own evaluator (4-word shingles) | Scrapinghub (Zyte). Articles only |
| `run.py --suite lexbench` | Did the tool deliver what the task needs from a live page? | [LexBench-Web-Fetch](https://huggingface.co/datasets/Lexmount/LexBench-Web-Fetch), 532 tasks ([paper](https://arxiv.org/abs/2612.28703)) | [Webstone](https://github.com/lexmount/webstone) 0.12.0 `score_attempt`, main-content scope | Lexmount, who sell a fetch product |
| `run.py --suite quality` | How much of the wanted text comes back from a live page? | [Firecrawl's dataset](https://huggingface.co/datasets/firecrawl/scrape-content-dataset-v1), 1000 pages | The window recall/precision/F1 of [scrape-evals](https://github.com/firecrawl/scrape-evals) | **Made by Firecrawl**, one of the engines compared |
| `run.py --suite public` | The same pages other tools publish numbers for: the first 1,000 rows of Firecrawl's dataset | Same dataset, 806 URLs after dropping broken and dead ones | The functions of the [open harness](https://github.com/WebCrawlerAPI/scraping-benchmark), via `public_score.mjs` | **Dataset by Firecrawl, harness and published runs by WebCrawlerAPI**, both compared here |
| `run.py --suite protected` | Does the tool get past bot walls? | [web-data-frontier-benchmark](https://github.com/usestring/web-data-frontier-benchmark), 100 URLs | 2xx and the expected text | string.ai, who sell an unblocking service |

The licences of the two copied evaluators are next to them in `third_party/`. Datasets are downloaded at pinned versions
(except the protected list, which follows its repository's main branch) into `benchmarks/data/`, which is not committed.

Reader comments are kept by default, and the published ACS rows include them. With `comments=false` the same 181
pages score 0.949 (text) and 0.935 (markdown), against 0.943 and 0.929 (2026-12-27).

`extraction.py` prints a second, unranked ACS row without the headline ACS adds on top of the text: the Scrapinghub
answers hold the body alone (none of the 181 begins with the page's title). ACS itself keeps the headline.

`run.py --suite india` uses `india.csv`, our own list of public Indian sites (no public benchmark covers them), scored
like the protected suite on visible text. We picked the sites and the expected strings, and seven strings were corrected
after the first run because every tool had fetched the page. Bot walls depend heavily on the country and network you
run it from.

## Results

Everything run here used one home PC (16 threads, 16 GB) on 2026-12-23, with other people's data and scoring code
unless it says otherwise (newer suites are dated).

**Task success on [LexBench-Web-Fetch](https://arxiv.org/abs/2612.28703)** (made by Lexmount, who sell a fetch tool),
100 live tasks:

| ACS, whole page | Crawl4AI | ACS, default | Firecrawl | Scrapling | curl_cffi |
|---|---|---|---|---|---|
| **56 %** | 39 % | 37 % | 35 % | 32 % | 27 % |

ACS returns the main content by default, and tasks that need menus, lists or comments then fail. Pass
`main_content=false` for the whole page, which is what Crawl4AI returns.

Repeated on 2026-12-25 with 100 tasks no earlier run of ours had used: ACS whole page **48 %**, Crawl4AI 41 %,
ACS default 33 % ([run](results/lexbench-fresh/report.md)). The gap between the two ACS numbers is what
main-content trimming costs here.

A third set of 100 untouched tasks, run with the reader described below: ACS whole page **53 %**, ACS default 39 %,
Crawl4AI 39 % ([run](results/lexbench-reader/report.md)). Different tasks from the run above, so the two do not
show how much the reader changed; the default still loses 14 tasks in 100 to trimming.

**Bot-protected pages** ([web-data-frontier-benchmark](https://github.com/usestring/web-data-frontier-benchmark), 100 URLs):

ACS opened **68 of 100** (2026-12-26, [run](results/protected-2026-12-26/report.md)). The same day, without its
newest browser layer (`own_engine`, which needs Google Chrome installed), it opened 56. One run each; walls change from
day to day. ACS is slow here (median about 19 s).

**Live pages, wanted text retrieved** (100 pages of Firecrawl's dataset):

| | Got at least half | F1 | Median time | Peak RAM |
|---|---|---|---|---|
| **ACS** | 57 % | 0.567 | 2.2 s | 2.6 GB |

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

A re-run on 2027-01-01 (ACS default only): success 81.1 %, F1 0.641, the highest in this table, median 2.7 s. The
harness averages F1 over the pages that returned something, and ACS had more failures (110) than any other tool here.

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
that scores every block of the page, plain Python, no model call ([how it was tested](#the-reader-which-blocks-of-a-page-are-its-content)). Articles
stay on trafilatura. The best published figure on the WCXB test pages is rs-trafilatura's 0.903, so ACS is close to it,
not ahead. On the 309 test pages from sites the model never saw in training, the gain over ACS without the reader is
smaller: 0.881 to 0.892.

**Main content of saved pages** ([WebMainBench](https://github.com/opendatalab/WebMainBench), 545 pages, 2026-12-26,
text match, link addresses left out): ACS `text` 0.794, ACS `markdown` 0.792, trafilatura 0.782. That is level:
the difference is within the noise.

**Browser control** ([our own 24 tasks](browser/), judged by the test site, no AI model):

| | ACS `browser` | Playwright MCP | Chrome DevTools MCP |
|---|---|---|---|
| Tasks passed | 24 | 24 | 23 |
| Median time per task | 7.6 s | 6.3 s | 0.6 s |

ACS drives your real, logged-in Chrome in a minimized window; the other two ran headless. We wrote this test.

**Browser control on an independent test** ([browser-benchmark](https://github.com/BeLazy167/browser-benchmark),
2026-12-30, 10 runs): ACS passed 70 of 70 tasks reading 5,040 bytes per run (the lowest published figure is 5,994;
Playwright MCP's: 20,032). A run takes 6.7 s with `fast=True` and 19 s without, against their 2 to 23 s.

**PDF to Markdown** ([opendataloader-bench](https://github.com/opendataloader-project/opendataloader-bench), 200 PDFs,
2026-12-30): ACS 0.900, and 0.903 with `ACS_PDF_LINKS=0` (it uses [liteparse](https://github.com/run-llama/liteparse)),
behind the best published 0.907. OCR reads English only.

**[scrapingbench](https://github.com/opencoredev/scraping-bench)** (2026-12-24): scrape 39/40, map 15/15,
crawl 12/12, search 24/27 and `research` 22/27, graded against that day's real answers. Search has no index of its own: the engines alone score 12 and 10, and the
rest comes from reading versions, releases and founding years at their official source. Open-ended questions get only
what free engines return.

**Indian websites** (our own list, [48 public pages](india.csv): government, finance, shopping, travel, news,
Indian-language pages; 2026-12-24). A page passes with a 2xx answer and a string only the real page has:

| ACS | Scrapling | curl_cffi | Crawl4AI | Playwright |
|---|---|---|---|---|
| **44** | **44** | 39 | 38 | 26 |

A tie on count; ACS's median was 1.4 s against Scrapling's 8.5 s, with half the peak memory (2.1 GB, 4.3 GB). Seven
expected strings were wrong on the first run (every tool got the page) and were corrected before this scoring.

**Product fields without a model** ([product-extraction-benchmark](https://github.com/scrapinghub/product-extraction-benchmark) by Zyte,
F1 on the 69 product pages the rules were not written from, 2026-12-30). Diffbot and Zyte are paid services that use
models; their rows are their published outputs:

| Field | ACS | extruct | Diffbot | Zyte |
|---|---|---|---|---|
| price | 0.832 | 0.661 | 0.824 | 0.879 |
| sku | 0.650 | 0.524 | 0.760 | 0.846 |
| availability | 0.752 | 0.596 | 0.928 | 0.957 |

**Answering questions from the web** ([cloro's benchmark](https://github.com/cloro-dev/web-search-api-benchmark), 100
SimpleQA questions, one search each, graded by Claude Haiku, 2026-12-25): `search` 67 % correct (median 1.1 s),
`research` 65 % (18 s). After that run `research` was changed to return the passages that match the question; on the same
saved pages, on questions it was not tried on, correct answers went from 63 % to 73 %. On 100 FRAMES questions, which
need several facts chained together: `search` 7 %, `research` 8 %. **Read the SimpleQA figures as too high:** pages that
copy the test questions with their answers turn up in search results. In a later check of 80 questions, the answer was
in the top five results for 45 with those copies and 35 without them.

**Splitting a question** (`research` with `mode="deep"`: up to two follow-up searches before the answer), 2027-01-01,
same grader, questions no earlier run of ours had used, `answer` and `deep` asked side by side:

| Questions | `answer` correct | `deep` correct | wrong answers, `answer` → `deep` | median time |
|---|---|---|---|---|
| FRAMES, 98 | 16 | 36 | 2 → 8 | 34 s → 59 s |
| SimpleQA, 99 | 72 | 81 | 4 → 4 | 33 s → 43 s |

It answers more, and on multi-step questions it is also wrong more often. Some search engines were blocking in every
row, for both modes. These questions differ from the ones above, so the two sets of figures do not compare.

**Hidden instructions in pages** ([BrowseSafe-Bench](https://huggingface.co/datasets/perplexity-ai/browsesafe-bench),
3,680 pages), the `agent_warning` label: F1 0.676 (precision 0.995, recall 0.512). gpt-oss-safeguard 20B scores 0.790 in [their authors' paper](https://arxiv.org/abs/2511.20597). It is a warning, not protection.

**Scanned and complex PDFs** ([olmOCR-bench](https://github.com/allenai/olmocr), a fixed sample of 198, math left out):
ACS 0.462, edgeparse 0.306. GPU models score far higher.

**Tools no public benchmark covers** (`download`, `screenshot`, `page_metrics`, `discover_endpoints`, `social`): our own
check of each against something that is not ACS, 23 of 23 passed (2026-12-24). It shows they work, not that they beat
anyone. What tests each tool: [benchmarks/COVERAGE.md](COVERAGE.md).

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

To compare with the published runs (needs Node):

```bash
git clone https://github.com/WebCrawlerAPI/scraping-benchmark ../scraping-benchmark && (cd ../scraping-benchmark && npm install)
python benchmarks/run.py --suite public --n 1000 --engines acs --concurrency 4 --out benchmarks/results/public
node benchmarks/public_score.mjs ../scraping-benchmark benchmarks/results/public
```

The other tools ran as cloud APIs on other dates, with their own timeouts (60-120 s) and concurrency. ACS runs on one
home PC with a 60 s budget per page (the other suites use 30 s; set `BENCH_TIMEOUT_S`). Compare success and content;
do not compare latency closely.

## PDF to Markdown: opendataloader-bench (not ours)

[opendataloader-bench](https://github.com/opendataloader-project/opendataloader-bench), 200 PDFs, deterministic scores.
Its own evaluator on ACS's `pdf_to_text`, 2026-12-26: **0.900 overall** (reading order 0.930, tables 0.806, headings
0.844), 0.6 s a file on CPU. ACS uses [liteparse](https://github.com/run-llama/liteparse) with Tesseract OCR (English
only) and falls back to pdfplumber, so this is largely liteparse's score. It was 0.827 with edgeparse and 0.564 with
plain pdfplumber text. Their published table: docling-based hybrid 0.907, nutrient 0.885, docling 0.882, edgeparse
0.837, opendataloader 0.831, pymupdf4llm 0.732, markitdown 0.589. On [olmOCR-bench](https://github.com/allenai/olmocr) (a fixed sample of 198 PDFs, math left out),
 the same setup scores 0.462 against edgeparse's 0.306; GPU models score far higher.

## Main-content extraction: WebMainBench (not ours)

[WebMainBench](https://github.com/opendatalab/WebMainBench), 545 saved pages (English and Chinese) with hand-made
Markdown, its own metric code (`webmain.py`).

| Output | text_edit | overall |
|---|---|---|
| trafilatura, as the benchmark configures it | 0.782 | 0.590 |
| ACS `text` (the default) | 0.794 | 0.614 |
| ACS `markdown` | 0.792 | 0.624 |
| ACS `text`, `article=true` | 0.795 | 0.565 |
| ACS `markdown`, `article=true` | 0.794 | 0.599 |

Measured 2026-12-26. `text` and `markdown` keep links as `[words](address)` and the answer keys are words only (6 of
545 hold links), so every row, trafilatura's included, gets the same clean-up as in `extraction.py`: addresses out,
`\[` unescaped. **On `text_edit` ACS and trafilatura are level**: +0.012 is within the noise (paired 95% interval
-0.003 to +0.028; 273 pages better, 246 worse). `overall` favours ACS mostly on code and tables. Until that day this
runner scored the addresses as page text and we reported ACS behind (0.743): the fault was in our runner. Most of the
weakest ACS pages come out much too long. `text_edit` for trafilatura matches the published 0.783; `overall` does not
(published 0.401), probably because their run adds a language-model step for formulas. Do not compare these `overall`
numbers with their leaderboard.

## The reader: which blocks of a page are its content

`acs/reader.py` cuts a page into blocks and a small model (300 trees and a word table, 336 KB, 9 MB in memory) scores
each; `text` and `markdown` are cut out of the page's own tree from the blocks chosen. Pages it rates as articles stay
on trafilatura. `python benchmarks/train_reader.py` rebuilds the model from WCXB's development pages (CC BY 4.0,
Murrough Foley) and prints its score with no site in both training and scoring: F1 0.834 to 0.864 over all 1,497 pages,
0.720 to 0.773 on non-articles.

The pass marks were written down before the test pages were opened:

| Set | Mark | First run | Shipped |
|---|---|---|---|
| WCXB test, 511 pages, `text` | F1 up 0.015 or more | +0.038 | +0.029 (0.866 to 0.895) |
| WCXB test, `markdown` | up 0.010 or more | +0.044 | +0.034 (0.859 to 0.893) |
| Scrapinghub, 181 articles | falls 0.005 at most | **failed: -0.018** | -0.002 |
| WebMainBench, 545 pages, `markdown` text_edit (addresses counted, as then) | falls 0.010 at most | +0.002 | +0.010 |
| Median time per page | 20 ms more at most | **failed: +82 ms** | **failed: about +55 ms** (p95 370 ms) |
| Confidence shown to the caller | each band within 0.07 | **failed** | no number is shown |

The first run sent every page to the reader. The rule for a Scrapinghub fall was fixed in advance (articles go back to
the old path). The speed mark is
missed and shipped anyway: a smaller model would not close the gap. 202 of the 511 test pages come from sites that
also have pages in the development set; there the gain is +0.056, on the other 309 it is +0.011.

## Product fields without a model: product-extraction-benchmark (not ours)

[product-extraction-benchmark](https://github.com/scrapinghub/product-extraction-benchmark) by Zyte, 140 saved product
pages, its own matching. `extract` now returns what a page declares about itself (`acs/structured.py`), no model call.
`python benchmarks/products.py <clone>`. Rules were written looking at one half (by hash of the page id) only; these
are F1 on the other half, 69 pages, 2026-12-30:

| Field | ACS, no model | extruct baseline | Diffbot | Zyte |
|---|---|---|---|---|
| price | 0.832 | 0.661 | 0.824 | 0.879 |
| sku | 0.650 | 0.524 | 0.760 | 0.846 |
| availability | 0.752 | 0.596 | 0.928 | 0.957 |

Diffbot and Zyte are paid services that use models; their rows are the outputs that repository publishes.

2026-12-26: a price the page only shows (in an element it calls a price, one amount, all such elements agreeing) is now
read too, on pages that sell something. Price F1 went from 0.719 to 0.763, recall 0.612 to 0.672, precision 0.872 to
0.882. A looser version scored 0.780 and was not shipped: it returned old prices and shipping charges as the price.

## Answering questions from the web: cloro's benchmark (not ours)

`searchqa/run.py` plugs ACS into [cloro's web search benchmark](https://github.com/cloro-dev/web-search-api-benchmark)
(MIT): SimpleQA questions, one search each, their reader and grader (Claude Haiku). First 100 questions, one run,
2026-12-25, with the version before the change below:

| Tool | Correct | Correct when it answered | Median time |
|---|---|---|---|
| `search` (engine snippets) | 67% | 94.4% | 1.1 s |
| `research` (page text) | 65% | 98.5% | 18 s |

Most misses were "not found": `research` kept the first 4,000 characters of each page, and the answer was further down.
It now returns the page's opening plus the passages that match the query. `searchqa/paired.py` compares the two on
identical saved pages (live reruns differ by more than the change does), on questions the method was not tried on:

| Same pages, 4,000 characters each | Answer is in the returned text (192 questions) | Correct (100 questions) |
|---|---|---|
| First 4,000 characters | 118 | 63% |
| Matching passages | 146 (149 is the most possible) | 73% |

The same harness on 100 FRAMES questions, which need several facts chained together, with one search each (2026-12-25):
`search` 7 % correct (70 % when it answered), `research` 8 % (73 %). One search is not enough for these; the figure
measures a single call, not an agent that searches again.

## Instructions hidden in pages: BrowseSafe-Bench (not ours)

A page can carry text meant for the agent reading it, not for people. `crawl` and `research` now add `agent_warning`
when they see it, saying where it was (comment, hidden element, attribute, visible text) without repeating it.
`injection_bench.py` scores that on [BrowseSafe-Bench](https://huggingface.co/datasets/perplexity-ai/browsesafe-bench)
(Perplexity, MIT), test split, 3,680 pages. The other rows are from
[the authors' paper](https://arxiv.org/abs/2511.20597), not run here.

| Detector | F1 | Precision | Recall | Needs |
|---|---|---|---|---|
| **ACS rules** | 0.676 | 0.995 | 0.512 | nothing: a few regular expressions, about 20 ms a page |
| gpt-oss-safeguard 20B, low | 0.790 | 0.986 | 0.658 | a 20B model |

On 2,008 real web pages (WCXB) it flagged 8 (0.4 %). A worded-with-care attack will pass. It is a warning label, not protection.

## scrapingbench (not ours)

[scrapingbench](https://github.com/opencoredev/scraping-bench), 2026-12-24, its model-free "answer was returned" score.
| Track | ACS |
|---|---|
| scrape | 39/40 |
| map | 15/15 |
| crawl | 12/12 |
| search (`search`) | 24/27 |
| search (`research`) | 22/27 |

**How the search numbers were made.** The task file's answers were frozen on 2026-10-19 and 11 had changed by
December, so `refresh.py` re-reads them from the source each task names (without using ACS's code). On the same runs:

| | today's answers | frozen answers | engines only, today's answers |
|---|---|---|---|
| `search` | 24/27 | 15/27 | 12/27 |
| `research` | 22/27 | 14/27 | 10/27 |

The gain comes from `acs/lookup.py`, which reads package
versions, GitHub releases, founding years and named pages from their official source when the query asks for one by
name. On 23 package questions worded differently it answered 18,
then 23 after one fix, and it stayed out of 20 unrelated questions. It does nothing for open-ended queries, where free
engines on a home address remain the limit. The three revenue tasks are not covered (SEC wants a contact address).

## The other tools (our own test)

No public benchmark that we found covers `download`, `screenshot`, `page_metrics`, `discover_endpoints` or `social`.
`services.py` calls each MCP tool and checks it against something that is not ACS (PyPI's checksums, the GitHub API,
YouTube oEmbed, a second HTML parse), including that private addresses are refused. 2026-12-24: **23/23**. We wrote it
and it is small: it shows the tools work, not that they beat anyone.

```bash
python benchmarks/services.py
```

## Browser tools on an independent test: browser-benchmark

[browser-benchmark](https://github.com/BeLazy167/browser-benchmark) (MIT, not ours) runs seven tasks on a local site
with no model; the site's request record decides. `browser/bbench.py` drives ACS through their flow and their checker,
unchanged. ACS, 10 runs on 2026-12-30: **70/70 tasks passed, 5,040 bytes read per flow; 6.7 s per flow with `fast=True`, 19 s without**.

Their published table (Linux, headless): the tools that pass all seven read 6,000 to 20,000 bytes per flow (agent-browser
7,929, Chrome DevTools MCP 11,729, Playwright MCP 20,032) and take 2 to 23 s. ACS reads the least. It is slower than most: it drives your own Chrome in a minimized window, and by
default moves the mouse like a person; `BENCH_FAST=1` runs it with `fast=True`. The adapter reads the page with `snapshot(mode="all")`;
ACS's default snapshot lists controls and headings only.

## Browser tools (our own test)

The seven tasks above are basic, so `benchmarks/browser/run.py` is a harder one of our own:
24 tasks on a local site, each built on something that breaks browser agents (frames from another origin, shadow DOM,
lazy lists, dialogs, sites that reject scripted clicks, new tabs, uploads). The server decides pass or fail. A script
finds each element by its visible name in the tool's own snapshot, so the result does not depend on a model.

```bash
npm install --prefix ../browser-tools @playwright/mcp chrome-devtools-mcp
python benchmarks/browser/run.py --tools acs,playwright,devtools --node-modules ../browser-tools/node_modules
```

Read it knowing that: **we wrote it, and ran it on the tool we build.** Playwright MCP and ACS both pass everything, so it no longer tells
them apart; harder tasks are welcome as pull requests. ACS drives your own Chrome in a minimized window, the other
two started a headless browser, so times are not like for like. Claude in Chrome is not included: only a model can
drive it, so it cannot be run by a script.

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
