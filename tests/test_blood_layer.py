"""The optional Blood Browser step may only shortcut a page: anything less than a clean 200 page must decline."""
import asyncio

import httpx
import pytest

from acs import router
from acs.layers import blood_layer
from acs.models import CrawlRequest

PAGE = "<html><body><article>" + "<p>A real sentence about the subject of this page.</p>" * 60 + "</article></body></html>"


def _client(body, code=200, seen=None):
    class Client:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def post(self, url, **kw):
            if seen is not None:
                seen.append(url)
            return httpx.Response(code, json=body, request=httpx.Request("POST", url))
    return Client


def run(monkeypatch, body, code=200, env=True, **req):
    seen = []
    monkeypatch.setattr(blood_layer.httpx, "AsyncClient", _client(body, code, seen))
    monkeypatch.setenv("ACS_BLOOD_URL", "http://127.0.0.1:9222")
    monkeypatch.setenv("ACS_BLOOD_TOKEN", "t" if env else "")
    async def guard(u):                                    # async, like the real one
        return "private" if "10.0.0.1" in u else None

    monkeypatch.setattr(blood_layer, "private_host_reason", guard)
    monkeypatch.setattr(blood_layer.urllib.request, "getproxies_environment", lambda: {})
    r = asyncio.run(blood_layer.fetch(CrawlRequest(url="https://example.com/a", use_cookies=False, **req)))
    return r, seen


def answer(**kw):
    return {"url": "https://example.com/a", "status": 200, "content": PAGE, **kw}


def test_clean_page_is_taken(monkeypatch):
    r, _ = run(monkeypatch, answer(url="https://example.com/b"))
    assert r.success and r.layer == "blood" and r.final_url == "https://example.com/b"


@pytest.mark.parametrize("body", [answer(status=404), answer(status=403), answer(status=None), answer(content=""),
                                  answer(content="<html><body>Loading</body></html>"),
                                  answer(url="http://10.0.0.1/"), ["not", "an", "object"]])
def test_anything_less_declines(monkeypatch, body):
    assert run(monkeypatch, body)[0] is None


def test_service_error_declines(monkeypatch):
    assert run(monkeypatch, {"error": {}}, code=403)[0] is None


@pytest.mark.parametrize("req", [{"task": "screenshot"}, {"allow_private": True}, {"proxy": "http://p:1"},
                                 {"scroll": True}, {"wait_ms": 9000}])
def test_requests_it_cannot_do_are_never_sent(monkeypatch, req):
    r, seen = run(monkeypatch, answer(), **req)
    assert r is None and not seen


def test_without_a_token_nothing_is_sent(monkeypatch):
    r, seen = run(monkeypatch, answer(), env=False)
    assert r is None and not seen


def test_stealth_step_does_not_jump_ahead_of_it():
    chain = ["curl_cffi", "blood", "own_engine", "scrapling"]
    router._scrapling_next(chain, "curl_cffi")
    assert chain == ["curl_cffi", "blood", "scrapling", "own_engine"]


def test_the_real_address_guard_lets_a_public_page_through(monkeypatch):
    """The stub above once hid a missing await that rejected every page."""
    real = blood_layer.private_host_reason
    monkeypatch.setattr(blood_layer.httpx, "AsyncClient", _client(answer(url="https://93.184.216.34/")))
    monkeypatch.setattr(blood_layer.urllib.request, "getproxies_environment", lambda: {})
    monkeypatch.setenv("ACS_BLOOD_URL", "http://127.0.0.1:9333")
    monkeypatch.setenv("ACS_BLOOD_TOKEN", "t")
    assert blood_layer.private_host_reason is real
    assert asyncio.run(blood_layer.fetch(CrawlRequest(url="https://example.com/a", use_cookies=False))).success


@pytest.mark.parametrize("on, order", [(True, ["curl_cffi", "blood", "chrome", "scrapling"]),
                                       (False, ["curl_cffi", "chrome", "scrapling"])])
def test_after_a_bot_wall_it_still_gets_its_one_try(monkeypatch, on, order):
    from acs.models import CrawlResult
    from acs.utils import netguard
    called = []

    def layer(name, **result):
        class Module:
            _AVAILABLE = True

            async def fetch(self, req):
                called.append(name)
                return CrawlResult(url=req.url, task=req.task, layer=name, **result) if result else None
        return Module()

    wall = "<html><title>Just a moment...</title><body>Checking your browser before accessing. cf-challenge</body></html>"
    for name in router.STEALTH_CHAINS["auto"]:
        monkeypatch.setitem(router.LAYER_MODULES, name, layer(name))
    monkeypatch.setitem(router.LAYER_MODULES, "curl_cffi", layer("curl_cffi", success=False, html=wall, status_code=403))
    monkeypatch.setitem(router.LAYER_MODULES, "scrapling", layer("scrapling", success=True, html=PAGE, status_code=200))
    monkeypatch.setattr(router.blood_layer, "wants", lambda req: on)
    monkeypatch.setattr(netguard, "private_host_reason", lambda u: asyncio.sleep(0))
    router._domain_memory.clear()
    asyncio.run(router._layer_chain(CrawlRequest(url=f"https://example.com/wall{int(on)}", use_cookies=False)))
    assert called[:len(order)] == order
