import asyncio

import pytest

from acs import router
from acs.models import CrawlRequest, CrawlResult
from acs.utils import detect

SCRIPTS = "<script src='/a.js'></script>" * 3
SHELL = f"<html><body><nav>Docs Blog Search</nav><h1>Sorting</h1>{SCRIPTS}</body></html>"
FULL = f"<html><body><h1>Sorting</h1><p>{'a row of real table content. ' * 80}</p>{SCRIPTS}</body></html>"


def layer(name, html):
    async def fetch(req):
        return CrawlResult(url=req.url, task=req.task, success=True, layer=name, status_code=200, html=html)
    return type("L", (), {"fetch": staticmethod(fetch), "_AVAILABLE": True})


def run(monkeypatch, plain, rendered):
    monkeypatch.setitem(router.LAYER_MODULES, "curl_cffi", layer("curl_cffi", plain))
    monkeypatch.setitem(router.LAYER_MODULES, "playwright", layer("playwright", rendered))
    monkeypatch.setattr(router.own_engine_layer, "_AVAILABLE", False)      # no real browser in tests
    monkeypatch.setattr(router.offload, "OFFLOADABLE", set())
    monkeypatch.setattr(router.limits, "browser_slot", lambda wait=0: router.contextlib.nullcontext())
    router._domain_memory.clear()
    return asyncio.run(router._layer_chain(CrawlRequest(url="https://thin.example/", task="text")))


def test_an_unrendered_page_is_rendered_once_and_the_richer_copy_wins(monkeypatch):
    assert run(monkeypatch, SHELL, FULL).layer == "playwright"
    assert run(monkeypatch, SHELL, SHELL).layer == "curl_cffi"
    assert run(monkeypatch, FULL, FULL).layers_tried == ["curl_cffi:ok"]


def test_a_small_static_page_is_not_rendered():
    assert not detect.looks_unrendered("<html><body><h1>Example Domain</h1></body></html>")


def test_an_anubis_check_is_a_bot_wall():
    assert detect.is_bot_challenge("<title>Making sure you're not a bot!</title><img src='/.within.website/x/cmd/anubis/static/img/pensive.webp'>", 200)


def test_main_content_false_returns_the_whole_page():
    page = CrawlResult(url="https://e.example/", task="markdown", success=True, layer="x",
                       html=f"<html><body><nav>Pricing menu</nav><article><h1>T</h1><p>{'words here now. ' * 60}</p></article>"
                            "<footer>Last modified today</footer></body></html>")
    whole = router._whole_page(page, True).html
    assert "Pricing menu" in whole and "Last modified today" in whole
    assert "Pricing menu" in router._whole_page(page, False).html
    assert router._cache_key(CrawlRequest(url="https://e.example/", main_content=False)) != \
        router._cache_key(CrawlRequest(url="https://e.example/"))


def test_an_inline_script_that_fetches_counts_as_unrendered():
    page = "<html><body><h1>Service</h1><section></section><script>fetch('/c').then(show)</script></body></html>"
    assert detect.looks_unrendered(page)
    assert not detect.looks_unrendered(page.replace("fetch('/c').then(show)", "var a = 1"))


def test_a_layer_that_declines_is_not_the_one_render(monkeypatch):
    async def declines(req):
        return None
    monkeypatch.setitem(router.LAYER_MODULES, "own_engine", type("L", (), {"fetch": staticmethod(declines), "_AVAILABLE": True}))
    monkeypatch.setitem(router.LAYER_MODULES, "curl_cffi", layer("curl_cffi", SHELL))
    monkeypatch.setitem(router.LAYER_MODULES, "playwright", layer("playwright", FULL))
    monkeypatch.setattr(router.offload, "OFFLOADABLE", set())
    monkeypatch.setattr(router.limits, "browser_slot", lambda wait=0: router.contextlib.nullcontext())
    router._domain_memory.clear()
    got = asyncio.run(router._layer_chain(CrawlRequest(url="https://thin.example/", task="text")))
    assert got.layer == "playwright" and not any(x.startswith("own_engine") for x in got.layers_tried)


def test_comments_false_leaves_reader_comments_out():
    body = "".join(f"<p>Paragraph {i} of the story, with enough words to be an article paragraph here.</p>" for i in range(12))
    page = CrawlResult(url="https://e.example/a", task="text", success=True, layer="x", html=
                       f"<html><head><meta property='og:type' content='article'><script type='application/ld+json'>{{\"@type\":\"NewsArticle\"}}</script></head><body><article><h1>Story</h1>{body}</article><div id='comments' class='comments'>"
                       "<div class='comment'><p>A reader writes that the zebra crossing was repainted yesterday.</p></div></div></body></html>")
    assert "zebra" in router._postprocess_text(page).html
    assert "zebra" not in router._postprocess_text(page, comments=False).html
    assert router._cache_key(CrawlRequest(url="https://e.example/a", comments=False)) != \
        router._cache_key(CrawlRequest(url="https://e.example/a"))


@pytest.mark.parametrize("task,extra", [("text", {}), ("markdown", {}), ("text", {"main_content": False}), ("text", {"question": "zebra story"})])
def test_comments_false_covers_every_way_to_the_text(monkeypatch, task, extra):
    body = "".join(f"<p>Paragraph {i} of the story, with enough words to be a real paragraph here.</p>" for i in range(12))
    said = "".join(f"<li class='comment'><p>Reader {i} writes about the zebra crossing again and again.</p></li>" for i in range(40))
    html = (f"<html><body><article><h1>Story</h1>{body}</article>"
            f"<div id='comments' class='comments-area'><ol class='comment-list'>{said}</ol></div></body></html>")
    monkeypatch.setitem(router.LAYER_MODULES, "httpx", layer("httpx", html))
    router._page_cache.clear(); router._raw_cache.clear()
    def got(**kw):
        req = CrawlRequest(url="https://example.com/a", task=task, force_layer="httpx", **extra, **kw)
        return asyncio.run(router.run(req)).html
    assert "zebra crossing" not in got(comments=False)
    assert "Paragraph 3 of the story" in got(comments=False) or extra.get("question")
    assert "zebra crossing" in got(comments=True) or not extra     # the default still reads the page as before


def test_comment_removal_keeps_deep_pages_and_documentation_chapters():
    box = "<div class='comments'><p>ZEBRA</p></div>"
    deep = "<html><body>" + box + "<div>" * 300 + "REAL" + "</div>" * 300 + "</body></html>"
    xml = '<?xml version="1.0" encoding="UTF-8"?><html><body>' + box + "<p>caf\u00e9</p></body></html>"
    docs = "<html><body><section id='comments'><h2>Comments</h2><p>REAL</p></section></body></html>"
    assert "REAL" in router._without_comments(deep) and "ZEBRA" not in router._without_comments(deep)
    assert "ZEBRA" not in router._without_comments(xml) and "caf" in router._without_comments(xml)
    assert "REAL" in router._without_comments(docs)
    assert "REAL" not in router._without_comments(docs.replace("id='comments'", "id='comments' class='comments-area'"))
