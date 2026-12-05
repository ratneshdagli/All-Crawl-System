"""Layer: webcmd (CloakBrowser, a stealth Chromium) driven through `webcmd browser run`.

webcmd >= 0.8 needs a named session and takes a Playwright program on stdin.
"""
import asyncio
import json
import os
import shutil
import time
from typing import Optional

from acs.utils.limits import run_proc
from acs.models import CrawlRequest, CrawlResult
from acs.utils.detect import is_bot_challenge
from acs.utils.netguard import redirect_reason

WEBCMD = os.environ.get("ACS_WEBCMD") or shutil.which("webcmd") or ""   # optional extra; layer skipped without it
_AVAILABLE = bool(WEBCMD) and os.path.exists(WEBCMD)
_session: Optional[str] = None
# ponytail: one webcmd session runs one program at a time (SESSION_BUSY otherwise); a session pool if throughput matters.
_lock = asyncio.Lock()


async def _run(args, stdin: bytes = b"", timeout: int = 60):
    try:
        _, out, err = await run_proc(WEBCMD, *args, timeout=timeout, stdin=stdin)
    except asyncio.TimeoutError:
        raise TimeoutError(f"webcmd timed out after {timeout}s")
    return out.decode("utf-8", errors="replace"), err.decode("utf-8", errors="replace")


async def _session_id() -> str:
    """Reuse an existing 'acs-*' session; create one if none exists."""
    global _session
    if _session:
        return _session
    out, _ = await _run(["session", "list", "-f", "json"], timeout=30)
    try:
        rows = json.loads(out)
        rows = rows.get("sessions", rows) if isinstance(rows, dict) else rows
        _session = next((r["id"] for r in rows if str(r.get("id", "")).startswith("acs-")), None)
    except (ValueError, TypeError, KeyError):
        _session = None
    if not _session:
        out, err = await _run(["session", "create", "acs", "-f", "json"], timeout=30)
        _session = json.loads(out)["id"]
    return _session


def _program(req: CrawlRequest) -> str:
    # The URL goes in as a JSON string literal, never spliced into code.
    return (f"const r = await page.goto({json.dumps(req.url)}, "
            f"{{waitUntil: 'domcontentloaded', timeout: {int(req.timeout) * 1000}}});\n"
            f"await page.waitForTimeout({int(req.wait_ms or 0)});\n"
            "return {url: page.url(), status: r ? r.status() : null, html: await page.content()};")


async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    t0 = time.monotonic()

    def fail(msg, status=None):
        return CrawlResult(url=req.url, task=req.task, success=False, layer="webcmd", error=msg,
                           status_code=status, latency_ms=int((time.monotonic() - t0) * 1000))

    if not _AVAILABLE:
        return fail("webcmd not installed")
    try:
        async with _lock:
            sid = await _session_id()
            out, err = await _run(
                ["--session", sid, "browser", "run", "--stdin", "--no-snapshot-diff",
                 "--max-output", "5000000", "--timeout", str(req.timeout + 5), "-f", "json"],
                stdin=_program(req).encode(), timeout=req.timeout + 20)
        data = json.loads(out)
        if not data.get("ok"):
            e = data.get("error") or {}
            if e.get("code") in ("INVALID_SESSION_SELECTOR", "SESSION_NOT_FOUND"):
                global _session
                _session = None   # session was deleted: make a new one next time
            return fail(f"webcmd: {e.get('code')}: {e.get('message', err[:200])}")
        res = data.get("result") or {}
        html, status, final = res.get("html") or "", res.get("status"), res.get("url") or req.url
        redir = await redirect_reason(req, final)
        if redir:
            return fail(redir)
        if is_bot_challenge(html, status):
            r = fail("bot challenge", status)
            return r.model_copy(update={"html": html})
        if status and status >= 400:
            return fail(f"HTTP {status}", status)
        return CrawlResult(url=req.url, task=req.task, success=True, layer="webcmd", html=html,
                           status_code=status, latency_ms=int((time.monotonic() - t0) * 1000))
    except Exception as e:
        return fail(f"webcmd: {e}")
