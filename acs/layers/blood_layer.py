"""Blood Browser (https://github.com/context-dot-dev/blood-browser), if you run it yourself: a small browser that is
tried before the Chrome-based ones. It is meant only as a shortcut: a page that is not a 200 with real text returns None
and ACS carries on as if it had not been asked.

Off unless ACS_BLOOD_URL and ACS_BLOOD_TOKEN are set. The token is required: without one it serves private addresses."""
import logging
import os
import time
import urllib.request
from typing import Optional

import httpx

from acs.models import CrawlRequest, CrawlResult
from acs.utils import session
from acs.utils.content import MAX_PAGE_BYTES
from acs.utils.detect import content_confidence, is_bot_challenge, is_low_quality, looks_unrendered, needs_js, visible_text
from acs.utils.netguard import private_host_reason

MIN_TEXT = 500                  # less text than this may be a page not yet filled in: let Chrome look
TIMEOUT_S = 15                  # a page it cannot do must not eat the time of the browsers after it
_DEFAULT_WAIT_MS = CrawlRequest.model_fields["wait_ms"].default


def wants(req: CrawlRequest) -> bool:
    """Whether this request is one Blood can be asked about. The router leaves it out of the chain otherwise, so it
    takes no browser slot and no time."""
    env_proxy = urllib.request.getproxies_environment()      # the container cannot be told to use it
    if not (os.environ.get("ACS_BLOOD_URL") and os.environ.get("ACS_BLOOD_TOKEN")) or "http" in env_proxy \
            or "https" in env_proxy or req.task not in ("text", "markdown", "html", "visible_text", "links") \
            or req.mobile or req.actions or req.scroll or req.proxy or req.allow_private \
            or req.wait_ms > _DEFAULT_WAIT_MS:
        return False
    return not (req.use_cookies and session.load(session.domain_of(req.url))[1])   # saved logins: a cookie layer's job


async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    if not wants(req):
        if req.force_layer != "blood":
            return None
        return _failed(req, "Leave force_layer out: Blood is not set up, or cannot do this kind of request.")
    base = os.environ["ACS_BLOOD_URL"].rstrip("/")
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S + 2, trust_env=False) as c:
            r = await c.post(f"{base}/v1/html", headers={"Authorization": f"Bearer {os.environ['ACS_BLOOD_TOKEN']}"},
                             json={"url": req.url, "json": True, "timeout_ms": TIMEOUT_S * 1000})
        r.raise_for_status()
        d = r.json()
        html, status, final = d.get("content") or "", d.get("status"), d.get("url") or req.url
    except (httpx.HTTPError, ValueError, AttributeError) as e:
        # 403 and friends are Blood refusing one page; a wrong token or a server error would fail every page
        if not isinstance(e, httpx.HTTPStatusError) or e.response.status_code == 401 or e.response.status_code >= 500:
            logging.getLogger("acs.blood").warning("Blood Browser at %s did not answer: %s", base, type(e).__name__)
        html, status, final = "", None, req.url      # not running, refused the page, or an unexpected answer
    if status != 200 or len(html) > MAX_PAGE_BYTES or await private_host_reason(final) \
            or len(visible_text(html)) < MIN_TEXT or is_bot_challenge(html, status) or is_low_quality(html) \
            or needs_js(html) or looks_unrendered(html) or content_confidence(html) in ("login_wall", "js_required"):
        if req.force_layer != "blood":
            return None
        return _failed(req, "Leave force_layer out: Blood did not return a clean page.")
    return CrawlResult(url=req.url, task=req.task, success=True, layer="blood", html=html, status_code=status,
                       latency_ms=int((time.monotonic() - t0) * 1000), final_url=final)


def _failed(req: CrawlRequest, error: str) -> CrawlResult:
    return CrawlResult(url=req.url, task=req.task, success=False, layer="blood", error=error)
