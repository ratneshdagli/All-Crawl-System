"""Layer T0: curl-cffi — TLS/JA3/HTTP2 fingerprint impersonation. No browser needed.
Faster than any browser-based approach. Beats most Cloudflare checks at network layer."""
import time
from typing import Optional
from urllib.parse import urljoin, urlparse

from acs.models import CrawlRequest, CrawlResult
from acs.utils.detect import is_bot_challenge
from acs.utils import session
from acs.utils.content import is_html_type, non_html_result
from acs.utils.netguard import redirect_reason as _redirect_reason
from acs.utils import egress

try:
    from curl_cffi.requests import AsyncSession
    _AVAILABLE = True
except ImportError:
    _AVAILABLE = False

# Impersonate browser fingerprints — chrome131 matches Chrome 131
_IMPERSONATE = "chrome131"


async def _get(s, req, kwargs):
    """Follow redirects by hand so every hop is checked before it is sent."""
    url, kw = req.url, dict(kwargs)
    for _ in range(10):
        r = await s.get(url, **kw)
        location = r.headers.get("location")
        if r.status_code not in (301, 302, 303, 307, 308) or not location:
            return r, None
        url = urljoin(url, location)
        reason = await _redirect_reason(req, url)
        if reason:
            return None, reason
        if urlparse(url).hostname != urlparse(req.url).hostname:
            kw["cookies"] = None   # saved cookies stay with the site they came from
            s.cookies.clear()
    return None, "too many redirects"


async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    if not _AVAILABLE:
        return None
    t0 = time.monotonic()
    cookies = session.as_dict(session.load(session.domain_of(req.url))[1]) if req.use_cookies else {}
    via = await egress.for_request(req)
    proxies = {"http": via, "https": via} if via else None
    # Bug 17: some sites (MakeMyTrip, GoIbibo) fail with HTTP/2 INTERNAL_ERROR — retry with HTTP/1.1
    for http2 in (True, False):
        try:
            kwargs = {"timeout": req.timeout, "allow_redirects": False,
                      "cookies": cookies or None, "proxies": proxies}
            if not http2:
                kwargs["http_version"] = "h1"
            # M5: use a mobile user-agent when req.mobile is set
            if req.mobile:
                kwargs["headers"] = {
                    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                                  "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
                }
            async with AsyncSession(impersonate=_IMPERSONATE) as s:
                r, redir_err = await _get(s, req, kwargs)
            ms = int((time.monotonic() - t0) * 1000)
            if redir_err:
                return CrawlResult(url=req.url, task=req.task, success=False, layer="curl_cffi",
                                   error=redir_err, latency_ms=ms)
            ct = r.headers.get("content-type", "")
            if not is_html_type(ct):
                return non_html_result(req, "curl_cffi", r.status_code, ct, r.content, ms)
            html = r.text
            if is_bot_challenge(html, r.status_code):
                return CrawlResult(url=req.url, task=req.task, success=False, layer="curl_cffi",
                                   html=html, status_code=r.status_code, error="bot challenge",
                                   latency_ms=ms)
            return CrawlResult(
                url=req.url, task=req.task, success=True, layer="curl_cffi",
                html=html, status_code=r.status_code, latency_ms=ms,
            )
        except Exception as e:
            err_str = str(e)
            if http2 and ("HTTP_2" in err_str or "INTERNAL_ERROR" in err_str or "GOAWAY" in err_str):
                continue  # retry without HTTP/2
            return CrawlResult(
                url=req.url, task=req.task, success=False, layer="curl_cffi",
                error=err_str, latency_ms=int((time.monotonic() - t0) * 1000),
            )
    return CrawlResult(url=req.url, task=req.task, success=False, layer="curl_cffi",
                       error="HTTP/2 and HTTP/1.1 both failed",
                       latency_ms=int((time.monotonic() - t0) * 1000))
