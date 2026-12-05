"""APScheduler-based recurring crawl scheduler. Schedules stored in data/schedules.json."""
import asyncio, json, time, uuid
from pathlib import Path
from typing import Optional

try:
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from apscheduler.triggers.cron import CronTrigger
    _AVAILABLE = True
except ImportError:
    _AVAILABLE = False

_STORE = Path(__file__).parent.parent / "data" / "schedules.json"
scheduler: Optional[object] = None


def _load() -> dict:
    if _STORE.exists():
        try:
            return json.loads(_STORE.read_text())
        except Exception:
            return {}
    return {}


def _save(data: dict) -> None:
    _STORE.parent.mkdir(exist_ok=True)
    _STORE.write_text(json.dumps(data, indent=2))


async def _run_job(job_id: str) -> None:
    jobs = _load()
    job = jobs.get(job_id)
    if not job:
        return
    from acs import router
    from acs.models import CrawlRequest
    try:
        result = await router.run(CrawlRequest(**job["crawl"]))
        if job.get("webhook_url"):
            import httpx
            async with httpx.AsyncClient(timeout=10) as c:
                await c.post(job["webhook_url"], json=result.model_dump(), timeout=10)
        jobs[job_id]["last_run"] = time.time()
        jobs[job_id]["last_success"] = result.success
        _save(jobs)
    except Exception as e:
        jobs[job_id]["last_run"] = time.time()
        jobs[job_id]["last_error"] = str(e)[:120]
        _save(jobs)


def add_schedule(crawl_config: dict, cron_expr: str, webhook_url: str = None) -> str:
    if not _AVAILABLE:
        raise RuntimeError("apscheduler not installed")
    job_id = uuid.uuid4().hex[:8]
    jobs = _load()
    jobs[job_id] = {
        "id": job_id, "crawl": crawl_config, "cron": cron_expr,
        "webhook_url": webhook_url, "created": time.time(),
    }
    _save(jobs)
    if scheduler and scheduler.running:
        scheduler.add_job(_run_job, CronTrigger.from_crontab(cron_expr),
                         args=[job_id], id=job_id)
    return job_id


def remove_schedule(job_id: str) -> bool:
    jobs = _load()
    if job_id not in jobs:
        return False
    del jobs[job_id]
    _save(jobs)
    if scheduler:
        try:
            scheduler.remove_job(job_id)
        except Exception:
            pass
    return True


def list_schedules() -> list:
    return list(_load().values())


def startup() -> None:
    global scheduler
    if not _AVAILABLE:
        return
    scheduler = AsyncIOScheduler()
    for job in list_schedules():
        try:
            scheduler.add_job(_run_job, CronTrigger.from_crontab(job["cron"]),
                             args=[job["id"]], id=job["id"])
        except Exception:
            pass
    scheduler.start()


def shutdown() -> None:
    if scheduler and _AVAILABLE:
        try:
            scheduler.shutdown(wait=False)
        except Exception:
            pass
