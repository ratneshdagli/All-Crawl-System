"""Layer 6: Firecrawl. Self-hosted first; the hosted API (stealth proxies) when FIRECRAWL_CLOUD_KEY is set."""
import os, time
from typing import Optional
import httpx
from acs.models import CrawlRequest, CrawlResult
from acs.utils.detect import is_bot_challenge

_CLOUD = "https://api.firecrawl.dev"

def _load_config() -> tuple[str, str]:
    url = os.environ.get("FIRECRAWL_URL", "")
    key = os.environ.get("FIRECRAWL_API_KEY", "")
    if not url:
        try:
            import yaml
            from pathlib import Path
            cfg = yaml.safe_load((Path(__file__).parent.parent.parent / "config.yaml").read_text())
            url = cfg.get("firecrawl", {}).get("url", _CLOUD)
            key = key or cfg.get("firecrawl", {}).get("api_key", "")
        except Exception:
            url = _CLOUD
    return url, key

FIRECRAWL_URL, FIRECRAWL_KEY = _load_config()
CLOUD_KEY = os.environ.get("FIRECRAWL_CLOUD_KEY", "") or (FIRECRAWL_KEY if FIRECRAWL_URL == _CLOUD else "")


def _targets() -> list[tuple[str, str, str]]:
    out = []
    if FIRECRAWL_URL != _CLOUD:
        out.append(("firecrawl", FIRECRAWL_URL, FIRECRAWL_KEY))
    if CLOUD_KEY:
        out.append(("firecrawl_cloud", _CLOUD, CLOUD_KEY))   # costs credits, so only after the free one
    return out


async def _scrape(name: str, base: str, key: str, req: CrawlRequest, t0: float) -> CrawlResult:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    payload = {"url": req.url, "formats": ["html", "markdown"], "waitFor": req.wait_ms, "mobile": req.mobile}
    if name == "firecrawl_cloud":
        payload["proxy"] = "auto"            # basic first, stealth proxy when the site blocks
    try:
        async with httpx.AsyncClient(timeout=req.timeout + 60) as client:
            r = await client.post(f"{base}/v2/scrape", headers=headers, json=payload)
            r.raise_for_status()
            data = r.json().get("data", {})
    except Exception as e:
        return CrawlResult(url=req.url, task=req.task, success=False, layer=name, error=str(e)[:300],
                           latency_ms=int((time.monotonic() - t0) * 1000))
    html = data.get("html") or data.get("content") or ""
    md = data.get("markdown") or ""
    status = (data.get("metadata") or {}).get("statusCode") or r.status_code
    ok = bool(html or md) and not is_bot_challenge(html or md, status) and status < 400
    return CrawlResult(url=req.url, task=req.task, success=ok, layer=name, html=html or md,
                       status_code=status, latency_ms=int((time.monotonic() - t0) * 1000),
                       error=None if ok else (f"HTTP {status}" if status >= 400 else "blocked or empty"))


async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    t0 = time.monotonic()
    result = None
    for name, base, key in _targets():
        result = await _scrape(name, base, key, req, t0)
        if result.success or (result.status_code or 0) in (404, 410):
            return result
    return result
