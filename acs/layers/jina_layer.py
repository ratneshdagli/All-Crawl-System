"""Jina Reader layer — instant markdown via r.jina.ai (free, no key)."""
import time
import httpx

from acs.models import CrawlRequest, CrawlResult

_AVAILABLE = True


async def fetch(req: CrawlRequest) -> CrawlResult:
    t0 = time.monotonic()
    jina_url = f"https://r.jina.ai/{req.url}"
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get(jina_url, headers={
            "Accept": "text/plain",
            "X-No-Cache": "true",
        }, follow_redirects=True)
        r.raise_for_status()
    ms = int((time.monotonic() - t0) * 1000)
    return CrawlResult(
        url=req.url, task=req.task, success=True, layer="jina",
        html=r.text,
        status_code=r.status_code,
        latency_ms=ms,
    )
