"""Layer 0: Plain HTTP fetch. No JS. Fastest path."""
import asyncio
import time
from typing import Optional
import httpx
from acs.models import CrawlRequest, CrawlResult
from acs.utils.detect import is_bot_challenge
from acs.utils import session
from acs.utils.content import is_html_type, non_html_result
from acs.utils.netguard import httpx_guard, redirect_reason as _redirect_reason
from acs.utils import egress

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
_MOBILE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"

async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    t0 = time.monotonic()
    cookies = session.as_dict(session.load(session.domain_of(req.url))[1]) if req.use_cookies else {}
    # M5: use a mobile user-agent when req.mobile is set
    headers = dict(HEADERS)
    if req.mobile:
        headers["User-Agent"] = _MOBILE_UA
    try:
        async with httpx.AsyncClient(headers=headers, follow_redirects=True, timeout=req.timeout,
                                     cookies=cookies, proxy=await egress.for_request(req),
                                     event_hooks={} if req.allow_private else {"request": [httpx_guard]}) as client:
            r = await client.get(req.url)
            ms = int((time.monotonic() - t0) * 1000)
            redir_err = await _redirect_reason(req, str(r.url))
            if redir_err:
                return CrawlResult(url=req.url, task=req.task, success=False, layer="httpx",
                                   error=redir_err, latency_ms=ms)
            ct = r.headers.get("content-type", "")
            if not is_html_type(ct):
                return await asyncio.to_thread(non_html_result, req, "httpx", r.status_code, ct, r.content, ms)
            html = r.text
            if is_bot_challenge(html, r.status_code):
                return CrawlResult(url=req.url, task=req.task, success=False, layer="httpx",
                    html=html, status_code=r.status_code, error="bot challenge", latency_ms=ms)
            return CrawlResult(url=req.url, task=req.task, success=True, layer="httpx",
                html=html, status_code=r.status_code, latency_ms=ms, final_url=str(r.url))
    except Exception as e:
        return CrawlResult(url=req.url, task=req.task, success=False, layer="httpx",
            error=str(e), latency_ms=int((time.monotonic()-t0)*1000))
