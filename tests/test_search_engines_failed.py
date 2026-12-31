import asyncio

import httpx
import pytest

from acs import research
from acs.utils import searxng


def answer(monkeypatch, results):
    body = {"results": results, "unresponsive_engines": [["brave", "too many requests"], ["duckduckgo", "CAPTCHA"]]}

    async def get(self, url, **k):
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    async def nothing(*a):
        return []
    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    monkeypatch.setattr(research.official, "lookup", nothing)
    monkeypatch.setattr(research, "_duckduckgo", nothing)
    monkeypatch.setattr(research, "_bing", nothing)


def test_engines_that_failed_are_named_even_with_results(monkeypatch):
    hits = [{"url": f"https://e.example/{i}", "title": "sqlite logging", "content": ""} for i in range(5)]
    answer(monkeypatch, hits)
    got = asyncio.run(research.search("sqlite logging"))
    assert got["results"] and any("brave: too many requests; duckduckgo: CAPTCHA" in e for e in got["errors"])


def test_and_with_none(monkeypatch):
    answer(monkeypatch, [])
    info = {}
    with pytest.raises(RuntimeError, match="brave: too many requests"):
        asyncio.run(searxng.search("q", info=info))
    assert info["failed"] == ["brave: too many requests", "duckduckgo: CAPTCHA"]
