"""Send browser-layer work to the second PC (the ACS worker) when that is the better place, and keep it here when not.

ACS_OFFLOAD=spill (default): run here; use the worker only when THIS PC is at its peak (no free slot, RAM high).
                            Measured: the worker PC is busy with the owner's own work and ran some layers 2x slower.
ACS_OFFLOAD=auto:           browser layers go to the worker first while it is healthy and has room, and run here
                            when the worker is down, full or slow.
ACS_OFFLOAD=off:            never use the worker.

Never offloaded, whatever the mode: the chrome and cdp layers (they use the owner's logged-in Chrome), anything
with a proxy, local/private targets, fill/submit actions, and sites with a saved cookie jar (the worker has none)
unless this PC is at its peak. Nothing secret is sent: the request is the same one a crawl would send.
"""
import logging
import os
import time
from collections import Counter

import httpx

from acs.models import WRITE_ACTIONS, CrawlRequest, CrawlResult
from acs.utils import limits, session

log = logging.getLogger("acs.offload")

WORKER = os.environ.get("ACS_WORKER_URL", "http://127.0.0.1:8902")
def _auth() -> dict:
    t = os.environ.get("ACS_WORKER_TOKEN")
    return {"x-acs-worker-token": t} if t else {}


MODE = os.environ.get("ACS_OFFLOAD", "spill").strip().lower()
OFFLOADABLE = {"playwright", "patchright", "crawl4ai", "camoufox", "scrapling", "webcmd"}
TASKS = {"html", "text", "markdown", "visible_text", "screenshot", "mobile"}
PROBE_TTL_S = 10      # how long a good answer from the worker is trusted
BUSY_TTL_S = 15       # worker said it is full: look again soon
DOWN_TTL_S = 20       # worker did not answer: leave it alone for a while

_w = {"checked": 0.0, "ttl": 0.0, "ok": False, "layers": set(), "why": "not checked yet", "max": 1, "running": 0}
_inflight = 0         # requests this process has out at the worker right now
stats: Counter = Counter()
_last_why = ""


def why() -> str:
    return _last_why


def status() -> dict:
    """For /health: the mode, what the worker last said and how often work went there or came back."""
    return {"mode": MODE, "worker": {"ok": _w["ok"], "why": _w["why"], "layers": sorted(_w["layers"]),
                                      "running": _w["running"], "max_browsers": _w["max"]},
            "in_flight": _inflight, **dict(stats)}


def _unsuitable(layer: str, req: CrawlRequest) -> str | None:
    """Why this request must stay on this PC, or None."""
    if MODE not in ("auto", "spill"):
        return "offload is off"
    if os.environ.get("ACS_ROLE") == "worker":      # the worker's own :8902 is itself: it must never send work onwards
        return "this is the worker"
    if layer not in OFFLOADABLE:
        return f"{layer} runs only here"
    if req.task not in TASKS:
        return f"task {req.task} runs only here"
    if req.proxy:
        return "a proxy is set"
    if req.allow_private:
        return "a local address is the target"
    if any(k in WRITE_ACTIONS for a in req.actions or [] for k in a):
        return "fill/submit change pages"
    return None


async def _probe() -> None:
    now = time.monotonic()
    _w["checked"] = now                      # set first: concurrent callers use the old answer, not a second probe
    try:
        async with httpx.AsyncClient(timeout=3) as c:
            r = await c.get(f"{WORKER}/load", headers=_auth())
            if r.status_code == 401:
                raise PermissionError("the worker rejected our ACS_WORKER_TOKEN")
            r.raise_for_status()
            d = r.json()
        ok = bool(d.get("ok"))
        _w.update(ok=ok, layers=set(d.get("layers") or []), why=d.get("reason") or "", max=int(d.get("max_browsers") or 1),
                  running=int(d.get("running") or 0), ttl=PROBE_TTL_S if ok else BUSY_TTL_S)
    except Exception as e:
        _w.update(ok=False, layers=set(), running=0, ttl=DOWN_TTL_S,
                  why=f"worker unreachable ({str(e)[:80] or type(e).__name__})")


async def worker_ready(layer: str) -> bool:
    if time.monotonic() - _w["checked"] >= _w["ttl"]:
        await _probe()
    return _w["ok"] and layer in _w["layers"] and _inflight < _w["max"]


def _mark(ttl: float, reason: str) -> None:
    _w.update(ok=False, why=reason, ttl=ttl, checked=time.monotonic())


async def choose(layer: str, req: CrawlRequest, domain: str) -> str:
    """"worker" or "local" for this layer and request."""
    global _last_why
    no = _unsuitable(layer, req)
    if no:
        _last_why = no
        return "local"
    peak = limits.pressure()
    if MODE == "spill" and not peak:
        _last_why = "this PC has room"
        return "local"
    if req.use_cookies and not peak and session.load(domain)[1]:
        _last_why = "saved cookies for this site stay here"
        return "local"
    if await worker_ready(layer):
        return "worker"
    _last_why = _w["why"] or ("the worker has no free browser" if _inflight >= _w["max"] else f"{layer} is not on the worker")
    stats["kept_here_worker_unavailable"] += 1
    return "local"


async def run_on_worker(layer: str, req: CrawlRequest, timeout: float) -> CrawlResult | None:
    """The worker's answer, or None when it could not take the request (the caller then runs it here)."""
    global _inflight, _last_why
    seconds = max(5, min(int(timeout), 300))
    body = req.model_dump(exclude={"proxy", "allow_private", "use_cookies", "force_layer"}, exclude_none=True)
    body.update(force_layer=layer, timeout=seconds, use_cookies=False)
    _inflight += 1
    try:
        async with httpx.AsyncClient(timeout=seconds + 20) as c:
            r = await c.post(f"{WORKER}/crawl", json=body, headers={"x-acs-offload": "1", **_auth()})
    except Exception as e:
        _last_why = f"worker did not answer ({type(e).__name__})"
        _mark(DOWN_TTL_S, _last_why)
        stats["fell_back_down"] += 1
        return None
    finally:
        _inflight -= 1
    if r.status_code == 503:
        _last_why = "the worker is at its limit"
        _mark(BUSY_TTL_S, _last_why)
        stats["fell_back_busy"] += 1
        return None
    if r.status_code != 200:
        _last_why = f"worker answered HTTP {r.status_code}"
        stats["fell_back_error"] += 1
        return None
    try:
        res = CrawlResult.model_validate(r.json())
    except Exception:
        _last_why = "worker sent an unreadable answer"
        stats["fell_back_error"] += 1
        return None
    # "no browser / not installed / worker too busy" says nothing about the site: run it here instead
    if not res.success and any(t.endswith((":busy", ":missing")) for t in res.layers_tried):
        _last_why = f"worker could not run {layer} ({', '.join(res.layers_tried)})"
        stats["fell_back_busy"] += 1
        return None
    # no page and no HTTP status from the site (e.g. the worker's Camofox service is down or cannot open a browser):
    # that says nothing about the site, so run it here. A real verdict (403, 404, a bot wall page) keeps its answer.
    if not res.success and not res.html and res.status_code is None:
        _last_why = f"worker's {layer} gave no answer"
        stats["fell_back_busy"] += 1
        return None
    stats["sent"] += 1
    return res.model_copy(update={"layers_tried": [], "escalation_log": [*res.escalation_log, "ran on the worker PC"]})
