import asyncio
from types import SimpleNamespace

from acs import router
from acs.layers import curlcffi_layer as layer
from acs.models import CrawlRequest


def _run(monkeypatch, *answers):
    calls, waits = [], []

    async def get(s, req, kwargs):
        status, headers, text = answers[min(len(calls), len(answers) - 1)]
        calls.append(status)
        return SimpleNamespace(status_code=status, headers={"content-type": "text/html", **headers}, text=text,
                               content=text.encode()), None

    async def sleep(seconds):
        waits.append(seconds)

    async def no_proxy(req):
        return None

    monkeypatch.setattr(layer, "_get", get)
    monkeypatch.setattr(layer.asyncio, "sleep", sleep)
    monkeypatch.setattr(layer.egress, "for_request", no_proxy)
    result = asyncio.run(layer.fetch(CrawlRequest(url="https://shop.example/p", use_cookies=False)))
    return result, calls, waits


PAGE = "<p>" + "A product page with plenty to read. " * 20 + "</p>"


def test_a_429_is_waited_out_once(monkeypatch):
    result, calls, waits = _run(monkeypatch, (429, {"retry-after": "7"}, "Too many requests"), (200, {}, PAGE))
    assert result.success and calls == [429, 200] and waits == [7.0]


def test_a_second_429_stops_the_chain_and_says_when_to_retry(monkeypatch):
    result, calls, _ = _run(monkeypatch, (429, {}, "Too many requests"))
    assert calls == [429, 429] and not result.success and "Try again in" in result.error
    assert router._classify(result, "curl_cffi") == "fatal"       # no other method is tried


def test_a_long_wait_is_not_sat_through(monkeypatch):
    result, calls, waits = _run(monkeypatch, (429, {"retry-after": "3600"}, "slow down"))
    assert calls == [429] and waits == [] and "3600 seconds" in result.error


def test_a_browser_check_sent_as_429_still_goes_to_a_browser(monkeypatch):
    result, calls, waits = _run(monkeypatch, (429, {"x-vercel-mitigated": "challenge"}, "Vercel Security Checkpoint"))
    assert calls == [429] and waits == [] and router._classify(result, "curl_cffi") == "blocked"


def test_an_oversized_response_is_refused_with_advice(monkeypatch):
    async def get(s, req, kwargs):
        raise RuntimeError("Failed to perform, curl: (63) Exceeded the maximum allowed file size")

    async def no_proxy(req):
        return None

    monkeypatch.setattr(layer, "_get", get)
    monkeypatch.setattr(layer.egress, "for_request", no_proxy)
    result = asyncio.run(layer.fetch(CrawlRequest(url="https://shop.example/big", use_cookies=False)))
    assert "download(url)" in result.error and router._classify(result, "curl_cffi") == "fatal"
