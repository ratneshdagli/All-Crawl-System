"""No-JS fast loader: curl_cffi impersonating a real Chrome at the TLS/HTTP2 layer.

This is our "network engine". We do NOT reinvent a TLS stack (BoringSSL exists — ponytail rung 1);
curl_cffi already ships per-browser JA3/HTTP2 fingerprints. The value we add is coherence: the
impersonation target is pinned to the same Chrome family as the Disguise, so a target that fingerprints
the network layer and the JS layer sees one consistent browser.
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Optional

from .fingerprint import installed_chrome_major

try:
    from curl_cffi.requests import AsyncSession
    _AVAILABLE = True
except ImportError:
    _AVAILABLE = False


@dataclass
class NetResult:
    url: str
    status: Optional[int]
    html: str
    ok: bool
    layer: str = "own_net"
    error: Optional[str] = None
    blocked: bool = False   # refused by the SSRF guard on a redirect hop, NOT a network error
    ms: int = 0


@lru_cache(maxsize=1)
def _supported_chrome() -> list:
    """(major, target) for curl_cffi's DESKTOP Chrome impersonation targets, newest first. Discovered
    at runtime so it self-adjusts when curl_cffi is upgraded -- the supported set is version-specific."""
    names: list = []
    try:
        import typing
        from curl_cffi.requests.impersonate import BrowserTypeLiteral
        names = [a for a in typing.get_args(BrowserTypeLiteral) if isinstance(a, str)]
    except Exception:
        try:
            from curl_cffi.requests import BrowserType
            names = [b.value for b in BrowserType]
        except Exception:
            names = []
    out = []
    for n in names:
        m = re.match(r"^chrome(\d+)a?$", n)   # desktop majors only: skip _android/_macos and bare 'chrome'
        if m:
            out.append((int(m.group(1)), n))
    out.sort(key=lambda t: t[0], reverse=True)
    return out


# curl_cffi presets whose built-in identity is WINDOWS desktop -- the current ones. Verified
# 2026-12-26 against tls.peet.ws for curl_cffi 0.17.0: the modern desktop presets 120-150 all ship a
# *macOS* UA + client hints (which would contradict our Windows engine on the fast path -- a site
# seeing a Mac fast path then a Windows engine from one IP); 151 and 152 ship Windows. (A few ancient
# presets are also Windows but far too stale to impersonate.) Extend this set when curl_cffi adds
# newer Windows presets; it is a small verified allowlist, not a guess.
_WINDOWS_PRESET_MAJORS = {151, 152}


def _pick(want: int, supported: list) -> str:
    """Pick a curl_cffi impersonation target COHERENT with our Windows engine: the Windows preset
    whose Chrome major is closest to the installed one. Each curl_cffi preset ships a self-consistent
    UA + client-hints + TLS, so we keep its UA (not override it) -- a 7-or-so major gap to the engine
    is like a browser mid-auto-update and is fine; a platform (Mac/Windows) mismatch is not, which is
    why we filter to Windows presets first. Fallback (no Windows preset in this curl_cffi) is the
    closest preset overall -- a last resort that reintroduces the OS mismatch."""
    if not supported:
        return "chrome"   # nothing discovered -> let curl_cffi choose its newest
    win = [t for t in supported if t[0] in _WINDOWS_PRESET_MAJORS]
    pool = win or supported
    return min(pool, key=lambda t: abs(t[0] - want))[1]


@lru_cache(maxsize=1)
def _impersonate() -> str:
    return _pick(installed_chrome_major(), _supported_chrome())


async def _guarded_get(s, url: str, guard, imp: str, timeout: float, proxies, headers, max_hops: int = 30):
    """GET with the redirect chain checked hop-by-hop: curl_cffi's own allow_redirects=True would
    follow a 30x to a private/local host unguarded (SSRF via redirect-to-metadata), and following
    manually also loses curl's own refusal of non-http schemes -- so a 302 to file:// would read a
    local file. We check scheme AND the guard on every hop, including the first. A refusal (bad scheme
    or guard) raises PermissionError(reason) -> a block; exceeding max_hops raises a plain error ->
    treated as a transport failure (escalate), matching the unguarded path."""
    from urllib.parse import urljoin
    for _ in range(max_hops):
        if not url.lower().startswith(("http://", "https://")):   # independent of the guard
            raise PermissionError("Blocked non-http(s) URL")
        reason = await guard(url)
        if reason:
            raise PermissionError(reason)
        r = await s.get(url, impersonate=imp, timeout=timeout, proxies=proxies,
                        headers=headers, allow_redirects=False)
        loc = r.headers.get("location")
        if r.status_code in (301, 302, 303, 307, 308) and loc:
            url = urljoin(url, loc)
            continue
        return r
    raise RuntimeError("too many redirects")   # NOT a block -> net.fetch leaves blocked=False


async def fetch(url: str, *, proxy: Optional[str] = None, mobile: bool = False,
                timeout: float = 20.0, guard=None) -> NetResult:
    if not _AVAILABLE:
        return NetResult(url=url, status=None, html="", ok=False, error="curl_cffi not installed")
    t0 = time.monotonic()
    if proxy and proxy.startswith("socks5://"):
        # socks5:// makes curl resolve the target host on the LOCAL resolver before dialing through the
        # proxy -- a DNS leak of what we are fetching, and of our real resolver. socks5h:// resolves at
        # the proxy (Tor), so no leak. Rewrite rather than silently leak.
        proxy = "socks5h://" + proxy[len("socks5://"):]
    proxies = {"http": proxy, "https": proxy} if proxy else None
    headers = {}
    if mobile:
        headers["User-Agent"] = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                                 "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
                                 "Mobile/15E148 Safari/604.1")
    try:
        # trust_env=False when we set a proxy: otherwise a NO_PROXY/no_proxy entry in the environment
        # (even "*") makes curl fetch DIRECT, exposing the real IP with no error. With an explicit
        # proxy we mean the proxy, always.
        async with AsyncSession(trust_env=proxy is None) as s:
            if guard is not None:
                r = await _guarded_get(s, url, guard, _impersonate(), timeout, proxies, headers or None)
            else:
                r = await s.get(url, impersonate=_impersonate(), timeout=timeout,
                                proxies=proxies, headers=headers or None, allow_redirects=True)
            return NetResult(url=url, status=r.status_code, html=r.text,
                             ok=r.status_code < 400, ms=int((time.monotonic() - t0) * 1000))
    except PermissionError as e:   # the guard refused a hop -- a block, not a network error
        return NetResult(url=url, status=None, html="", ok=False, blocked=True,
                         error=str(e)[:300], ms=int((time.monotonic() - t0) * 1000))
    except Exception as e:
        return NetResult(url=url, status=None, html="", ok=False, error=str(e)[:300],
                         ms=int((time.monotonic() - t0) * 1000))
