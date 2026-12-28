"""Layer: the user's real Chrome, through the ACS Chrome extension (extension/ folder).

The extension keeps a WebSocket open to the REST server (:8900/ext). Any ACS process asks the
REST server (POST /ext/fetch, token header) and the server relays to the extension.
Never available on the public endpoint: it browses with the user's own logins.
"""
import asyncio
import hmac
import itertools
import re
import secrets
import time
from contextvars import ContextVar
from pathlib import Path
from typing import Optional

import httpx

from acs.models import CrawlRequest, CrawlResult
from acs.utils.detect import is_bot_challenge
from acs.utils.netguard import redirect_reason

from acs import HOME
EXT_DIR = HOME / "extension"
_TOKEN_FILE = EXT_DIR / "acs_token.js"
REST = "http://127.0.0.1:8900"


def token() -> str:
    """Shared secret, kept in the extension folder (web pages cannot read it)."""
    try:
        m = re.search(r'"([A-Za-z0-9_\-]{20,})"', _TOKEN_FILE.read_text())
        if m:
            return m.group(1)
    except FileNotFoundError:
        pass
    t = secrets.token_urlsafe(32)
    try:
        with open(_TOKEN_FILE, "x") as f:   # exclusive: another process may be creating it too
            f.write(f'const ACS_TOKEN = "{t}";\n')
        return t
    except FileExistsError:
        return token()


def token_ok(given: str) -> bool:
    return hmac.compare_digest((given or "").encode(), token().encode())


# ---- server side: lives in the REST process ----
caller_gone = ContextVar("caller_gone", default=lambda: False)   # set by the /ext routes
RECONNECT_S = 5   # a dropped extension dials back after 1 s (background.js)


class Bridge:
    def __init__(self):
        self.ws = None
        self.version = None
        self.pending: dict = {}
        self.ids = itertools.count(1)
        self.lost = float("-inf")   # when the extension last dropped

    async def serve(self, ws):
        self.ws = ws
        try:
            while True:
                msg = await ws.receive_json()
                if msg.get("hello"):
                    self.version = msg.get("version")
                fut = self.pending.pop(msg.get("id"), None)
                if fut and not fut.done():
                    fut.set_result(msg)
        finally:
            if self.ws is ws:
                self.ws, self.version = None, None
                self.lost = time.monotonic()
            for fut in self.pending.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("extension disconnected"))
            self.pending.clear()

    async def call(self, op: str, wait: float, **args) -> dict:
        # Ride out a short drop. The time spent comes out of `wait`, so a command is never sent after
        # the caller has given up. An extension that was never there fails at once.
        began = time.monotonic()
        if began - self.lost < 60:
            while not self.ws and time.monotonic() - began < min(RECONNECT_S, wait / 2):
                await asyncio.sleep(0.25)
        if caller_gone.get()():   # never click or type for a caller who has already hung up
            raise ConnectionError("the caller gave up before the command was sent")
        if not self.ws:
            raise ConnectionError("ACS Chrome extension is not connected (load extension/ in Chrome)")
        i = next(self.ids)
        fut = asyncio.get_running_loop().create_future()
        self.pending[i] = fut
        await self.ws.send_json({"id": i, "op": op, **args})
        try:
            return await asyncio.wait_for(fut, wait - (time.monotonic() - began))
        finally:
            self.pending.pop(i, None)


bridge = Bridge()


# ---- layer: callable from any ACS process ----
_AVAILABLE = EXT_DIR.exists()


async def connected() -> bool:
    try:
        async with httpx.AsyncClient(timeout=3) as c:
            r = await c.get(f"{REST}/ext/status", headers={"x-acs-token": token()})
            return r.json().get("connected", False)
    except Exception:
        return False


async def cookies_file(domain: str, path: Path) -> bool:
    """Write the user's Chrome cookies for `domain` as a Netscape cookies.txt (yt-dlp format)."""
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            d = (await c.post(f"{REST}/ext/cookies", headers={"x-acs-token": token()},
                              json={"domain": domain})).json()
    except Exception:
        return False
    if not d.get("ok") or not d.get("cookies"):
        return False
    lines = ["# Netscape HTTP Cookie File"]
    for ck in d["cookies"]:
        dom = ck["domain"] if ck.get("hostOnly") or ck["domain"].startswith(".") else "." + ck["domain"]
        lines.append("\t".join([dom, "FALSE" if ck.get("hostOnly") else "TRUE", ck["path"],
                                "TRUE" if ck["secure"] else "FALSE", str(ck["expires"]), ck["name"], ck["value"]]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


def _ext_error(e: Exception) -> str:
    """A timeout has no message text; say what happened and what to do instead of 'chrome extension: '."""
    why = str(e) or type(e).__name__
    return (f"chrome extension: {why}. Chrome did not answer in time (it is probably busy or the PC is slow). "
            "Wait about 2 minutes and retry once; do not retry in a loop.")


async def ask_google(query: str, timeout: int = 90) -> dict:
    """Google AI Mode through the user's own Chrome: a new tab, the question typed, the answer read."""
    try:
        async with httpx.AsyncClient(timeout=timeout + 60) as c:
            r = await c.post(f"{REST}/ext/ask_google", headers={"x-acs-token": token()},
                             json={"query": query, "timeout": timeout})
        return r.json()
    except Exception as e:
        return {"ok": False, "error": _ext_error(e)}


async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    t0 = time.monotonic()

    def fail(msg, status=None):
        return CrawlResult(url=req.url, task=req.task, success=False, layer="chrome", error=msg,
                           status_code=status, latency_ms=int((time.monotonic() - t0) * 1000))

    try:
        async with httpx.AsyncClient(timeout=req.timeout + 30 + 12 * len(req.actions or []) + 25 * req.scroll) as c:
            r = await c.post(f"{REST}/ext/fetch", headers={"x-acs-token": token()},
                             json={"url": req.url, "wait_ms": req.wait_ms, "timeout": req.timeout,
                                   "scroll": req.scroll, "actions": req.actions or [],
                                   "shot": req.task if req.task in ("screenshot", "mobile") else ""})
        d = r.json()
    except Exception as e:
        return fail(_ext_error(e))
    if r.status_code != 200 or not d.get("ok"):
        return fail(f"chrome extension: {d.get('error') or d.get('detail') or r.status_code}", d.get("status"))
    html, status = d.get("html") or "", d.get("status")
    redir = await redirect_reason(req, d.get("url") or req.url)
    if redir:
        return fail(redir)
    if is_bot_challenge(html, status):
        return fail("bot challenge", status).model_copy(update={"html": html})
    if status and status >= 400:
        return fail(f"HTTP {status}", status)
    return CrawlResult(url=req.url, task=req.task, success=True, layer="chrome", html=html,
                       status_code=status, escalation_log=d.get("action_log") or [], screenshot_b64=d.get("shot_b64"), final_url=d.get("url"),
                       latency_ms=int((time.monotonic() - t0) * 1000))
