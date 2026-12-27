"""Layer 3: Crawl4AI — runs in its own venv subprocess so patchright browser binary resolves."""
import asyncio, json, sys, time
from typing import Optional
from acs.utils.limits import run_proc
from acs.models import CrawlRequest, CrawlResult
from acs.utils.detect import is_bot_challenge
from acs.utils.netguard import redirect_reason
from acs.utils import egress

# crawl4ai runs in a subprocess: its own venv when one exists (older installs), else this Python.
import importlib.util, os
from pathlib import Path
_OLD_VENV = Path.home() / ".tools" / "crawl4ai" / "Scripts" / "python.exe"
_VENV_PYTHON = os.environ.get("ACS_CRAWL4AI_PYTHON") or (str(_OLD_VENV) if _OLD_VENV.exists() else sys.executable)
_AVAILABLE = _VENV_PYTHON != sys.executable or importlib.util.find_spec("crawl4ai") is not None

_WORKER = r"""
import sys, json, asyncio, logging, os

# Silence crawl4ai's own logging and stdout noise before importing it
logging.disable(logging.CRITICAL)
_real_stdout = sys.stdout
sys.stdout = open(os.devnull, "w")

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

async def main():
    from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig
    args = json.loads(sys.argv[1])
    guard = {"proxy_config": {"server": args["proxy"]}, "extra_args": ["--proxy-bypass-list=<-loopback>"]} if args["proxy"] else {}
    browser_cfg = BrowserConfig(headless=True, browser_type="chromium", **guard)
    run_cfg = CrawlerRunConfig(wait_until="domcontentloaded",
        delay_before_return_html=args["wait_ms"]/1000,
        page_timeout=args["timeout"]*1000)
    async with AsyncWebCrawler(config=browser_cfg) as crawler:
        r = await crawler.arun(url=args["url"], config=run_cfg)
    result = {"html": r.html or "", "status_code": r.status_code, "final_url": r.redirected_url or ""}
    sys.stdout.close()
    sys.stdout = _real_stdout
    print(json.dumps(result), flush=True)

asyncio.run(main())
"""


async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    t0 = time.monotonic()
    args = json.dumps({"url": req.url, "wait_ms": req.wait_ms, "timeout": req.timeout,
                       "proxy": await egress.for_request(req)})
    try:
        try:
            rc, stdout, stderr = await run_proc(_VENV_PYTHON, "-c", _WORKER, args,
                                                timeout=min(req.timeout + 10, 25))
        except asyncio.TimeoutError:
            return CrawlResult(url=req.url, task=req.task, success=False, layer="crawl4ai",
                error="timeout", latency_ms=int((time.monotonic()-t0)*1000))
        if rc != 0:
            err = stderr.decode(errors="replace")[:200]
            return CrawlResult(url=req.url, task=req.task, success=False, layer="crawl4ai",
                error=err, latency_ms=int((time.monotonic()-t0)*1000))
        data = json.loads(stdout.decode())
        redir = await redirect_reason(req, data.get("final_url", ""))
        if redir:
            return CrawlResult(url=req.url, task=req.task, success=False, layer="crawl4ai",
                error=redir, latency_ms=int((time.monotonic()-t0)*1000))
        html = data.get("html", "")
        status = data.get("status_code")
        if not html:
            return CrawlResult(url=req.url, task=req.task, success=False, layer="crawl4ai",
                error="empty html response", status_code=status,
                latency_ms=int((time.monotonic()-t0)*1000))
        if is_bot_challenge(html, status):
            return CrawlResult(url=req.url, task=req.task, success=False, layer="crawl4ai",
                error="bot challenge", status_code=status, html=html,
                latency_ms=int((time.monotonic()-t0)*1000))
        return CrawlResult(url=req.url, task=req.task, success=True, layer="crawl4ai",
            html=html, status_code=status, latency_ms=int((time.monotonic()-t0)*1000),
            final_url=data.get("final_url") or None)
    except Exception as e:
        return CrawlResult(url=req.url, task=req.task, success=False, layer="crawl4ai",
            error=str(e)[:200], latency_ms=int((time.monotonic()-t0)*1000))
