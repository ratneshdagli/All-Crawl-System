"""One small adapter per tool. Each returns what that tool got, with its default settings:
{status, html, markdown, error, final_layer, layers_tried}. `open()` returns (fetch, close)."""
import os

WAIT_MS = 2000      # the settle time ACS uses by default; the plain browser gets the same
TIMEOUT_S = int(os.environ.get("BENCH_TIMEOUT_S", 30))      # per navigation / request


def _r(status=None, html="", markdown=None, error=None, final_layer=None, layers_tried=None):
    return {"status": status, "html": html or "", "markdown": markdown, "error": error,
            "final_layer": final_layer, "layers_tried": layers_tried or []}


async def _nothing():
    return None


async def open_httpx():
    import httpx
    client = httpx.AsyncClient(follow_redirects=True, timeout=TIMEOUT_S)

    async def fetch(url):
        r = await client.get(url)
        return _r(r.status_code, r.text)
    return fetch, client.aclose


async def open_trafilatura():
    """The usual "no browser" pipeline: plain HTTP, then trafilatura's main-text extraction."""
    import trafilatura
    plain, close = await open_httpx()

    async def fetch(url):
        out = await plain(url)
        out["markdown"] = trafilatura.extract(out["html"], output_format="markdown", include_links=True) or ""
        return out
    return fetch, close


async def open_curl_cffi():
    from curl_cffi.requests import AsyncSession
    session = AsyncSession(impersonate="chrome", timeout=TIMEOUT_S)

    async def fetch(url):
        r = await session.get(url)
        return _r(r.status_code, r.text)
    return fetch, session.close


async def open_playwright():
    from playwright.async_api import async_playwright
    pw = await async_playwright().start()
    browser = await pw.chromium.launch(headless=True)

    async def fetch(url):
        page = await browser.new_page()
        try:
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT_S * 1000)
            await page.wait_for_timeout(WAIT_MS)
            return _r(resp.status if resp else 200, await page.content())
        finally:
            await page.close()

    async def close():
        await browser.close()
        await pw.stop()
    return fetch, close


async def open_crawl4ai():
    from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig
    crawler = AsyncWebCrawler(config=BrowserConfig(verbose=False))
    await crawler.start()

    async def fetch(url):
        res = await crawler.arun(url=url, config=CrawlerRunConfig(verbose=False, page_timeout=TIMEOUT_S * 1000))
        md = getattr(res.markdown, "raw_markdown", None) if res.markdown is not None else None
        # status_code is the first redirect hop; redirected_status_code is the page actually read
        status = getattr(res, "redirected_status_code", None) or res.status_code
        return _r(status or (200 if res.success else 500), res.html, md or str(res.markdown or ""),
                  None if res.success else (res.error_message or "failed")[:300])
    return fetch, crawler.close


async def open_scrapling():
    from scrapling.fetchers import StealthyFetcher

    async def fetch(url):
        resp = await StealthyFetcher.async_fetch(url, headless=True, timeout=TIMEOUT_S * 1000, wait=WAIT_MS)
        return _r(getattr(resp, "status", 200), resp.html_content)
    return fetch, _nothing


async def open_firecrawl():
    """A self-hosted or cloud Firecrawl at FIRECRAWL_URL (self-hosted has no anti-bot layer)."""
    import httpx
    base = os.environ.get("FIRECRAWL_URL", "http://127.0.0.1:3002").rstrip("/")
    key = os.environ.get("FIRECRAWL_API_KEY")
    client = httpx.AsyncClient(timeout=TIMEOUT_S + 40, headers={"Authorization": f"Bearer {key}"} if key else {})
    (await client.get(base + "/")).raise_for_status()      # fail the whole engine early if it is not there

    async def fetch(url):
        r = await client.post(f"{base}/v2/scrape", json={"url": url, "formats": ["rawHtml", "markdown"],
                                                        "timeout": TIMEOUT_S * 1000})
        body = r.json()
        data = body.get("data") or {}
        status = (data.get("metadata") or {}).get("statusCode") or r.status_code
        return _r(status, data.get("rawHtml"), data.get("markdown"),
                  None if body.get("success") else str(body.get("error"))[:300])
    return fetch, client.aclose


def _acs(only=None, main_content=True, your_chrome=False):
    """ACS's own router, in process. Never cookies, paid vision models or a second PC; the owner's Chrome only for
    `acs_chrome` (ACS as installed at level 4), which is run only when asked for by name."""
    async def open_():
        os.environ["ACS_OFFLOAD"] = "off"
        import acs  # noqa: F401  (loads .env and the optional extra site-packages)
        from acs import router
        from acs.models import CrawlRequest
        # social shortcuts: only the ones that need no login (the others read through the owner's Chrome)
        reach, detect = router.agent_reach_layer, router.agent_reach_layer.detect_channel
        reach.detect_channel = lambda url: (c if (c := detect(url)) in reach.PUBLIC_CHANNELS else None)
        skip = {"chrome", "cdp", "vision", "gemini_vision", "webcmd", "remote"} - ({"chrome"} if your_chrome else set())
        for name, chain in router.STEALTH_CHAINS.items():
            router.STEALTH_CHAINS[name] = [layer for layer in chain if layer not in skip]

        async def fetch(url):
            res = await router.run(CrawlRequest(url=url, task="html", timeout=TIMEOUT_S, use_cookies=False,
                                                force_layer=only, wait_ms=WAIT_MS))
            md = None
            if res.success and res.layer == "pdf":
                md = res.html                                   # already text
            elif res.success and res.html:
                page = res.model_copy(update={"task": "markdown"})
                md = (router._postprocess_markdown(page) if main_content else router._whole_page(page, True)).html
            winner = res.layer if res.success else None
            return _r(res.status_code if res.status_code else (200 if res.success else None), res.html, md,
                      None if res.success else (res.error or "failed")[:300], winner, res.layers_tried)

        fetch.forget = router._page_cache.clear      # for a second, "warm domain memory" pass
        return fetch, _nothing
    return open_


ENGINES = {
    "httpx": open_httpx, "trafilatura": open_trafilatura, "curl_cffi": open_curl_cffi, "playwright": open_playwright,
    "crawl4ai": open_crawl4ai, "scrapling": open_scrapling, "firecrawl": open_firecrawl, "acs": _acs(),
    "acs_full": _acs(main_content=False),     # main_content=false: the whole page, as Crawl4AI returns it
    "acs_chrome": _acs(your_chrome=True),
}


def opener(name: str):
    """A named engine, or "acs:<layer>" for one ACS layer on its own."""
    return _acs(name.split(":", 1)[1]) if name.startswith("acs:") else ENGINES[name]
