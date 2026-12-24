"""ACS on scrapingbench (https://github.com/opencoredev/scraping-bench, MIT): its four tracks' core tasks, each
tool called once with the task's own input. Writes what ACS returned; grade.mjs grades it with their code.

    git clone https://github.com/opencoredev/scraping-bench <dir> && (cd <dir> && npm ci)
    python benchmarks/scrapingbench/run.py <dir> <out.json> [scrape search research map crawl]
    node --experimental-strip-types benchmarks/scrapingbench/grade.mjs <dir> <out.json>
"""
import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

os.environ["ACS_OFFLOAD"] = "off"
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import acs  # noqa: E402,F401
from acs import research, router, spider  # noqa: E402
from acs.models import CrawlRequest  # noqa: E402

# never the owner's Chrome, cookies, paid models or a second PC (same as benchmarks/engines.py)
for name, chain in router.STEALTH_CHAINS.items():
    router.STEALTH_CHAINS[name] = [x for x in chain if x not in {"chrome", "cdp", "vision", "gemini_vision", "webcmd", "remote"}]


def markdown(res):
    if res.layer == "pdf":
        return res.html or ""
    return router._postprocess_markdown(res.model_copy(update={"task": "markdown"})).html or ""


async def page(url, task="html"):
    return await router.run(CrawlRequest(url=url, task=task, timeout=60, use_cookies=False))


async def scrape(inp):
    r = await page(inp["url"])
    if not (r.success and r.html):
        raise RuntimeError(r.error or "failed")
    return {"track": "scrape", "markdown": markdown(r), "finalUrl": None}


async def search(inp):
    out = await research.search(inp["query"], max_results=10)
    if not out["results"]:
        raise RuntimeError("; ".join(out["errors"]))
    return {"track": "search", "source": out["source"], "hits": [
        {"url": h["url"], "title": h.get("title", ""), "snippet": h.get("content", ""), "lookup": "source" in h} for h in out["results"]]}


async def research_(inp):
    """The `research` tool as an agent calls it: search, then the top pages' text. No model."""
    out = await research.research(inp["query"])
    if not out["results"]:
        raise RuntimeError("; ".join(out.get("search_errors") or ["no results"]))
    return {"track": "search", "source": out["search_source"], "hits": [
        {"url": h["url"], "title": h.get("title", ""), "snippet": "", "content": h.get("content", ""),
         "lookup": str(h.get("source", "")).startswith("lookup:")} for h in out["results"]]}


async def map_(inp):
    r = await page(inp["site"], "endpoints")
    if not r.success:
        raise RuntimeError(r.error or "failed")
    return {"track": "map", "urls": r.links or []}


async def crawl(inp):
    pages, got = [], {}
    real = router.run

    async def keep(req):                 # run_spider reports progress only: keep the pages it fetched
        res = await real(req)
        got[req.url] = res
        return res
    router.run = keep
    try:
        async for ev in spider.run_spider(inp["site"], max_pages=inp["maxPages"], include=[re.escape(urlparse(inp["site"]).path)]):
            if ev["type"] == "crawled" and ev["success"]:
                pages.append({"url": ev["url"], "markdown": markdown(got[ev["url"]])})
    finally:
        router.run = real
    return {"track": "crawl", "pages": pages}


async def main(bench, out, tracks):
    results = []
    for track in tracks or ["scrape", "search", "map", "crawl"]:
        name = "search" if track == "research" else track       # research answers the search tasks
        tasks = json.loads((bench / f"results/wb-v2-corrected/tasks/{name}.json").read_text(encoding="utf-8"))
        tasks = tasks if isinstance(tasks, list) else tasks["tasks"]
        core = {c["id"] for c in json.loads((bench / f"results/campaign-v2/core-{name}.json").read_text(encoding="utf-8"))}
        fn = {"scrape": scrape, "search": search, "research": research_, "map": map_, "crawl": crawl}[track]
        for t in [t for t in tasks if t["id"] in core]:
            await asyncio.sleep(float(os.environ.get("BENCH_PAUSE_S", "0")))    # free search engines block bursts
            t0 = time.monotonic()
            try:
                data, error = await asyncio.wait_for(fn(t["input"]), 300 if track == "crawl" else 90), None
            except (Exception, asyncio.CancelledError) as e:     # a cancelled fetch must not end the whole run
                data, error = None, f"{type(e).__name__}: {e}"[:300]
            ms = int((time.monotonic() - t0) * 1000)
            results.append({"task": t, "data": data, "error": error, "ms": ms})
            print(track, t["id"][:70], f"{ms / 1000:.1f}s", error or "ok", flush=True)
            out.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]))
