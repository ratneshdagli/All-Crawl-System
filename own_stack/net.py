"""No-JS fast loader: curl_cffi impersonating a real Chrome at the TLS/HTTP2 layer.

This is our "network engine". We do NOT reinvent a TLS stack (BoringSSL exists — ponytail rung 1);
curl_cffi already ships per-browser JA3/HTTP2 fingerprints. The value we add is coherence: the
impersonation target is pinned to the same Chrome family as the Disguise, so a target that fingerprints
the network layer and the JS layer sees one consistent browser.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Optional

try:
    from curl_cffi.requests import AsyncSession
    _AVAILABLE = True
except ImportError:
    _AVAILABLE = False

# curl_cffi 0.17 impersonation targets, newest first; we take the first it accepts.
_IMPERSONATE_CANDIDATES = ["chrome131", "chrome133", "chrome124", "chrome120"]


@dataclass
class NetResult:
    url: str
    status: Optional[int]
    html: str
    ok: bool
    layer: str = "own_net"
    error: Optional[str] = None
    ms: int = 0


def _impersonate() -> str:
    return _IMPERSONATE_CANDIDATES[0]


async def fetch(url: str, *, proxy: Optional[str] = None, mobile: bool = False,
                timeout: float = 20.0) -> NetResult:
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
            r = await s.get(url, impersonate=_impersonate(), timeout=timeout,
                            proxies=proxies, headers=headers or None, allow_redirects=True)
            return NetResult(url=url, status=r.status_code, html=r.text,
                             ok=r.status_code < 400, ms=int((time.monotonic() - t0) * 1000))
    except Exception as e:
        return NetResult(url=url, status=None, html="", ok=False, error=str(e)[:300],
                         ms=int((time.monotonic() - t0) * 1000))
