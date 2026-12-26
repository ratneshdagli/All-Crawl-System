"""Layer 4: Camoufox anti-detect Firefox.

A camoufox REST server on CAMOUFOX_URL (PC Bridge keeps one on 127.0.0.1:9377 with local failover);
without one, the camoufox Python package drives a local Camoufox directly (python -m acs.install fetches it).
"""
import asyncio, base64, importlib.util, os, subprocess, time
from typing import Optional
import httpx
from acs.models import CrawlRequest, CrawlResult
from acs.utils.detect import is_bot_challenge

_LOCAL = os.environ.get("CAMOUFOX_URL", "http://127.0.0.1:9377")
# Optional: open an SSH tunnel to a camoufox server on another PC. Off unless PCBRIDGE_HOST is set,
# so it never fights a local/forwarded server for the port.
_BRIDGE_HOST = os.environ.get("PCBRIDGE_HOST", "")
_BRIDGE_USER = os.environ.get("PCBRIDGE_USER", "")
_BRIDGE_KEY = os.environ.get("PCBRIDGE_KEY", os.path.expanduser("~/.ssh/id_ed25519"))
_HAS_PKG = importlib.util.find_spec("camoufox") is not None
_tunnel_proc = None


async def _ensure_alive(client: httpx.AsyncClient) -> bool:
    global _tunnel_proc
    try:
        r = await client.get(f"{_LOCAL}/health", timeout=3)
        return r.status_code == 200
    except Exception:
        pass
    if not (_BRIDGE_HOST and _BRIDGE_USER):
        return False
    if _tunnel_proc is None or _tunnel_proc.poll() is not None:
        try:
            port = _LOCAL.rsplit(":", 1)[-1].strip("/")
            _tunnel_proc = subprocess.Popen([
                "ssh", "-N", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=10",
                "-L", f"{port}:127.0.0.1:{port}", "-i", _BRIDGE_KEY, f"{_BRIDGE_USER}@{_BRIDGE_HOST}",
            ], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            await asyncio.sleep(3)
        except Exception:
            return False
    try:
        r = await client.get(f"{_LOCAL}/health", timeout=5)
        return r.status_code == 200
    except Exception:
        return False


_pkg_lock = asyncio.Lock()   # ponytail: one local Camoufox at a time (~400 MB each); a pool if throughput matters


async def _fetch_pkg(req: CrawlRequest, t0: float) -> CrawlResult:
    """No camoufox server: drive Camoufox through its Python package."""
    from camoufox.async_api import AsyncCamoufox
    from acs.layers._browser import started
    def done(**kw):
        return CrawlResult(url=req.url, task=req.task, layer="camoufox",
                           latency_ms=int((time.monotonic() - t0) * 1000), **kw)
    async with _pkg_lock:
        try:
            async with started(AsyncCamoufox(headless=True, humanize=True)) as browser:
                page = await browser.new_page()
                resp = await page.goto(req.url, wait_until="domcontentloaded", timeout=req.timeout * 1000)
                await page.wait_for_timeout(req.wait_ms)
                status = resp.status if resp else None
                html = await page.content()
                if is_bot_challenge(html, status):
                    await page.wait_for_timeout(8000)       # managed challenges often clear by themselves
                    html = await page.content()
                    if is_bot_challenge(html, status):
                        return done(success=False, html=html, status_code=status, error="bot challenge persists")
                if status and status >= 400:
                    return done(success=False, status_code=status, error=f"HTTP {status}")
                shot = None
                if req.task in ("screenshot", "mobile"):
                    shot = base64.b64encode(await page.screenshot(full_page=True)).decode()
                return done(success=True, html=html, status_code=status, screenshot_b64=shot)
        except Exception as e:
            return done(success=False, error=f"camoufox: {str(e)[:300]}")


async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=req.timeout + 15) as client:
            if not await _ensure_alive(client):
                return await _fetch_pkg(req, t0) if _HAS_PKG else None
            tab_r = await client.post(f"{_LOCAL}/tabs", json={"userId":"acs","sessionKey":"acs"})
            tab_r.raise_for_status()
            body = tab_r.json()
            tid = body.get("tabId") or body.get("id")
            try:
                await client.post(f"{_LOCAL}/tabs/{tid}/navigate",
                    json={"userId":"acs","url":req.url}, timeout=90)
                snap = (await client.get(f"{_LOCAL}/tabs/{tid}/snapshot",
                    params={"userId":"acs"})).json()
                snapshot_text = snap.get("snapshot") or snap.get("html") or ""
                if not snapshot_text or snap.get("totalChars", len(snapshot_text)) == 0:
                    return CrawlResult(url=req.url, task=req.task, success=False,
                        layer="camoufox", error="camoufox: empty snapshot (totalChars=0)",
                        status_code=200, latency_ms=int((time.monotonic()-t0)*1000))
                html = snapshot_text
                if is_bot_challenge(html):
                    # Managed challenges often auto-clear in a stealth browser — wait and retry
                    await asyncio.sleep(8)
                    snap2 = (await client.get(f"{_LOCAL}/tabs/{tid}/snapshot",
                        params={"userId":"acs"})).json()
                    html = snap2.get("snapshot") or snap2.get("html") or ""
                    if is_bot_challenge(html):
                        return CrawlResult(url=req.url, task=req.task, success=False,
                            layer="camoufox", html=html, error="bot challenge persists",
                            status_code=403, latency_ms=int((time.monotonic()-t0)*1000))
                result = CrawlResult(url=req.url, task=req.task, success=True, layer="camoufox",
                    html=html, status_code=200, latency_ms=int((time.monotonic()-t0)*1000))
                if req.task in ("screenshot", "mobile"):
                    shot = await client.get(f"{_LOCAL}/tabs/{tid}/screenshot", params={"userId":"acs"})
                    ct = shot.headers.get("content-type","")
                    result.screenshot_b64 = (base64.b64encode(shot.content).decode()
                        if "image" in ct else (shot.json().get("screenshot") or ""))
                if req.task == "endpoints":
                    ld = (await client.get(f"{_LOCAL}/tabs/{tid}/links", params={"userId":"acs"})).json()
                    ll = ld.get("links") if isinstance(ld, dict) else ld
                    result.links = [(l.get("url") or l.get("href","")) for l in (ll or [])
                                    if (l.get("url") or l.get("href","")).startswith("http")]
                return result
            finally:
                try: await client.delete(f"{_LOCAL}/tabs/{tid}", params={"userId":"acs"}, timeout=10)
                except: pass
    except Exception as e:
        return CrawlResult(url=req.url, task=req.task, success=False, layer="camoufox",
            error=str(e), latency_ms=int((time.monotonic()-t0)*1000))
