"""Installed Google Chrome, headless, driven over the DevTools Protocol by ACS itself (acs/own_engine). On 100
protected pages it opened 62 where the whole chain without it opened 56; 18 of them only it opened (one run)."""
import glob
import os
import re
import shutil
import tempfile
from typing import Optional

from acs.models import CrawlRequest, CrawlResult
from acs.utils import egress, session
from acs.utils.detect import is_bot_challenge
from acs.utils.netguard import private_host_reason

_DEFAULT_WAIT_MS = CrawlRequest.model_fields["wait_ms"].default

try:
    from acs.own_engine import engine
    engine.find_chrome()
    _AVAILABLE = True
except (ImportError, OSError):
    _AVAILABLE = False

_PROFILE = re.compile(r"acs_engine_(\d+)_\d+")
_swept = False


def _sweep() -> None:
    """A killed server cannot close its Chrome. Close what a dead process left, and delete its profile."""
    import psutil
    orphan = lambda text: (m := _PROFILE.search(text)) is not None and not psutil.pid_exists(int(m[1]))
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            if "chrom" in (p.info["name"] or "").lower() and orphan(" ".join(p.info["cmdline"] or [])):
                p.kill()
        except psutil.Error:
            pass
    for folder in glob.glob(os.path.join(os.environ.get("TEMP", "/tmp"), "acs_engine_*")):
        if orphan(folder):
            shutil.rmtree(folder, ignore_errors=True)


async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    global _swept
    # it only loads and reads a page: screenshots, phones, actions and waits stay with the other browser layers
    if not _AVAILABLE or req.task not in ("text", "markdown", "html", "visible_text", "links") \
            or req.mobile or req.actions or req.scroll \
            or req.wait_ms > _DEFAULT_WAIT_MS:          # asked to wait longer than usual: not this engine's knob
        return None
    # It runs only behind ACS's own proxy, which resolves and pins every connection: the in-browser guard alone does
    # not see WebSockets, shared workers or prefetches. So not with a caller's proxy, allow_private or ACS_PIN_DNS=0.
    proxy = None if req.proxy or req.allow_private else await egress.proxy_url()
    if not proxy:
        return None
    if req.use_cookies and session.load(session.domain_of(req.url))[1]:
        return None                                     # logins are saved for this site: a cookie layer's job
    if not _swept:
        _swept = True
        _sweep()
    r = await engine.fetch(req.url, proxy=proxy, timeout=req.timeout, guard=private_host_reason)
    challenge = bool(r.html) and is_bot_challenge(r.html, r.status)
    ok = r.ok and not challenge
    error = None if ok else ("bot challenge" if challenge else
                             r.error or (f"HTTP {r.status}" if r.status else "no page was loaded"))
    return CrawlResult(url=req.url, task=req.task, success=ok, layer="own_engine", html=r.html or None,
                       status_code=r.status, latency_ms=r.ms, error=error, final_url=r.final_url)
