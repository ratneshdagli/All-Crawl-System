"""The agent bugs found in recorded runs (2026-12-31), each with a small page or text that shows it."""
import asyncio
import contextlib
import http.server
import threading
import time

import pytest

from acs import agent


@contextlib.contextmanager
def site(pages: dict):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_GET(self):
            status, body, wait = pages.get(self.path, (404, "not found", 0))
            time.sleep(wait)
            self.send_response(status)
            self.send_header("content-type", "text/html")
            self.end_headers()
            self.wfile.write(body.encode())
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}"
    finally:
        srv.shutdown()


def browser(run):
    """run(page) in a headless Chromium of our own; skipped where there is none."""
    pw_api = pytest.importorskip("playwright.async_api")

    async def go():
        async with pw_api.async_playwright() as pw:
            b = await pw.chromium.launch()
            try:
                return await run(await b.new_page())
            finally:
                await b.close()
    try:
        return asyncio.run(go())
    except Exception as e:
        if "Executable doesn't exist" in str(e):
            pytest.skip("no Chromium")
        raise


def test_missing_closing_brackets_are_added_and_nothing_else():
    assert agent._parse('{"actions": [{"do": "wait"}]') == [{"do": "wait"}]
    assert agent._parse('```json\n{"actions": [{"do": "wait", "reason": "a } b"}\n```')[0]["do"] == "wait"
    for cut in ('{"actions": [{"do": "type", "text": "half', '{"actions": [{"do": "click", "ref": "e1",', "{bad"):
        assert agent._parse(cut) is None


LIST = """<div id=l style="height:100px;overflow:auto"><button id=b>first</button><div style="height:900px"></div></div>
<div style="height:3000px"></div><button id=out>outside</button>"""


def test_scroll_with_a_ref_scrolls_that_list():
    async def run(page):
        await page.set_content(LIST)
        for ref, el in (("x", "#b"),):
            moved = await page.locator(el).evaluate(agent._SCROLL, 1)
        assert moved == "list" and await page.evaluate("l.scrollTop") > 0 and await page.evaluate("scrollY") == 0
        for _ in range(20):
            moved = await page.locator("#b").evaluate(agent._SCROLL, 1)
        assert moved == "end"
        assert await page.locator("#out").evaluate(agent._SCROLL, 1) == "page"
    browser(run)


def test_a_missing_page_is_named():
    class Req:
        allow_private = True

    with site({"/": (200, "home", 0)}) as url:
        async def run(page):
            assert await agent._act(Req(), page, {"do": "goto", "url": url + "/gone"}) == "the server answered HTTP 404"
            assert await agent._act(Req(), page, {"do": "goto", "url": url + "/"}) is None
        browser(run)


def test_a_cut_claim_of_success_is_not_completed():
    assert agent._parse('{"do":"done","success":true,"checks":[{"met":true}') is None
    assert agent._parse('Page says {"actions":[{"do":"goto","url":"x"}]') is None


def test_a_cut_off_ending_is_asked_again():
    from acs import agent
    assert agent._parse('{"actions":[{"do":"done","checks":[{"condition":"x","met":true}]') is None
    assert agent._parse('{"actions":[{"do":"done","answer":"no","success":false}]')
