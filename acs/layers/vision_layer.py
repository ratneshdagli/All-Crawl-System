"""Last-resort layer: screenshot with patchright, have Claude read the page visually.

For SPAs/canvas pages whose HTML is useless, or pages every other layer failed on.
Gated (it costs money): needs the `anthropic` package AND ANTHROPIC_API_KEY or ACS_VISION=1.
Model: ACS_VISION_MODEL (default claude-sonnet-5-5).
"""
import base64
import html as _html
import json
import os
import sys
import time
from typing import Optional

import importlib.util

try:
    from patchright.async_api import async_playwright as _pw
    # anthropic is imported only when used: importing it costs ~8 s and ~40 MB in every ACS process.
    _AVAILABLE = importlib.util.find_spec("anthropic") is not None
except ImportError:
    _AVAILABLE = False

from acs.models import CrawlRequest, CrawlResult
from acs.layers._browser import context_opts, humanize, started
from acs.utils import egress, proxy, session

MODEL = os.environ.get("ACS_VISION_MODEL", "claude-sonnet-5-5")
_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "main_text": {"type": "string"},
        "links": {"type": "array", "items": {"type": "object", "properties": {
            "text": {"type": "string"}, "href": {"type": "string"}},
            "required": ["text", "href"], "additionalProperties": False}},
        "blocked": {"type": "boolean"},
        "captcha_type": {"type": "string"},
    },
    "required": ["title", "summary", "main_text", "links", "blocked", "captcha_type"],
    "additionalProperties": False,
}
_PROMPT = ("This is a screenshot of {url}. Extract the page as JSON: title, a 2-3 sentence summary, "
           "main_text (all readable body text, in reading order), visible links (href may be empty "
           "if not visible), blocked=true if the page is a bot check / access-denied / CAPTCHA "
           "rather than real content, and captcha_type (e.g. 'image', 'recaptcha', 'turnstile') or ''.")


def enabled() -> bool:
    return _AVAILABLE and bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ACS_VISION") == "1")


async def _shoot(req: CrawlRequest) -> str:
    domain = session.domain_of(req.url)
    async with started(_pw()) as pw:
        launch = {"headless": True, "args": ["--disable-blink-features=AutomationControlled"]}
        via = await egress.for_browser(req)
        if via:
            launch["proxy"] = via
        browser = await pw.chromium.launch(**launch)
        try:
            opts = context_opts(domain, req.mobile, browser.version)
            page = await (await browser.new_context(**opts)).new_page()
            await page.goto(req.url, wait_until="networkidle", timeout=req.timeout * 1000)
            await humanize(page, opts["viewport"]["width"], opts["viewport"]["height"])
            height = min(await page.evaluate("document.documentElement.scrollHeight"), 6000)
            shot = await page.screenshot(type="jpeg", quality=70, full_page=True,
                                         clip={"x": 0, "y": 0, "width": opts["viewport"]["width"],
                                               "height": max(height, 300)})
            return base64.b64encode(shot).decode()
        finally:
            await browser.close()


async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    if not enabled():
        return None
    t0 = time.monotonic()
    try:
        shot = await _shoot(req)
        import anthropic
        client = anthropic.AsyncAnthropic()
        msg = await client.beta.messages.create(
            model=MODEL, max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"format": {"type": "json_schema", "schema": _SCHEMA}},
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": shot}},
                {"type": "text", "text": _PROMPT.format(url=req.url)},
            ]}],
        )
        if msg.stop_reason == "refusal":
            raise RuntimeError("Claude declined to read this page")
        data = json.loads(next(b.text for b in msg.content if b.type == "text"))
        # Synthesised HTML so the router's classifier and metrics have something real to read.
        html = (f"<html><head><title>{_html.escape(data['title'])}</title></head><body>"
                f"<main>{_html.escape(data['main_text'])}</main></body></html>")
        return CrawlResult(url=req.url, task=req.task, success=not data["blocked"], layer="vision",
                           html=html, status_code=200, extracted=data, screenshot_b64=shot,
                           captcha=data["captcha_type"] or None,
                           error="page is a bot check" if data["blocked"] else None,
                           latency_ms=int((time.monotonic() - t0) * 1000))
    except Exception as e:
        return CrawlResult(url=req.url, task=req.task, success=False, layer="vision",
                           error=str(e), latency_ms=int((time.monotonic() - t0) * 1000))
