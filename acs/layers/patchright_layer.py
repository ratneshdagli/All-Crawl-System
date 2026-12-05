"""Layer 2: Patchright stealth Playwright from crawl4ai venv, with human-like input."""
import sys
from typing import Optional
try:
    from patchright.async_api import async_playwright as _pw
    _AVAILABLE = True
except ImportError:
    _AVAILABLE = False
from acs.models import CrawlRequest, CrawlResult
from acs.layers._browser import browse


async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    if not _AVAILABLE:
        return None
    return await browse(_pw(), "patchright", req,
                        launch_args=["--disable-blink-features=AutomationControlled"], human=True)
