"""own_stack/cookies.py -- a tiny per-(host, identity) cookie jar on disk.

own_stack is otherwise stateless: a fresh Chrome profile per fetch, thrown away. That discards the
cf_clearance / session cookies a cleared Cloudflare challenge (or a login) produces, so every visit
re-runs the challenge. This persists them and re-injects on the next visit, so the challenge can be
skipped: faster and steadier.

Cookies are scoped by a CONTEXT tag (proxy + geo), not host alone: a cf_clearance is bound to the IP
and fingerprint it was minted under, so a cookie from a direct visit must never be replayed through
Tor/a proxy (that would link the two identities and leak the real IP) or vice versa. Different context
-> different file.

One JSON file per (host, context) under OWN_STACK_COOKIE_DIR (default own_stack/.cache/cookies).
Expired cookies are dropped on load. Values can be session tokens: the dir is gitignored and local
only; nothing here logs a value. Every function is best-effort and never raises.
"""
from __future__ import annotations

import json
import os
import re
import time

# CDP cookie fields worth keeping -- enough for Network.setCookies to faithfully restore the cookie,
# including partitionKey so a partitioned cf_clearance comes back partitioned.
_KEEP = ("name", "value", "domain", "path", "expires", "secure", "httpOnly", "sameSite", "partitionKey")
_DEFAULT_DIR = os.path.join(os.path.dirname(__file__), ".cache", "cookies")


def _dir() -> str:
    return os.environ.get("OWN_STACK_COOKIE_DIR") or _DEFAULT_DIR


def _path(host: str, context: str = "") -> str:
    # Strip everything but host chars so a hostile host string can't escape the dir; the context tag
    # keeps direct and proxied sessions in separate files.
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", host or "_")[:200]
    tag = re.sub(r"[^A-Za-z0-9]", "", context)[:32]
    name = f"{safe}__{tag}.json" if tag else safe + ".json"
    return os.path.join(_dir(), name)


def _fresh(c: dict, now: float) -> bool:
    e = c.get("expires")
    if e is None or e in (-1, 0):   # session cookie (no real expiry) -> keep
        return True
    try:
        return float(e) > now        # CDP expires is epoch seconds
    except (TypeError, ValueError):
        return True                  # unparseable expiry: keep rather than silently drop


def load(host: str, context: str = "") -> list[dict]:
    """Non-expired cookies stored for (host, context), or [] (never raises)."""
    try:
        with open(_path(host, context), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    now = time.time()
    return [c for c in data if isinstance(c, dict) and c.get("name") and _fresh(c, now)]


def save(host: str, cookies: list[dict], context: str = "") -> None:
    """Persist cookies for (host, context), keeping only the fields setCookies needs. Best-effort."""
    if not host or not cookies:
        return
    trimmed = [{k: c[k] for k in _KEEP if k in c}
               for c in cookies if isinstance(c, dict) and c.get("name")]
    if not trimmed:
        return
    try:
        os.makedirs(_dir(), exist_ok=True)
        tmp = _path(host, context) + f".{os.getpid()}.tmp"   # per-writer temp: no cross-process clobber
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(trimmed, fh)
        os.replace(tmp, _path(host, context))   # atomic publish
    except OSError:
        pass


def clear(host: str, context: str = "") -> None:
    """Drop a (host, context) jar -- e.g. after an injected session failed to get us in."""
    try:
        os.remove(_path(host, context))
    except OSError:
        pass
