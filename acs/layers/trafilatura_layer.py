"""Trafilatura layer — local clean article-text extraction (no external API).
force_layer=trafilatura or task=text. Returns cleaned text, not raw HTML.
"""
import time
from functools import partial

import httpx
from acs.models import CrawlRequest, CrawlResult
from acs.utils.netguard import httpx_guard
from acs.utils import egress, pageworker

_AVAILABLE = True

async def fetch(req: CrawlRequest) -> CrawlResult:
    from acs.utils.extract import extract
    t0 = time.monotonic()
    hooks = {} if req.allow_private else {"request": [httpx_guard]}
    async with httpx.AsyncClient(timeout=20, follow_redirects=True, event_hooks=hooks,
                                 proxy=await egress.for_request(req),
                                  headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}) as c:
        r = await c.get(req.url)
        r.raise_for_status()
    try:    # in the page helper: a crafted page can hold the parser for minutes, and this runs on the event loop
        text = await pageworker.arun(partial(extract, r.text, include_links=True, include_images=False,
                                             favor_recall=True, include_tables=True)) or ""
    except pageworker.TooSlow as e:
        return CrawlResult(url=req.url, task=req.task, success=False, layer="trafilatura", status_code=r.status_code,
                           error=f"trafilatura could not read this page ({e}): leave force_layer out")
    ms = int((time.monotonic() - t0) * 1000)
    return CrawlResult(url=req.url, task=req.task, success=bool(text), layer="trafilatura",
                       html=text, status_code=r.status_code, latency_ms=ms)
