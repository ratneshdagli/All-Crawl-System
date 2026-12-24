"""Scraped engines answer bots with unrelated pages: those must not be returned as search results."""
import asyncio

import acs  # noqa: F401
from acs import research
from acs.research import _relevant


def _hit(title, url, content=""):
    return {"title": title, "url": url, "content": content}


def test_unrelated_filler_is_dropped():
    q = "oven-sh/bun latest stable GitHub release tag publication date"
    assert not _relevant(q, _hit("Kitchen ovens", "https://www.flipkart.com/q/kitchen-oven", "latest release"))
    assert _relevant(q, _hit("Releases · oven-sh/bun", "https://github.com/oven-sh/bun/releases", "publication tag"))


def test_shared_filler_word_is_not_enough():
    q = "https://uvicorn.dev/contributing/ Contributing - Uvicorn first main heading"
    assert not _relevant(q, _hit("HTTPS", "https://en.wikipedia.org/wiki/HTTPS", "what is https"))
    assert _relevant(q, _hit("Contributing - Uvicorn", "https://uvicorn.dev/contributing/"))


def test_one_weak_answer_does_not_end_the_search(monkeypatch):
    def hit(title):
        return {"title": title, "url": f"https://x.example/{title.replace(' ', '-')}", "content": "", "engine": "e", "score": 0}

    async def searx(*a, **k):
        return [hit("unrelated bicycle bearings")]

    async def ddg(*a):
        return [hit("sqlite write ahead logging explained")]

    monkeypatch.setattr(research.searxng, "search", searx)
    monkeypatch.setattr(research, "_duckduckgo", ddg)

    async def bing(*a):
        return []

    monkeypatch.setattr(research, "_bing", bing)
    got = asyncio.run(research.search("sqlite write ahead logging", max_results=5))
    assert [h["title"] for h in got["results"]] == ["sqlite write ahead logging explained", "unrelated bicycle bearings"]
    assert got["source"] == "searxng+duckduckgo"
