"""Layer 1: Standard Playwright Chromium (shared flow in _browser.py)."""
from typing import Optional
from acs.models import CrawlRequest, CrawlResult
from acs.layers._browser import browse
try:
    from playwright.async_api import async_playwright
    _AVAILABLE = True
except ImportError:
    _AVAILABLE = False


async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    if not _AVAILABLE:
        return None
    return await browse(async_playwright(), "playwright", req)
