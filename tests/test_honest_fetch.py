"""What a fetch reports must be what happened: the real status, the set proxy, the machine's own clock."""
import asyncio
import contextlib

import pytest

from acs.layers import cdp_layer, curlcffi_layer
from acs.models import CrawlRequest


async def _serve(tag, hits):
    async def handle(r, w):
        await r.readuntil(b"\r\n\r\n")
        hits.append(tag)
        w.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await w.drain()
        w.close()
    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"


def test_no_proxy_in_the_environment_cannot_skip_the_set_proxy(monkeypatch):
    pytest.importorskip("curl_cffi")
    monkeypatch.setenv("NO_PROXY", "*")

    async def run():
        hits = []
        origin, url = await _serve("direct", hits)
        proxy, via = await _serve("proxy", hits)
        async with origin, proxy:
            await curlcffi_layer.fetch(CrawlRequest(url=url, proxy=via, allow_private=True, use_cookies=False))
        return hits

    assert asyncio.run(run()) == ["proxy"]


def test_no_proxy_in_the_environment_cannot_skip_the_guard_on_downloads(monkeypatch, tmp_path):
    pytest.importorskip("curl_cffi")
    from acs import download
    from acs.utils import egress
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setattr(download, "OUT", tmp_path)

    async def run():
        hits = []
        origin, url = await _serve("direct", hits)
        proxy, via = await _serve("proxy", hits)

        async def guard():
            return via
        monkeypatch.setattr(egress, "proxy_url", guard)
        async with origin, proxy:
            await download._file(url + "/a.txt")
        return hits

    assert asyncio.run(run()) == ["proxy"]


ITEM, LOGIN = "https://shop.example/item", "https://shop.example/login"
SAVED = {"content-disposition": "attachment; filename=a.zip"}


# each answer: (status, how it arrived, where the tab is afterwards)
@pytest.mark.parametrize("answers, status", [
    ([(404, "page", ITEM)], 404),
    ([(403, "page", ITEM), (200, "page", ITEM)], 200),                  # a challenge that cleared
    ([(403, "page", ITEM), (200, "page", LOGIN)], 403),                 # refused, then sent elsewhere
    ([(200, "page", ITEM), (403, "download", ITEM)], 200),              # a file, not what is on screen
    ([(200, "page", ITEM), (404, "frame", ITEM)], 200),
    ([(200, "page", ITEM), (500, "image", ITEM)], 200),
    ([(200, "page", ITEM), (204, "page", ITEM)], 200),
])
def test_cdp_reports_the_status_of_what_is_on_screen(monkeypatch, answers, status):
    pytest.importorskip("playwright")
    from acs.layers import _browser

    class Page:
        main_frame = object()

        def on(self, event, fn):
            self.answer = fn

        async def goto(self, url, **k):
            first = None
            for code, kind, self.url in answers:
                request = type("Request", (), {"is_navigation_request": lambda s, k=kind: k != "image"})()
                response = type("Response", (), {"request": request, "status": code, "url": url,
                                                 "frame": object() if kind == "frame" else self.main_frame,
                                                 "headers": SAVED if kind == "download" else {}})()
                self.answer(response)
                first = first or response
            return first

        async def wait_for_timeout(self, ms): pass
        async def content(self): return "<p>page</p>"
        async def close(self): pass

    class Context:
        async def new_page(self): return Page()

    class Playwright:
        class chromium:
            async def connect_over_cdp(*a, **k):
                return type("Browser", (), {"contexts": [Context()]})()

    @contextlib.asynccontextmanager
    async def started(_):
        yield Playwright()

    async def connected():
        return True

    monkeypatch.setattr(_browser, "started", started)
    monkeypatch.setattr(cdp_layer, "is_connected", connected)
    r = asyncio.run(cdp_layer.fetch(CrawlRequest(url=ITEM)))
    assert (r.success, r.status_code, r.final_url) == (status < 400, status, answers[-1][2])


def test_engine_leaves_the_machines_timezone():
    from acs.own_engine import engine
    import inspect
    assert "setTimezoneOverride" not in inspect.getsource(engine)
