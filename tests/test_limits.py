"""The 28 Nov crash: memory ran out. ACS must cap browsers machine-wide, refuse them when memory is low,
and never leave a timed-out process tree behind."""
import asyncio
import sys

import psutil
import pytest

from acs import router
from acs.models import CrawlRequest, CrawlResult
from acs.utils import limits


@pytest.fixture(autouse=True)
def _tmp_locks(tmp_path, monkeypatch):
    monkeypatch.setattr(limits, "_DIR", tmp_path)
    monkeypatch.setattr(limits, "MAX_BROWSERS", 2)
    monkeypatch.setattr(limits, "free_mb", lambda: (8000, 8000))


def test_third_browser_waits_then_busy():
    async def main():
        held = asyncio.Event()
        release = asyncio.Event()

        async def hold():
            async with limits.browser_slot(wait=1):
                held.set()
                await release.wait()
        t1, t2 = asyncio.create_task(hold()), asyncio.create_task(hold())
        await asyncio.sleep(0.3)
        with pytest.raises(limits.Busy, match="slots busy"):
            async with limits.browser_slot(wait=0.6):
                pass
        release.set()
        await asyncio.gather(t1, t2)
        async with limits.browser_slot(wait=1):      # freed again
            async with limits.browser_slot(wait=0):  # nested in the same task: no second slot
                pass
    asyncio.run(main())


def test_low_memory_refuses(monkeypatch):
    monkeypatch.setattr(limits, "free_mb", lambda: (100, 50000))
    monkeypatch.setattr(limits, "LOW_MEM_WAIT_S", 0)

    async def main():
        async with limits.browser_slot(wait=5):
            pass
    with pytest.raises(limits.Busy, match="low memory"):
        asyncio.run(main())


def test_timeout_kills_grandchild():
    # child starts a grandchild (like a driver starting Chromium), both sleep; timeout must kill both
    code = ("import subprocess,sys,time; p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']);"
            "print(p.pid, flush=True); time.sleep(60)")
    pids = []

    async def main():
        proc = await asyncio.create_subprocess_exec(sys.executable, "-c", code, stdout=asyncio.subprocess.PIPE)
        pids.append(proc.pid)
        pids.append(int((await proc.stdout.readline()).decode()))
        limits.kill_tree(proc.pid)
        await proc.wait()
    asyncio.run(main())

    async def via_run_proc():
        await limits.run_proc(sys.executable, "-c", code, timeout=1.5)
    before = {p.pid for p in psutil.process_iter()}
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(via_run_proc())
    asyncio.run(asyncio.sleep(0.5))
    leftover = [p for p in psutil.process_iter(["cmdline"]) if p.pid not in before
                and "time.sleep(60)" in " ".join(p.info["cmdline"] or [])]
    assert not leftover and not any(psutil.pid_exists(p) and psutil.Process(p).status() != "zombie" for p in pids)


def test_busy_browser_layer_is_skipped(monkeypatch):
    monkeypatch.setattr(limits, "browser_slot", lambda wait=0: _Raiser())

    async def ok(req):
        return CrawlResult(url=req.url, task=req.task, success=True, layer="firecrawl",
                           html="<html><body>" + "real text " * 300 + "</body></html>", status_code=200)
    monkeypatch.setitem(router.STEALTH_CHAINS, "auto", ["playwright", "firecrawl"])
    monkeypatch.setattr(router.LAYER_MODULES["firecrawl"], "fetch", ok)
    r = asyncio.run(router._layer_chain(CrawlRequest(url="https://x.example/", task="html")))
    assert r.success and r.layers_tried == ["playwright:busy", "firecrawl:ok"]


class _Raiser:
    async def __aenter__(self):
        raise limits.Busy("all 2 browser slots busy")

    async def __aexit__(self, *a):
        return False
