"""Rotating proxy pool with per-domain memory.

Configure with env vars (any provider works: BrightData, Oxylabs, SmartProxy, plain lists):
  ACS_PROXIES     comma-separated proxy URLs, e.g.
                  http://user-zone-res:pass@brd.superproxy.io:22225,socks5://1.2.3.4:1080
  ACS_PROXY_FILE  path to a file with one proxy URL per line
No proxies configured -> pick() returns None and every layer goes direct.
Note: Chromium does not support authenticated SOCKS5; use http(s) for browser layers.
"""
import itertools
import os
import urllib.parse
from typing import List, Optional

from cachetools import TTLCache


def _load_pool() -> List[str]:
    pool = [p.strip() for p in os.environ.get("ACS_PROXIES", "").split(",") if p.strip()]
    path = os.environ.get("ACS_PROXY_FILE")
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            pool += [l.strip() for l in f if l.strip() and not l.startswith("#")]
    return pool


POOL: List[str] = _load_pool()
_rr = itertools.count()
_memory: TTLCache = TTLCache(maxsize=5000, ttl=86400)   # domain -> proxy that worked
_bad: TTLCache = TTLCache(maxsize=20000, ttl=600)       # (domain, proxy) -> cooling off


def pick(domain: str) -> Optional[str]:
    if not POOL:
        return None
    if domain in _memory:
        return _memory[domain]
    for _ in range(len(POOL)):
        p = POOL[next(_rr) % len(POOL)]
        if (domain, p) not in _bad:
            return p
    return POOL[next(_rr) % len(POOL)]  # all cooling off: rotate anyway


def report(domain: str, proxy: Optional[str], ok: bool) -> None:
    """ok=True pins the proxy to the domain; ok=False (403/429/challenge) rotates it out."""
    if not proxy:
        return
    if ok:
        _memory[domain] = proxy
    else:
        _memory.pop(domain, None)
        _bad[(domain, proxy)] = True


def to_playwright(proxy: str) -> dict:
    u = urllib.parse.urlparse(proxy)
    out = {"server": f"{u.scheme}://{u.hostname}:{u.port}" if u.port else f"{u.scheme}://{u.hostname}"}
    if u.username:
        out["username"] = urllib.parse.unquote(u.username)
        out["password"] = urllib.parse.unquote(u.password or "")
    return out
