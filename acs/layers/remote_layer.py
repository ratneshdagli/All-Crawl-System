"""Layer: the ACS worker on the second PC (PC Bridge forwards it to 127.0.0.1:8902).

Used with force_layer="remote" to move browser work off this PC. If the worker is off or
fails, the router carries on with the normal local chain, so nothing depends on that PC.
"""
import os
import time
from typing import Optional

import httpx

from acs.models import CrawlRequest, CrawlResult

WORKER = os.environ.get("ACS_WORKER_URL", "http://127.0.0.1:8902")


async def fetch(req: CrawlRequest) -> Optional[CrawlResult]:
    t0 = time.monotonic()
    body = req.model_dump(exclude={"force_layer", "allow_private", "proxy"}, exclude_none=True)
    body["task"] = "html"        # local router does text/markdown post-processing as usual
    try:
        async with httpx.AsyncClient(timeout=req.timeout + 120) as c:
            r = await c.post(f"{WORKER}/crawl", json=body, headers=({"x-acs-worker-token": os.environ["ACS_WORKER_TOKEN"]} if os.environ.get("ACS_WORKER_TOKEN") else {}))
            r.raise_for_status()
            d = r.json()
    except Exception as e:
        return CrawlResult(url=req.url, task=req.task, success=False, layer="remote",
                           error=f"worker: {str(e)[:200] or type(e).__name__}",
                           latency_ms=int((time.monotonic() - t0) * 1000))
    return CrawlResult(url=req.url, task=req.task, success=bool(d.get("success")),
                       layer=f"remote:{d.get('layer')}", html=d.get("html"), error=d.get("error"),
                       status_code=d.get("status_code"), latency_ms=int((time.monotonic() - t0) * 1000))
