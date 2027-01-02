"""Page text is made in a helper process, so a page built to stall a parser cannot freeze the server."""
import asyncio
import math
import os
import time

import pytest

from acs import router
from acs.models import CrawlRequest, CrawlResult
from acs.utils import detect, pageworker


def test_helper_returns_the_answer_and_the_error():
    assert pageworker.run(math.factorial, 5) == 120
    with pytest.raises(RuntimeError, match="ValueError"):
        pageworker.run(math.factorial, -1)


def test_helper_is_killed_at_the_limit_and_the_next_page_still_works(monkeypatch):
    pageworker.run(math.factorial, 1)                       # started already: only the work is timed
    monkeypatch.setattr(pageworker, "LIMIT", 1.0)
    start = time.perf_counter()
    with pytest.raises(pageworker.TooSlow):
        pageworker.run(time.sleep, 60)
    assert time.perf_counter() - start < 10
    monkeypatch.setattr(pageworker, "LIMIT", 20.0)
    assert pageworker.run(math.factorial, 3) == 6


def test_page_work_crosses_the_process_and_a_slow_page_gives_plain_text():
    req = CrawlRequest(url="https://example.com/", task="visible_text")
    got = CrawlResult(url=req.url, task=req.task, success=True, layer="curl_cffi", html="<p>one</p><script>x()</script><p>two</p>")
    assert pageworker.run(router._finish, got, req).html == "one\ntwo"
    plain = router._gave_up(got, req, "it took over 20 s to read")
    assert plain.html == "one two" and plain.layer == "curl_cffi+plain_text" and plain.content_confidence == "low"
    assert "not trimmed" in plain.agent_warning.lower()


def test_helper_ignores_the_folder_acs_was_started_in(tmp_path, monkeypatch):
    (tmp_path / "acs").mkdir()
    (tmp_path / "acs" / "__init__.py").write_text("raise SystemExit('planted')")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pageworker, "_idle", [])
    assert pageworker.run(math.factorial, 4) == 24


def test_a_helper_that_dies_is_a_page_that_could_not_be_read():
    with pytest.raises(pageworker.TooSlow, match="crashed"):
        pageworker.run(os._exit, 3)
    assert pageworker.run(math.factorial, 4) == 24


def test_a_page_that_could_not_be_read_is_not_cached(monkeypatch):
    async def slow(*_):
        raise pageworker.TooSlow("it took over 20 s to read")

    async def chain(req):
        return CrawlResult(url=req.url, task=req.task, success=True, layer="curl_cffi", html="<p>words</p>")

    async def public(*_):
        return None

    monkeypatch.setattr(pageworker, "arun", slow)
    monkeypatch.setattr(router, "_layer_chain", chain)
    monkeypatch.setattr("acs.utils.netguard.private_host_reason", public)
    monkeypatch.setattr(router.proxy, "POOL", ["x"])   # no DNS lookup
    req = CrawlRequest(url="https://slow.example/", task="visible_text")
    got = asyncio.run(router._route(req))
    assert got.layer == "curl_cffi+plain_text" and got.html == "words" and router._cache_key(req) not in router._page_cache


def test_attributes_are_cut_without_rescanning():
    assert detect.bare_tags("""<a x="<b>" y='>'>t</a> <p data-a = "1">q</p> <div broken""") == "<a>t</a> <p>q</p> <div broken"
    start = time.perf_counter()
    for unit in ('<a b="" c="', '<meta property="og:title" content="', "<a x='", "<a "):
        detect.visible_text(unit * 20_000 + ">")
    assert time.perf_counter() - start < 3
