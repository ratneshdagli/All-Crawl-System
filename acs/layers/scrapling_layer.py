"""Layer 2.5: Scrapling StealthyFetcher — Playwright-based anti-bot with CF solving."""
import sys, time
from typing import Optional


try:
    from scrapling.fetchers import StealthyFetcher
    _AVAILABLE = True
except ImportError:
    _AVAILABLE = False

from acs.models import CrawlRequest, CrawlResult
from acs.utils.detect import is_bot_challenge
from acs.utils.netguard import redirect_reason
from acs.utils import egress

async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    if not _AVAILABLE:
        return None
    t0 = time.monotonic()
    try:
        fetch_kwargs = dict(
            headless=True,
            # no network_idle: ad-heavy pages never go quiet, so the fetch ran until the time budget was gone
            solve_cloudflare=True,
            timeout=req.timeout * 1000,
            wait=req.wait_ms or 0,
        )
        # C4: honour proxy so the caller's IP is not leaked
        via = await egress.for_request(req)
        if via:
            fetch_kwargs["proxy"] = via
        resp = await StealthyFetcher.async_fetch(req.url, **fetch_kwargs)
        redir = await redirect_reason(req, str(getattr(resp, "url", "") or ""))
        if redir:
            return CrawlResult(url=req.url, task=req.task, success=False, layer="scrapling",
                error=redir, latency_ms=int((time.monotonic()-t0)*1000))
        html = resp.html_content or ""
        status = getattr(resp, "status", 200) or 200
        if not html or is_bot_challenge(html, status):
            return CrawlResult(url=req.url, task=req.task, success=False, layer="scrapling",
                html=html, status_code=status, error="bot challenge",
                latency_ms=int((time.monotonic()-t0)*1000))
        result = CrawlResult(url=req.url, task=req.task, success=True, layer="scrapling",
            html=html, status_code=status, latency_ms=int((time.monotonic()-t0)*1000),
            final_url=str(getattr(resp, "url", "") or "") or None)
        if req.task == "endpoints":
            result.links = [el.attrib.get("href","") for el in resp.css("a[href]") if el.attrib.get("href","").startswith("http")]
        return result
    except Exception as e:
        return CrawlResult(url=req.url, task=req.task, success=False, layer="scrapling",
            error=str(e), latency_ms=int((time.monotonic()-t0)*1000))
