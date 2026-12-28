import asyncio
import time

import httpx
import pytest
import uvicorn

from acs import jobs, mcp_server
from acs import server as app_server
from acs.layers import chrome_layer
from acs.models import BatchRequest, CrawlResult


@pytest.mark.asyncio
async def test_batch_deadline_returns_finished_pages(monkeypatch):
    async def fake_run(req):
        if "slow" in req.url:
            await asyncio.sleep(30)
        return CrawlResult(url=req.url, task=req.task, success=True, layer="fake")
    monkeypatch.setattr(jobs.router, "run", fake_run)
    batch = BatchRequest(urls=["https://fast.example", "https://slow.example"], concurrency=1)
    fast, slow = await jobs.run_batch(batch, deadline=0.2)
    assert fast.success and not slow.success and "batch limit" in slow.error


@pytest.mark.asyncio
async def test_batch_deadline_does_not_wait_for_slow_cleanup(monkeypatch):
    async def fake_run(req):
        try:
            await asyncio.sleep(30)
        finally:
            await asyncio.sleep(1)
    monkeypatch.setattr(jobs.router, "run", fake_run)
    started = time.monotonic()
    [r] = await jobs.run_batch(BatchRequest(urls=["https://slow.example"]), deadline=0.1)
    assert not r.success and time.monotonic() - started < 0.8
    await asyncio.gather(*jobs._leftover, return_exceptions=True)


@pytest.mark.asyncio
async def test_mcp_crawl_batch_sets_a_deadline(monkeypatch):
    seen = {}

    async def fake_batch(batch, on_result=None, deadline=None):
        seen["deadline"] = deadline
        return [CrawlResult(url=batch.urls[0], task=batch.task, success=True, layer="fake")]
    monkeypatch.setattr(mcp_server.jobs, "run_batch", fake_batch)
    await mcp_server.crawl_batch(["https://a.example"])
    assert seen["deadline"] and seen["deadline"] < 300


class WS:
    def __init__(self, bridge, answer=True):
        self.bridge, self.answer, self.sent = bridge, answer, []

    async def send_json(self, msg):
        self.sent.append(msg["op"])
        if self.answer:
            self.bridge.pending[msg["id"]].set_result({"ok": True})


async def reconnect(bridge, ws, after):
    await asyncio.sleep(after)
    bridge.ws = ws


@pytest.mark.asyncio
async def test_bridge_waits_for_a_just_dropped_extension():
    bridge = chrome_layer.Bridge()
    bridge.lost = time.monotonic()
    task = asyncio.create_task(reconnect(bridge, WS(bridge), 0.6))
    assert await bridge.call("fetch", 5) == {"ok": True}
    await task


@pytest.mark.asyncio
async def test_bridge_fails_at_once_without_an_extension():
    started = time.monotonic()
    with pytest.raises(ConnectionError):
        await chrome_layer.Bridge().call("fetch", 30)
    assert time.monotonic() - started < 0.2


@pytest.mark.asyncio
async def test_reconnect_wait_comes_out_of_the_callers_time():
    bridge = chrome_layer.Bridge()
    bridge.lost = time.monotonic()
    silent = WS(bridge, answer=False)
    task = asyncio.create_task(reconnect(bridge, silent, 0.5))
    started = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        await bridge.call("fetch", 2)
    assert time.monotonic() - started < 2.4 and silent.sent == ["fetch"]
    await task


@pytest.mark.asyncio
async def test_nothing_is_sent_after_the_http_caller_hangs_up(monkeypatch):
    """A real server and a real dropped connection, through every middleware."""
    bridge = chrome_layer.Bridge()
    bridge.lost = time.monotonic()
    monkeypatch.setattr(chrome_layer, "bridge", bridge)
    ws = WS(bridge)
    server = uvicorn.Server(uvicorn.Config(app_server.app, port=0, lifespan="off", log_level="error"))
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    url = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    head = {"x-acs-token": chrome_layer.token()}
    try:
        async with httpx.AsyncClient(base_url=url, headers=head) as client:
            for path in ("/ext/fetch", "/ext/browser", "/ext/ask_google"):
                bridge.ws = None
                back = asyncio.create_task(reconnect(bridge, ws, 1.0))
                with pytest.raises(httpx.TimeoutException):
                    await client.post(path, json={"url": "https://a.example", "cmd": "act"}, timeout=0.3)
                await back
                await asyncio.sleep(0.6)
                assert ws.sent == [], path
            r = await client.post("/ext/browser", json={"cmd": "tabs"}, timeout=10)
            assert r.json() == {"ok": True} and ws.sent == ["browser"]   # a caller who stays is served
    finally:
        server.should_exit = True
        await serving
