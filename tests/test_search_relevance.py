"""Scraped engines answer bots with unrelated pages: those must not be returned as search results."""
import acs  # noqa: F401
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
