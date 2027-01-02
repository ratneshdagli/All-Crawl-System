"""Page text is made in a helper process, so a page built to stall a parser cannot freeze the server."""
import asyncio
import math
import os
import threading
import time

import pytest

from acs import router, structured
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


def test_slow_pages_do_not_hold_up_a_normal_one():
    def several(seconds):       # four at once, so that four helpers exist before anything is timed
        threads = [threading.Thread(target=pageworker.run, args=(time.sleep, seconds)) for _ in range(3)]
        for t in threads:
            t.start()
        return threads

    for t in several(1):
        t.join()
    slow = several(18)
    try:
        time.sleep(0.5)
        start = time.perf_counter()
        assert pageworker.run(math.factorial, 4) == 24
        assert time.perf_counter() - start < 15        # far under the 20 s the others take
    finally:
        for t in slow:
            t.join()
    assert len(pageworker._idle) <= 2


def test_a_cancelled_page_is_not_read(monkeypatch, tmp_path):
    monkeypatch.setattr(pageworker, "_slots", threading.BoundedSemaphore(1))

    async def go():
        pageworker._slots.acquire()                     # every helper busy
        waiting = asyncio.create_task(pageworker.arun(os.mkdir, str(tmp_path / "ran")))
        await asyncio.sleep(0.5)
        waiting.cancel()
        await asyncio.sleep(0.5)
        pageworker._slots.release()
        await asyncio.sleep(1.5)

    asyncio.run(go())
    assert not (tmp_path / "ran").exists()


def test_no_page_waits_longer_than_the_limit_for_a_helper(monkeypatch):
    monkeypatch.setattr(pageworker, "_slots", threading.BoundedSemaphore(1))
    pageworker._slots.acquire()
    monkeypatch.setattr(pageworker, "LIMIT", 0.5)
    with pytest.raises(pageworker.TooSlow, match="at once"):
        asyncio.run(pageworker.arun(math.factorial, 4))


def test_a_huge_character_number_does_not_crash_the_reader():
    assert detect.visible_text("<p>a&#" + "1" * 5000 + ";b &#65;</p>") == "a\ufffdb A"


def test_a_busy_machine_does_not_give_pages_up(monkeypatch):
    pageworker.run(math.factorial, 1)
    monkeypatch.setattr(pageworker, "_slots", threading.BoundedSemaphore(1))
    monkeypatch.setattr(pageworker, "LIMIT", 6.0)

    async def queue():       # 8 s of work in a row: longer than the limit, but pages keep getting through
        return await asyncio.gather(*(pageworker.arun(time.sleep, 0.5) for _ in range(16)))

    assert asyncio.run(queue()) == [None] * 16


def test_metrics_survive_a_page_the_parser_rejects(monkeypatch):
    async def weight(*_, **__):
        return {"weight_bytes": 10}

    monkeypatch.setattr(router, "measure_weight", weight)
    req = CrawlRequest(url="https://example.com/", task="metrics")
    m = asyncio.run(router._metrics_for(req, "<p>&#" + "1" * 5000 + ";</p>", None))
    assert m.weight_bytes == 10 and (m.partial or "").startswith(router.UNREAD)


def test_deeply_nested_product_data_does_not_raise():
    assert structured.product('<script type="application/ld+json">' + "[" * 100_000 + "</script>") == {}


def test_attributes_are_cut_without_rescanning():
    assert detect.bare_tags("""<a x="<b>" y='>'>t</a> <p data-a = "1">q</p> <div broken""") == "<a>t</a> <p>q</p> <div broken"
    start = time.perf_counter()
    for unit in ('<a b="" c="', '<meta property="og:title" content="', "<a x='", "<a "):
        detect.visible_text(unit * 20_000 + ">")
    assert time.perf_counter() - start < 3
