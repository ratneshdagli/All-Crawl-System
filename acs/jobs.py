"""Batch crawling + in-process async job queue with live subscribers (WebSocket)."""
import asyncio
import time
import uuid
from typing import Callable, List, Optional

from cachetools import TTLCache

from acs import router
from acs.models import BatchRequest, CrawlRequest, CrawlResult

# ponytail: in-memory, single process, lost on restart. Swap for Redis if you run several workers.
_jobs: TTLCache = TTLCache(maxsize=500, ttl=86400)
_leftover: set = set()   # cancelled fetches still cleaning up; held so they are not garbage collected


async def run_batch(batch: BatchRequest,
                    on_result: Optional[Callable[[CrawlResult], None]] = None,
                    deadline: Optional[float] = None) -> List[CrawlResult]:
    """Crawl all URLs with bounded concurrency; results in input order.
    deadline (seconds) returns what finished and marks the rest failed, so a waiting client gets an answer."""
    sem = asyncio.Semaphore(batch.concurrency)
    opts = batch.model_dump(exclude={"urls", "concurrency"}, exclude_unset=True)

    async def fetch(url: str) -> CrawlResult:
        async with sem:
            try:
                return await router.run(CrawlRequest(url=url, **opts))
            except Exception as e:  # one bad URL must not sink the batch
                return CrawlResult(url=url, task=batch.task, success=False, layer="none", error=str(e))

    async def one(url: str) -> CrawlResult:
        r = await fetch(url)
        if on_result:
            on_result(r)
        return r

    # asyncio.wait, not wait_for: a cancelled fetch may take long to clean up, and the answer must not wait for it
    tasks = [asyncio.create_task(one(u)) for u in batch.urls]
    try:
        done = (await asyncio.wait(tasks, timeout=deadline))[0] if tasks else set()
    finally:   # late ones, or all of them when the batch itself is cancelled
        for task in tasks:
            if not task.done():
                task.cancel()
                _leftover.add(task)
                task.add_done_callback(_leftover.discard)
    results = []
    for url, task in zip(batch.urls, tasks):
        if task in done:
            results.append(task.result())
            continue
        results.append(CrawlResult(url=url, task=batch.task, success=False, layer="none",
                                   error=f"not finished within the {deadline:g}s batch limit; "
                                         "crawl this URL on its own or send fewer URLs"))
        if on_result:
            on_result(results[-1])
    if getattr(batch, "webhook_url", None):
        try:
            import httpx
            async with httpx.AsyncClient(timeout=10) as c:
                await c.post(batch.webhook_url, json={"results": [r.model_dump() for r in results]})
        except Exception:
            pass
    return results


def summarize(results: List[CrawlResult]) -> dict:
    ok = sum(r.success for r in results)
    return {"total": len(results), "ok": ok, "failed": len(results) - ok,
            "per_url": {r.url: {"success": r.success, "layer": r.layer, "error": r.error}
                        for r in results}}


class Job:
    def __init__(self, batch: BatchRequest):
        self.id = uuid.uuid4().hex[:12]
        self.status = "queued"
        self.total = len(batch.urls)
        self.urls_sample: List[str] = batch.urls[:5]
        self.results: List[dict] = []
        self.created = time.time()
        self.finished: Optional[float] = None
        self._listeners: List[asyncio.Queue] = []
        self._task = asyncio.create_task(self._drive(batch))

    def _publish(self, event: dict) -> None:
        for q in self._listeners:
            q.put_nowait(event)

    def _on_result(self, r: CrawlResult) -> None:
        d = r.model_dump()
        self.results.append(d)
        self._publish({"type": "result", "done": len(self.results), "total": self.total, "result": d})

    async def _drive(self, batch: BatchRequest) -> None:
        self.status = "running"
        try:
            await run_batch(batch, self._on_result)
            self.status = "done"
        except Exception as e:
            self.status = f"error: {e}"
        self.finished = time.time()
        self._publish({"type": "end", "status": self.status})
        # Fire webhook if configured
        if getattr(batch, "webhook_url", None):
            asyncio.create_task(self._fire_webhook(batch.webhook_url))

    async def _fire_webhook(self, url: str) -> None:
        try:
            import httpx
            payload = {"job_id": self.id, "status": self.status,
                       "total": self.total, "results": self.results}
            async with httpx.AsyncClient(timeout=10) as c:
                await c.post(url, json=payload)
        except Exception:
            pass

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._listeners.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._listeners:
            self._listeners.remove(q)

    def snapshot(self, include_results: bool = True) -> dict:
        # Derive summary fields from completed results
        layers = [r.get("layer") for r in self.results if r.get("layer")]
        last_layer = layers[-1] if layers else None
        chars = sum(len(r.get("html") or "") for r in self.results)
        errors = [r.get("error") for r in self.results if r.get("error")]
        last_error = errors[-1] if errors else None
        out = {
            "job_id": self.id, "status": self.status,
            "done": len(self.results), "total": self.total,
            "created": self.created, "finished": self.finished,
            "urls_sample": self.urls_sample, "layer": last_layer,
            "chars": chars or None, "error": last_error,
        }
        if include_results:
            out["results"] = self.results
        return out


def submit(batch: BatchRequest) -> Job:
    job = Job(batch)
    _jobs[job.id] = job
    return job


def get(job_id: str) -> Optional[Job]:
    return _jobs.get(job_id)


def list_all() -> list:
    return [j.snapshot(include_results=False) for j in _jobs.values()]
