"""Gemini Flash vision layer — free via local gateway (no Anthropic key needed).
Imported by router.py as gemini_vision_layer. Same interface as vision_layer.py.
"""
import base64, html as _html, json, os, time, urllib.parse
from typing import Optional
import httpx

from acs.models import CrawlRequest, CrawlResult
from acs.layers._browser import context_opts, humanize, started
from acs.utils import egress, session

from acs.config import GEMINI_BASE, GEMINI_HEADERS
MODEL = os.environ.get("ACS_GEMINI_MODEL", "gemini-2.0-flash")

try:
    import httpx as _chk; _AVAILABLE = True
except ImportError:
    _AVAILABLE = False


def enabled() -> bool:
    return _AVAILABLE


async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    if not enabled():
        return None
    t0 = time.monotonic()
    try:
        domain = urllib.parse.urlparse(req.url).netloc
        from playwright.async_api import async_playwright     # optional dependency: the light install has no browser
        async with started(async_playwright()) as pw:
            browser = await pw.chromium.launch(
                headless=True, args=["--disable-blink-features=AutomationControlled"],
                proxy=await egress.for_browser(req))
            try:
                opts = context_opts(domain, req.mobile, browser.version)
                ctx = await browser.new_context(**opts)
                profile, cookies = session.load(domain) if req.use_cookies else (None, [])
                if cookies:
                    await ctx.add_cookies(cookies)
                page = await ctx.new_page()
                await page.goto(req.url, wait_until="networkidle", timeout=req.timeout * 1000)
                await humanize(page, opts["viewport"]["width"], opts["viewport"]["height"])
                if req.use_cookies:
                    session.save(domain, await ctx.cookies(), profile)
                shot = await page.screenshot(type="jpeg", quality=70)
                shot_b64 = base64.b64encode(shot).decode()
            finally:
                await browser.close()

        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(
                f"{GEMINI_BASE}/models/{MODEL}:generateContent", headers=GEMINI_HEADERS,
                json={"contents": [{"parts": [
                    {"inlineData": {"mimeType": "image/jpeg", "data": shot_b64}},
                    {"text": (
                        "Extract this webpage as JSON with keys: "
                        "title (string), summary (2-3 sentences), "
                        "main_text (all readable body text in reading order), "
                        "links (list of {href, text} for visible links), "
                        "blocked (true if this is a bot challenge/CAPTCHA/access-denied page, else false), "
                        "captcha_type (recaptcha/turnstile/image/hcaptcha or empty string). "
                        "Return ONLY valid JSON, no markdown."
                    )},
                ]}],
                "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}},
            )
            r.raise_for_status()
            raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            data = json.loads(raw)

        html = (f"<html><head><title>{_html.escape(data.get('title', ''))}</title></head>"
                f"<body><main>{_html.escape(data.get('main_text', ''))}</main></body></html>")
        return CrawlResult(
            url=req.url, task=req.task, success=not data.get("blocked", False),
            layer="gemini_vision", html=html, status_code=200,
            extracted=data, screenshot_b64=shot_b64,
            captcha=data.get("captcha_type") or None,
            latency_ms=int((time.monotonic() - t0) * 1000),
        )
    except Exception as e:
        return CrawlResult(url=req.url, task=req.task, success=False, layer="gemini_vision",
                           error=str(e), latency_ms=int((time.monotonic() - t0) * 1000))
