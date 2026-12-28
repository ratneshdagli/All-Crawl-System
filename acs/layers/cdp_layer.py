"""Chrome CDP layer — connects to the user's real Chrome browser via remote debugging.

This preserves ALL existing sessions (Instagram, Reddit, WhatsApp Web, IRCTC, any site
the user is already logged into). No bot detection because it IS the user's browser.

Auto-start: if Chrome isn't running with CDP, fetch() starts it automatically.
Set ACS_CDP_URL env var for a different address, ACS_CHROME_PATH for a custom binary.
"""
import importlib.util
import asyncio, base64, os, subprocess, time
from acs.models import CrawlRequest, CrawlResult
from acs.utils.limits import kill_tree

_launched = None   # the Chrome process ensure_running() started, if any
CDP_URL = os.environ.get("ACS_CDP_URL", "http://localhost:9222")
_AVAILABLE = importlib.util.find_spec("playwright") is not None

_CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expanduser(r"~\AppData\Local\Google\Chrome\Application\chrome.exe"),
    "/usr/bin/google-chrome", "/usr/bin/chromium-browser", "/usr/bin/chromium",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]
_CDP_PROFILE = os.environ.get("ACS_CDP_PROFILE",
    os.path.join(os.path.expanduser("~"), "AppData", "Local", "ChromeCDP"))


def _find_chrome() -> str:
    custom = os.environ.get("ACS_CHROME_PATH")
    if custom and os.path.exists(custom):
        return custom
    for p in _CHROME_PATHS:
        if os.path.exists(p):
            return p
    return ""


def _quiet_flags(chrome: str) -> list[str]:
    """A crawl must never put a window on the owner's screen (it took focus for the whole fetch)."""
    flags = ["--headless=new"]
    try:   # headless says "HeadlessChrome" in its user agent: present the installed version's normal one
        major = max(int(d.split(".")[0]) for d in os.listdir(os.path.dirname(chrome)) if d[:1].isdigit() and "." in d)
        flags.append("--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     f"(KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36")
    except (OSError, ValueError):
        pass
    return flags


async def ensure_running(visible: bool = True) -> bool:
    """Start Chrome with CDP if not already running. Returns True when ready.
    visible=False (crawls) starts it headless; /cdp/start keeps the window, to sign in by hand."""
    if await is_connected():
        return True
    chrome = _find_chrome()
    if not chrome:
        return False
    global _launched
    port = CDP_URL.rsplit(":", 1)[-1].split("/")[0]
    _launched = subprocess.Popen(
        [chrome, f"--remote-debugging-port={port}",
         f"--user-data-dir={_CDP_PROFILE}",
         "--no-first-run", "--no-default-browser-check",
         "--disable-background-timer-throttling", *([] if visible else _quiet_flags(chrome)), "about:blank"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(10):          # wait up to 10s
        await asyncio.sleep(1)
        if await is_connected():
            return True
    return False


async def fetch(req: CrawlRequest) -> CrawlResult:
    t0 = time.monotonic()
    started_here = not await is_connected()
    if started_here:
        await ensure_running(visible=False)
    try:
        return await _fetch(req, t0)
    finally:
        # A Chrome that ACS opened just for this crawl is closed again; one already running is left alone.
        if started_here and _launched:
            kill_tree(_launched.pid)


async def _fetch(req: CrawlRequest, t0: float) -> CrawlResult:
    try:
        from playwright.async_api import async_playwright
        from acs.layers._browser import shown_status, started, watch_statuses
        async with started(async_playwright()) as pw:
            browser = await pw.chromium.connect_over_cdp(CDP_URL, timeout=10000)
            # Use first existing context (preserves cookies/sessions) or create one
            ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
            page = await ctx.new_page()
            try:
                statuses = watch_statuses(page)
                resp = await page.goto(req.url, wait_until="domcontentloaded",
                                timeout=max(req.timeout, 30) * 1000)
                await page.wait_for_timeout(2000)
                html = await page.content()
                sc = None
                if req.task in ("screenshot", "mobile"):
                    quality = getattr(req, "screenshot_quality", 75)
                    buf = await page.screenshot(type="jpeg", quality=quality, full_page=True)
                    sc = base64.b64encode(buf).decode()
                ms = int((time.monotonic() - t0) * 1000)
                status = shown_status(resp, statuses, page.url, html) if resp else None
                ok = not status or status < 400
                return CrawlResult(url=req.url, task=req.task, success=ok, layer="cdp",
                                   html=html, screenshot_b64=sc, error=None if ok else f"HTTP {status}",
                                   status_code=status, latency_ms=ms, final_url=page.url)
            finally:
                await page.close()
    except Exception as e:
        return CrawlResult(url=req.url, task=req.task, success=False, layer="cdp",
                           error=str(e)[:200], latency_ms=int((time.monotonic() - t0) * 1000))


async def is_connected() -> bool:
    import httpx
    try:
        async with httpx.AsyncClient(timeout=2) as c:
            r = await c.get(f"{CDP_URL}/json/version")
            return r.status_code == 200
    except Exception:
        return False
