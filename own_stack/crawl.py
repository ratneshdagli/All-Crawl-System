"""crawl.fetch() — the public API. Net loader first; escalate to the Engine on a JS shell or a
bot wall. Same philosophy as ACS's router, but self-contained and built on our own two parts."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from . import net, engine, cookies

# Minimal, standalone block/shell detection (we do not import acs.utils.detect, to stay decoupled).
# Only INTERSTITIAL markers — the ones that appear on the block page itself. NOT widget markers like
# "cf-turnstile" / "challenge-platform": those also appear on normal pages that merely embed a
# Turnstile widget (login forms, nowsecure.nl's own pass page), so treating them as a block is a
# false positive.
_CHALLENGE = ("_cf_chl_opt", "cf_chl_opt", "just a moment", "checking your browser",
              "captcha-delivery.com", "px-captcha", "_incapsula_resource", "ddos-guard.net",
              "attention required!", "enable javascript and cookies to continue")
_JS_SHELL = ("__next", "__nuxt", "id=\"root\"", "id=\"app\"", "data-reactroot", "ng-app")


def _visible_len(html: str) -> int:
    return len(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(
        r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I))).strip())


def is_blocked(html: str, status: Optional[int]) -> bool:
    if status in (403, 429, 503):
        return True
    low = html.lower()[:40000]
    return _visible_len(html) < 5000 and any(s in low for s in _CHALLENGE)


def needs_render(html: str) -> bool:
    low = html.lower()
    return _visible_len(html) < 500 and any(s in low for s in _JS_SHELL)


@dataclass
class Fetch:
    url: str
    status: Optional[int]
    html: str
    ok: bool
    layer: str
    ms: int
    escalated: bool = False
    error: Optional[str] = None


def _net_is_real(n) -> bool:
    """Accept a net-only result only if it looks like the real page. A 202 (challenge queue) or a
    thin shell (<800 visible chars, even without a framework marker) is NOT the content -- escalate
    to the engine. Caught binance/imdb/compass/booking returning 2 KB 202 shells that ACS's browser
    layers passed."""
    return bool(n.ok and n.html and n.status and 200 <= n.status < 300 and n.status != 202
                and not is_blocked(n.html, n.status) and not needs_render(n.html)
                and _visible_len(n.html) >= 800)


def _hard_block(e) -> bool:
    return (e.status in (403, 429, 503)) or (not e.ok and e.status is None)


async def fetch(url: str, *, render: Optional[bool] = None, proxy: Optional[str] = None,
                geo: str = "US", behavior: bool = True, hidden: bool = False,
                reuse_session: bool = True, timeout: float = 30.0, guard=None) -> Fetch:
    """render=False forces net-only, render=True forces the engine, None auto-escalates.
    hidden=True runs the engine as a real (non-headless) Chrome kept off-screen.
    reuse_session=True (default) re-injects this (host, identity)'s saved cookies -- e.g. a
    cf_clearance from a previously-cleared challenge -- before navigation and saves them after a
    successful engine fetch. Whether that lets a later visit skip the challenge depends on the site and
    the IP; it is not benchmarked here. Cookies are scoped by proxy+geo so a direct session is never
    replayed through a proxy (that would link identities). Set False for a clean stateless measurement."""
    import hashlib
    from urllib.parse import urlparse
    # SSRF guard (injected, e.g. ACS netguard): refuse an obviously-bad entry URL up front so we launch
    # nothing for it. Redirect hops are still re-checked inside net.fetch and the engine's Fetch
    # interception -- this is just the cheap early exit.
    if guard is not None:
        reason = await guard(url)
        if reason:
            return Fetch(url, None, "", False, "guard", 0, error=reason)
    host = urlparse(url).hostname or ""
    use_jar = reuse_session and bool(host)
    # Scope by identity: a cf_clearance is bound to the IP+fingerprint it was minted under, so direct
    # and each proxy/geo get a separate jar.
    ctx = hashlib.sha1(f"{geo}|{proxy or 'direct'}".encode()).hexdigest()[:12] if use_jar else ""
    jar = cookies.load(host, ctx) if use_jar else []
    save_host = host if use_jar else None

    if render is not True:
        n = await net.fetch(url, proxy=proxy, timeout=min(timeout, 20), guard=guard)
        if n.blocked:   # guard refused a redirect hop: a block, not a bot wall -- do not escalate
            return Fetch(url, None, "", False, "guard", n.ms, error=n.error)
        if render is False:
            return Fetch(url, n.status, n.html, n.ok, n.layer, n.ms, error=n.error)
        if _net_is_real(n):
            return Fetch(url, n.status, n.html, True, n.layer, n.ms)

    e = await engine.fetch(url, proxy=proxy, geo=geo, behavior=behavior, hidden=hidden,
                           timeout=timeout, cookies=jar or None, save_host=save_host,
                           save_context=ctx, guard=guard)
    if e.blocked:   # guard refused the main doc: a block, not a bot wall -- don't clear the jar or retry
        return Fetch(url, None, "", False, "guard", e.ms, escalated=True, error=e.error)
    if _hard_block(e):
        # The injected session (if any) did not get us in -- it may be stale or flagged, so drop it so
        # it can't poison every future visit. Then retry with a FRESH identity: many walls flag the
        # first identity but let a different one through (observed: crunchbase, lululemon). The retry's
        # cookies belong to a throwaway fingerprint, so they are NOT persisted under this host.
        if jar and save_host:
            cookies.clear(host, ctx)
        e2 = await engine.fetch(url, proxy=proxy, geo=geo, behavior=behavior, hidden=hidden,
                                seed=f"retry::{host}", timeout=timeout, guard=guard)
        got2 = e2.status and 200 <= e2.status < 300
        got1 = e.status and 200 <= e.status < 300
        if (got2 and not got1) or (e2.ok and len(e2.html) > len(e.html)):
            e = e2
    return Fetch(url, e.status, e.html, e.ok, e.layer, e.ms, escalated=True, error=e.error)


async def fetch_and_extract(url: str, *, fmt: str = "markdown", **kw):
    """End-to-end: fetch (net -> engine escalation) then extract clean main content.
    Returns (Fetch, content). content is "" when the fetch failed, was empty, or is a block page --
    so a Cloudflare/PerimeterX interstitial is never handed back as if it were the article."""
    import asyncio
    f = await fetch(url, **kw)
    if not (f.ok and f.html) or is_blocked(f.html, f.status):
        return f, ""
    from .extract import extract
    return f, await asyncio.to_thread(extract, f.html, url, fmt)
