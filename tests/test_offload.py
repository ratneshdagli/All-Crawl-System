"""Second-PC offload: what may leave this PC, when it does, and that every failure ends up running here."""
import asyncio
import time

import httpx
import pytest

from acs import offload, router
from acs.models import CrawlRequest, CrawlResult
from acs.utils import limits, session

PAGE = "<html><body>" + "real text " * 300 + "</body></html>"


def req(**kw):
    return CrawlRequest(url=kw.pop("url", "https://x.example/"), task=kw.pop("task", "html"), **kw)


@pytest.fixture
def worker_ok(monkeypatch):
    """A healthy worker that has every offloadable layer, no network."""
    monkeypatch.setattr(offload, "MODE", "auto")
    monkeypatch.setattr(offload, "_inflight", 0)
    monkeypatch.setattr(offload, "stats", offload.Counter())
    monkeypatch.setattr(limits, "pressure", lambda: None)
    monkeypatch.setattr(session, "load", lambda domain: (None, []))
    monkeypatch.setitem(offload._w, "ok", True)
    monkeypatch.setitem(offload._w, "layers", set(offload.OFFLOADABLE))
    monkeypatch.setitem(offload._w, "max", 2)
    monkeypatch.setitem(offload._w, "ttl", 10_000)
    monkeypatch.setitem(offload._w, "checked", time.monotonic())


def choose(layer, r, domain="x.example"):
    return asyncio.run(offload.choose(layer, r, domain))


def test_logged_in_chrome_and_other_owner_only_work_never_leave(worker_ok):
    for layer in ("chrome", "cdp", "curl_cffi", "firecrawl", "vision", "gemini_vision"):
        assert choose(layer, req()) == "local", layer
    assert choose("playwright", req(proxy="http://p:1")) == "local"
    assert choose("playwright", req(allow_private=True)) == "local"
    assert choose("playwright", req(actions=[{"fill": {"selector": "#q", "text": "hi"}}])) == "local"
    assert choose("playwright", req(actions=[{"click": "a"}, {"wait_for": "#x"}])) == "worker"   # reading steps are fine
    assert choose("playwright", req(task="metrics")) == "local"
    assert choose("playwright", req(task="screenshot")) == "worker"


def test_browser_layers_go_to_a_healthy_worker(worker_ok):
    for layer in sorted(offload.OFFLOADABLE):
        assert choose(layer, req()) == "worker", layer


def test_a_saved_cookie_jar_keeps_the_site_here_unless_this_pc_is_at_its_peak(worker_ok, monkeypatch):
    monkeypatch.setattr(session, "load", lambda domain: (1, [{"name": "a", "value": "b"}]))
    assert choose("playwright", req()) == "local"
    assert choose("playwright", req(use_cookies=False)) == "worker"
    monkeypatch.setattr(limits, "pressure", lambda: "RAM 93% used (peak mark 88%)")
    assert choose("playwright", req()) == "worker"          # better a clean copy than a crash here


def test_spill_mode_uses_the_worker_only_when_this_pc_is_at_its_peak(worker_ok, monkeypatch):
    monkeypatch.setattr(offload, "MODE", "spill")
    assert choose("playwright", req()) == "local"
    monkeypatch.setattr(limits, "pressure", lambda: "all 2 browser slots are in use")
    assert choose("playwright", req()) == "worker"


def test_off_mode_and_an_unfit_worker_keep_everything_here(worker_ok, monkeypatch):
    monkeypatch.setitem(offload._w, "ok", False)
    monkeypatch.setitem(offload._w, "why", "RAM 95% used")
    assert choose("playwright", req()) == "local" and offload.why() == "RAM 95% used"
    monkeypatch.setitem(offload._w, "ok", True)
    monkeypatch.setitem(offload._w, "layers", {"scrapling"})           # playwright missing on the worker
    assert choose("playwright", req()) == "local" and choose("scrapling", req()) == "worker"
    monkeypatch.setitem(offload._w, "layers", set(offload.OFFLOADABLE))
    monkeypatch.setattr(offload, "_inflight", 2)                        # as many in flight as it can run
    assert choose("playwright", req()) == "local"
    monkeypatch.setattr(offload, "_inflight", 0)
    monkeypatch.setattr(offload, "MODE", "off")
    assert choose("playwright", req()) == "local"


def test_a_dead_worker_is_probed_once_then_left_alone_for_a_while(monkeypatch):
    monkeypatch.setattr(offload, "MODE", "auto")
    monkeypatch.setattr(limits, "pressure", lambda: None)
    monkeypatch.setattr(session, "load", lambda domain: (None, []))
    monkeypatch.setitem(offload._w, "checked", 0.0)
    monkeypatch.setitem(offload._w, "ttl", 0.0)
    calls = []

    class Dead:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, **kw):
            calls.append(url)
            raise httpx.ConnectError("refused")

    monkeypatch.setattr(offload.httpx, "AsyncClient", Dead)
    assert choose("playwright", req()) == "local" and choose("playwright", req()) == "local"
    assert len(calls) == 1 and "unreachable" in offload._w["why"]       # not asked again for DOWN_TTL_S


class FakeWorker:
    """Stands in for httpx.AsyncClient talking to the worker's /crawl."""
    answer = None
    sent = []

    def __init__(self, **kw): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False

    async def post(self, url, json=None, headers=None):
        FakeWorker.sent.append((url, json, headers))
        a = FakeWorker.answer
        if isinstance(a, Exception):
            raise a
        return httpx.Response(a[0], json=a[1], request=httpx.Request("POST", url))


def ok_result(layer="playwright"):
    return CrawlResult(url="https://x.example/", task="html", success=True, layer=layer, html=PAGE, status_code=200).model_dump()


def test_what_is_sent_and_how_each_answer_is_handled(worker_ok, monkeypatch):
    monkeypatch.setattr(offload.httpx, "AsyncClient", FakeWorker)
    r = req(wait_ms=500, use_cookies=True, force_layer="chrome")
    FakeWorker.sent = []
    FakeWorker.answer = (200, ok_result())
    res = asyncio.run(offload.run_on_worker("playwright", r, 40))
    url, body, headers = FakeWorker.sent[0]
    assert url.endswith("/crawl") and headers == {"x-acs-offload": "1"}
    assert body["force_layer"] == "playwright" and body["timeout"] == 40 and body["use_cookies"] is False
    assert "proxy" not in body and "allow_private" not in body and body["wait_ms"] == 500
    assert res.success and "ran on the worker PC" in res.escalation_log and offload.stats["sent"] == 1

    FakeWorker.answer = (503, {"detail": "worker at its limit: RAM 95%"})
    assert asyncio.run(offload.run_on_worker("playwright", r, 40)) is None
    assert offload._w["ok"] is False and offload.stats["fell_back_busy"] == 1       # not asked again for a moment

    monkeypatch.setitem(offload._w, "ok", True)
    FakeWorker.answer = (200, {**ok_result(), "success": False, "html": None, "layers_tried": ["playwright:missing"]})
    assert asyncio.run(offload.run_on_worker("playwright", r, 40)) is None          # "not installed" is not about the site
    FakeWorker.answer = (200, {**ok_result(), "success": False, "html": None, "error": "403 blocked", "layers_tried": ["playwright:blocked"]})
    blocked = asyncio.run(offload.run_on_worker("playwright", r, 40))
    assert blocked is not None and not blocked.success                               # a real answer about the site stays
    FakeWorker.answer = httpx.ReadTimeout("slow")
    assert asyncio.run(offload.run_on_worker("playwright", r, 40)) is None
    assert offload._w["ok"] is False and offload.stats["fell_back_down"] == 1
    assert offload._inflight == 0


def chain(monkeypatch, local):
    monkeypatch.setitem(router.STEALTH_CHAINS, "auto", ["playwright"])
    monkeypatch.setattr(router.LAYER_MODULES["playwright"], "fetch", local)
    router._page_cache.clear()
    router._domain_memory.clear()


def test_router_takes_the_workers_page_and_never_starts_a_local_browser(worker_ok, monkeypatch):
    ran_here = []

    async def local(r):
        ran_here.append(r.url)
        return CrawlResult(url=r.url, task=r.task, success=True, layer="playwright", html=PAGE, status_code=200)

    async def worker(layer, r, timeout):
        return CrawlResult(url=r.url, task=r.task, success=True, layer=layer, html=PAGE, status_code=200,
                           escalation_log=["ran on the worker PC"])

    chain(monkeypatch, local)
    monkeypatch.setattr(offload, "run_on_worker", worker)
    out = asyncio.run(router._layer_chain(req(url="https://worker-first.example/")))
    assert out.success and ran_here == [] and out.layers_tried == ["playwright:ok"]
    assert any("ran on the worker PC" in l for l in out.escalation_log)


def test_router_runs_it_here_when_the_worker_cannot(worker_ok, monkeypatch):
    ran_here = []

    async def local(r):
        ran_here.append(r.url)
        return CrawlResult(url=r.url, task=r.task, success=True, layer="playwright", html=PAGE, status_code=200)

    async def worker(layer, r, timeout):
        return None

    chain(monkeypatch, local)
    monkeypatch.setattr(offload, "run_on_worker", worker)
    out = asyncio.run(router._layer_chain(req(url="https://worker-down.example/")))
    assert out.success and ran_here == ["https://worker-down.example/"]
    assert any("worker PC could not take it" in l for l in out.escalation_log)


def test_no_room_here_after_waiting_hands_the_job_to_the_worker(monkeypatch):
    monkeypatch.setattr(offload, "MODE", "spill")                      # nothing sent unless this PC is at its peak
    monkeypatch.setattr(limits, "pressure", lambda: None)
    monkeypatch.setattr(session, "load", lambda domain: (None, []))
    sent = []

    class Full:
        async def __aenter__(self):
            raise limits.Busy("all 2 browser slots busy")
        async def __aexit__(self, *a):
            return False

    async def worker(layer, r, timeout):
        sent.append(layer)
        return CrawlResult(url=r.url, task=r.task, success=True, layer=layer, html=PAGE, status_code=200)

    async def local(r):
        raise AssertionError("no local browser should start")

    chain(monkeypatch, local)
    monkeypatch.setattr(limits, "browser_slot", lambda wait=0: Full())
    monkeypatch.setattr(offload, "run_on_worker", worker)
    out = asyncio.run(router._layer_chain(req(url="https://rescue.example/")))
    assert out.success and sent == ["playwright"]


def test_the_chrome_layer_is_never_offered_to_the_worker(worker_ok, monkeypatch):
    asked = []

    async def worker(layer, r, timeout):
        asked.append(layer)

    async def local(r):
        return CrawlResult(url=r.url, task=r.task, success=True, layer="chrome", html=PAGE, status_code=200)

    monkeypatch.setitem(router.STEALTH_CHAINS, "auto", ["chrome"])
    monkeypatch.setattr(router.LAYER_MODULES["chrome"], "fetch", local)
    monkeypatch.setattr(limits, "light_check", lambda: None)
    monkeypatch.setattr(offload, "run_on_worker", worker)
    router._page_cache.clear()
    out = asyncio.run(router._layer_chain(req(url="https://logins.example/")))
    assert out.success and out.layer == "chrome" and asked == []


def test_worker_side_refuses_at_once_when_at_its_peak_and_reports_its_load(monkeypatch):
    from fastapi.testclient import TestClient
    from acs import server
    c = TestClient(server.app)
    load = c.get("/load").json()
    assert {"ok", "reason", "running", "max_browsers", "ram_free_mb", "layers", "role"} <= set(load)
    assert set(load["layers"]) <= offload.OFFLOADABLE and "chrome" not in load["layers"]
    monkeypatch.setattr(limits, "pressure", lambda: "RAM 95% used (peak mark 88%)")
    r = c.post("/crawl", json={"url": "https://x.example/"}, headers={"x-acs-offload": "1"})
    assert r.status_code == 503 and "RAM 95%" in r.json()["detail"]


def test_the_worker_never_offloads_to_itself(worker_ok, monkeypatch):
    monkeypatch.setenv("ACS_ROLE", "worker")
    assert choose("playwright", req()) == "local" and offload.why() == "this is the worker"


def test_the_workers_token_is_sent_and_a_rejection_keeps_work_here(worker_ok, monkeypatch):
    monkeypatch.setenv("ACS_WORKER_TOKEN", "t0ken")
    monkeypatch.setattr(offload.httpx, "AsyncClient", FakeWorker)
    FakeWorker.sent = []
    FakeWorker.answer = (200, ok_result())
    asyncio.run(offload.run_on_worker("playwright", req(), 40))
    assert FakeWorker.sent[0][2] == {"x-acs-offload": "1", "x-acs-worker-token": "t0ken"}

    class Rejects(FakeWorker):
        async def get(self, url, headers=None, **kw):
            assert headers == {"x-acs-worker-token": "t0ken"}
            return httpx.Response(401, json={"detail": "no"}, request=httpx.Request("GET", url))
    monkeypatch.setattr(offload.httpx, "AsyncClient", Rejects)
    monkeypatch.setitem(offload._w, "checked", 0.0)
    monkeypatch.setitem(offload._w, "ttl", 0.0)
    assert choose("playwright", req()) == "local" and "ACS_WORKER_TOKEN" in offload.why()


def test_worker_answers_only_callers_with_the_token(monkeypatch):
    from fastapi.testclient import TestClient
    from acs import server
    monkeypatch.setenv("ACS_ROLE", "worker")
    monkeypatch.setenv("ACS_WORKER_TOKEN", "t0ken")
    c = TestClient(server.app)
    assert c.get("/load").status_code == 401 and c.get("/load", headers={"x-acs-worker-token": "no"}).status_code == 401
    assert c.post("/crawl", json={"url": "https://x.example/"}).status_code == 401
    assert c.get("/load", headers={"x-acs-worker-token": "t0ken"}).status_code == 200
    assert c.get("/openapi.json").status_code == 200                       # PC Bridge's liveness check stays open


def test_a_camofox_service_that_is_down_is_not_offered_and_a_silent_answer_runs_here(worker_ok, monkeypatch):
    from fastapi.testclient import TestClient
    from acs import server
    from acs.layers import camoufox_layer
    monkeypatch.setattr(server, "_camofox", {"at": time.monotonic(), "up": False})
    monkeypatch.setattr(camoufox_layer, "_HAS_PKG", False)
    assert "camoufox" not in TestClient(server.app).get("/load").json()["layers"]
    monkeypatch.setattr(offload.httpx, "AsyncClient", FakeWorker)
    FakeWorker.answer = (200, {**ok_result("camoufox"), "success": False, "html": None, "status_code": None,
                               "error": "All layers exhausted (camoufox:error). Why: camoufox: failed.", "layers_tried": ["camoufox:error"]})
    assert asyncio.run(offload.run_on_worker("camoufox", req(), 40)) is None


def test_a_worker_never_uses_saved_cookie_jars(monkeypatch):
    seen = []

    async def fetch(r):
        seen.append(r.use_cookies)
        return CrawlResult(url=r.url, task=r.task, success=True, layer="playwright", html=PAGE, status_code=200)

    monkeypatch.setenv("ACS_ROLE", "worker")
    monkeypatch.setitem(router.STEALTH_CHAINS, "auto", ["playwright"])
    monkeypatch.setattr(router.LAYER_MODULES["playwright"], "fetch", fetch)
    router._page_cache.clear()
    assert asyncio.run(router.run(req(url="https://example.com/?jars=1", use_cookies=True))).success and seen == [False]


def test_tests_use_their_own_lock_folder():
    assert "acs-test-locks-" in str(limits._DIR)


def test_a_worker_service_error_runs_here_but_a_real_site_verdict_stays(worker_ok, monkeypatch):
    monkeypatch.setattr(offload.httpx, "AsyncClient", FakeWorker)
    broken = {**ok_result("camoufox"), "success": False, "html": None, "status_code": None, "layers_tried": ["camoufox:error"],
              "error": "All layers exhausted (camoufox:error). Why: camoufox: Server error '500 Internal Server Error' for url 'http://127.0.0.1:9377/tabs'"}
    FakeWorker.answer = (200, broken)
    assert asyncio.run(offload.run_on_worker("camoufox", req(), 40)) is None
    FakeWorker.answer = (200, {**broken, "status_code": 403, "error": "HTTP 403"})
    assert asyncio.run(offload.run_on_worker("camoufox", req(), 40)).status_code == 403


def test_camofox_needs_its_browser_files_not_just_a_healthy_service(tmp_path, monkeypatch):
    from acs import server
    from acs.layers import camoufox_layer

    class Healthy:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, **kw): return httpx.Response(200, json={"ok": True}, request=httpx.Request("GET", url))

    monkeypatch.setattr(server.httpx, "AsyncClient", Healthy)
    monkeypatch.setattr(camoufox_layer, "_HAS_PKG", False)
    monkeypatch.setattr(camoufox_layer, "_LOCAL", "http://127.0.0.1:9377")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(server, "_camofox", {"at": 0.0, "up": False})
    assert asyncio.run(server._camofox_up()) is False                      # service answers, browser files missing
    (tmp_path / "camoufox" / "camoufox" / "Cache").mkdir(parents=True)
    (tmp_path / "camoufox" / "camoufox" / "Cache" / "version.json").write_text("{}")
    monkeypatch.setattr(server, "_camofox", {"at": 0.0, "up": False})
    assert asyncio.run(server._camofox_up()) is True
