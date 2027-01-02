"""The shared browser flow keeps its driver and stops waiting once a page is still."""
import asyncio

import pytest

pytest.importorskip("playwright")
from acs.layers import _browser  # noqa: E402


class Browser:
    closed = False

    async def close(self):
        self.closed = True


def driver(launch):
    """A factory like async_playwright; counts the drivers started."""
    started = []

    class Manager:
        async def __aenter__(self):
            started.append(1)
            return type("Playwright", (), {"chromium": type("Chromium", (), {"launch": staticmethod(launch)})})()

    return Manager, started


def test_one_driver_serves_every_request():
    async def launch(**_):
        return Browser()

    make, started = driver(launch)

    async def go():
        _browser._drivers.clear()
        await asyncio.gather(*(_browser.launched("x", make, {}) for _ in range(5)))
        await _browser.launched("x", make, {})

    asyncio.run(go())
    assert len(started) == 1


def test_a_dead_driver_is_replaced_once():
    calls = []

    async def launch(**_):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("Connection closed while reading from the driver")
        return Browser()

    make, started = driver(launch)

    async def go():
        _browser._drivers.clear()
        return await _browser.launched("x", make, {})

    assert isinstance(asyncio.run(go()), Browser) and len(started) == 2


def test_a_browser_that_arrives_after_the_caller_left_is_closed():
    browser = Browser()

    async def launch(**_):
        await asyncio.sleep(0.2)
        return browser

    make, _ = driver(launch)

    async def go():
        _browser._drivers.clear()
        waiting = asyncio.create_task(_browser.launched("x", make, {}))
        await asyncio.sleep(0.05)
        waiting.cancel()
        await asyncio.sleep(0.4)

    asyncio.run(go())
    assert browser.closed


def _settled_after(page_html: str, most: float = 2.0):
    from playwright.async_api import async_playwright

    async def go():
        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch()
            except Exception as e:
                pytest.skip(f"no Chromium here: {str(e)[:80]}")
            page = await browser.new_page()
            await page.add_init_script(_browser._COUNT_PENDING)
            busy = _browser.watch_loading(page)
            await page.goto("data:text/html," + page_html, wait_until="domcontentloaded")
            clock = asyncio.get_running_loop().time
            start = clock()
            await _browser.settle(page, busy, most)
            took, html = clock() - start, await page.content()
            await browser.close()
            return took, html

    return asyncio.run(go())


def test_a_still_page_is_not_waited_for():
    took, _ = _settled_after("<p>all here</p>")
    assert took < 1.5


def test_a_page_that_draws_itself_from_a_timer_is_waited_for():
    took, html = _settled_after("<div id=d></div><script>setTimeout(function(){d.textContent='drawn'+' late'},1500)</script>")
    assert "<div id=\"d\">drawn late</div>" in html


def test_a_page_that_never_stops_changing_ends_at_the_longest_wait():
    took, _ = _settled_after("<div id=d></div><script>setInterval(function(){d.textContent+='x'},100)</script>", 1.5)
    assert 1.4 < took < 2.5


_LATE = "<div id=d>Loading</div><script>var done=function(){d.textContent='drawn'+' late'};"


@pytest.mark.parametrize("script", [
    "var n=0;(function step(){if(++n==4)return done();setTimeout(step,400)})()",      # a chain of short timers
    "var i=setInterval(function(){clearInterval(i);done()},1200)",
    "var t=Date.now();(function f(){Date.now()-t>1200?done():requestAnimationFrame(f)})()",
    "AbortSignal.timeout(1200).onabort=done",
    "var w=new Worker(URL.createObjectURL(new Blob(['setTimeout(()=>postMessage(1),1200)'])));w.onmessage=done",
    "d.animate([{opacity:0},{opacity:1}],1200).finished.then(done)",                 # an intro animation
    "var t=Date.now();(function p(){Date.now()-t>1200?done():setTimeout(p,50)})()",
])
def test_other_ways_of_drawing_late_are_waited_for(script):
    _, html = _settled_after(_LATE + script + "</script>")
    assert "drawn late</div>" in html


def test_a_page_about_to_redirect_itself_is_not_called_settled():
    took, _ = _settled_after("<meta http-equiv=refresh content='30;url=data:,x'><p>Redirecting soon</p>", 1.5)
    assert took >= 1.4
