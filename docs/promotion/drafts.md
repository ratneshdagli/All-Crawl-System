# Launch drafts (not posted)

Edit these into your own voice before posting. Numbers come from `benchmarks/results/`; re-check them against the README
on the day you post. Say what ACS does badly in the same post: it is what makes the rest believable.

Order: publish to PyPI and the MCP Registry first (`docs/publishing.md`), then one community at a time, a few days apart,
and stay to answer comments.

## Show HN

**Title:** Show HN: ACS – a local web access router for AI agents (MCP)

**Text:**

My agents kept failing on ordinary web pages: a 403, an empty JavaScript shell, a "Just a moment" screen, and no way
to tell which had happened. There are good tools for each case (curl_cffi, Playwright, Scrapling, Crawl4AI, Camoufox,
Firecrawl). ACS is the layer that picks between them: cheapest first, check the result is real content, escalate if
not, and as a last resort use your own Chrome.

I benchmarked it against the tools it wraps, mostly with other people's datasets and scoring code. The short version:
it leads on a live task benchmark when asked for the whole page (56% against Crawl4AI's 39%), ties Scrapling on
bot-protected pages (39 against 38, on a set I also debugged against), is behind plain trafilatura on article
extraction, behind the paid cloud services on success, and weak at web search. The write-up is in the repo, including
the bugs the benchmarks found in my router.

MIT, runs locally, Python. I would like URLs where it fails.

https://github.com/ratneshdagli/All-Crawl-System

## r/LocalLLaMA and r/mcp

**Title:** I built an MCP server that routes a fetch through several crawlers, then benchmarked it against them

**Text:** What it does in three lines, the GIF, the benchmark tables copied from the README (with who made each dataset),
the "what still does not work" list, the install line. Ask: "Which page does your agent fail on?"

## r/selfhosted

**Title:** ACS: self-hosted web search, crawl and extract for your agents (Docker, MIT)

**Text:** Lead with what runs where: everything on your machine; SearXNG and Firecrawl optional in the compose file; no
keys needed to crawl; API bound to localhost, no login, do not expose it.

## Article (Dev.to or your blog)

**Title:** I built a web access router for AI agents. Here is how it performs against the individual crawlers.

1. The failure: a real example of an agent getting an empty page.
2. The idea: a router, not another crawler. The diagram.
3. How to benchmark this honestly: why vendor numbers need care, which four suites I used and who made each.
4. Results, including where ACS loses.
5. What the benchmark broke: the login-wall rule that threw away a contact page; the circuit breaker that switched off
   the best method for every site; `network_idle` waiting forever on ad-heavy pages; a PDF returned as raw bytes.
6. What is still unsolved.
7. Install line, request for failing URLs.

Section 5 is the part people will share. Write it from the commit history.

## One-minute video

| Seconds | Screen | Voice |
|---|---|---|
| 0–8 | An agent asks for a page and gets "Just a moment..." | "Your agent asked for a page. It got a bot check." |
| 8–15 | The same request through ACS; the escalation log appears | "ACS tries the cheap way, notices it failed, and moves up." |
| 15–30 | Clean markdown arrives | "You get the content, and a note on how it was fetched." |
| 30–42 | `browser` tool opening a site in your Chrome | "Need a login? It can use your own Chrome, with guards." |
| 42–52 | The benchmark table | "Measured against the tools inside it, losses included." |
| 52–60 | Install line and repository | "One command. MIT. Send me the pages it fails on." |

## Asking developers directly

"I am collecting URLs that agents fail on. If you have one, could you open an issue with the URL and what you expected?"
Specific, small, and it improves the product.
