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


@pytest.mark.parametrize("asked, final, warned", [
    ("https://oldco.com/a1b2/how-we-price-things", "https://newco.com/", True),            # its page did not survive the move
    ("https://news.site.com/news/2010/new-planet-is-found", "https://www.site.com/", True),
    ("https://old.com/2010/02/new-planet-is-found.html", "https://new.com/", True),
    ("https://bit.ly/3xYz", "https://example.com/", False),                 # a short link to a home page
    ("https://doi.org/10.1000/xyz", "https://publisher.com/article/55", False),
    ("https://doi.org/10.25504/FAIRsharing.2abjs5", "https://www.ebi.ac.uk/", False),
    ("https://click.mail.shop.com/ls/click?upn=abc", "https://www.shop.com/", False),
    ("https://oldbrand.com/us/en/", "https://newbrand.com/", False),
    ("https://t.example/c/1f0e9a2b-4c5d-6e7f-8a9b-0c1d2e3f4a5b", "https://shop.com/", False),
])
def test_another_sites_front_page_is_flagged_for_a_deep_address(asked, final, warned):
    from acs import router
    assert bool(router._moved_note(asked, final)) is warned


@pytest.mark.parametrize("body, warned", [
    ("La p\u00e1gina a la que estas intentando acceder no existe.", True),
    ("Sorry, the page you are looking for doesn't exist.", True),
    ("Seite nicht gefunden", True),
    ("Our guide to fixing a page not found error. " + "Real article text. " * 60, False),
    ("Welcome to the shop.", False),
    ("The page you requested doesn&rsquo;t exist.", True),
    ("P&aacute;gina no encontrada", True),
    ("Page&nbsp;not found", True),
    ("The page does not\n   exist", True),
    ("<span>Page</span> Not Found", True),
    ("If the page does not exist, the API creates it.", False),
    ('Replace the default "404 Not Found" response.', False),
    ('</p><div style="display:none"><h2>Page not found</h2></div><p>Shop', False),
])
def test_a_page_that_says_it_does_not_exist_is_flagged(body, warned):
    from acs import router
    assert bool(router._gone_note(f"<html><body><p>{body}</p></body></html>")) is warned


def test_a_real_user_check_is_a_bot_wall():
    from acs.utils.detect import is_bot_challenge
    assert is_bot_challenge("<title>Verification</title><p>Verification Required. Checking if you're a real user...</p>", 200)


def test_the_warning_reaches_the_answer(monkeypatch):
    from acs import router
    from acs.models import CrawlResult

    async def chain(req):
        return CrawlResult(url=req.url, task=req.task, success=True, layer="curl_cffi", status_code=200,
                           html="<html><body><h1>Page not found</h1></body></html>")
    monkeypatch.setattr(router, "_layer_chain", chain)
    r = asyncio.run(router.run(CrawlRequest(url="http://127.0.0.1:9/a", task="html", use_cookies=False, allow_private=True)))
    assert r.page_note and "does not exist" in r.page_note


@pytest.mark.parametrize("apostrophe", ["'", "\u2019", "&#8217;", "&rsquo;"])
def test_a_real_user_check_with_any_apostrophe(apostrophe):
    from acs.utils.detect import is_bot_challenge
    assert is_bot_challenge(f"<p>Checking if you{apostrophe}re a real user...</p>", 200)


@pytest.mark.parametrize("word, shell", [("member", False), ("December", False), ("rectangular", False),
                                         ('<div ng-app="x" class="angular">', True), ('<div class="ember-view">', True)])
def test_a_framework_name_inside_a_word_is_not_an_app_shell(word, shell):
    from acs.utils.detect import needs_js
    assert needs_js(f"<p>Hello {word}</p>") is shell


def test_a_short_text_file_is_an_answer_not_a_shell():
    from acs import router
    from acs.models import CrawlResult
    r = CrawlResult(url="https://x.example/robots.txt", task="html", success=True, layer="curl_cffi", status_code=200,
                    html="User-agent: *\nDisallow: /member/\nDisallow: /__next/\n", content_type="text/plain")
    assert router._classify(r, "curl_cffi") == "ok"


def _table(rows, head="<th>Detector</th><th>Recall</th><th>FA</th>", attrs=""):
    from acs import reader
    html = f"<table {attrs}><tr>{head}</tr>" + "".join(f"<tr><td>{a}</td><td>{b}</td><td>{c}</td></tr>" for a, b, c in rows)
    d = reader.describe(f"<html><body>{html}</table></body></html>", keep=True)
    page = {"texts": d["texts"], "pieces": d["pieces"]}
    kept = [t.startswith(("H", "Detector", "Recall", "FA", "name")) for t in d["texts"]]      # what the model kept
    return reader, page, kept


RESULTS = [(f"H{i}", f"0.{i}5", f"0.0{i}") for i in range(1, 5)]


def test_a_results_table_keeps_its_numbers():
    reader, page, kept = _table(RESULTS)
    assert all(reader._whole_rows(page, kept, True))
    assert reader._whole_rows(page, kept) == kept                         # questions and parts keep their word limits
    assert not any(reader._whole_rows(page, [False] * len(kept), True))   # a table it dropped stays dropped


@pytest.mark.parametrize("kwargs", [
    {"rows": RESULTS, "head": "<td>Detector</td><td>Recall</td><td>FA</td>"},          # no heading cell
    {"rows": RESULTS, "attrs": 'role="presentation"'},
    {"rows": [(f"H{i}", "alpha", "beta") for i in range(4)]},                          # words, not numbers
    {"rows": [(f"H{i}", str(i), str(i)) for i in range(300)]},                         # too big
])
def test_other_tables_are_left_to_the_reader(kwargs):
    reader, page, kept = _table(**kwargs)
    assert not all(reader._whole_rows(page, kept, True))


def test_a_long_odd_cell_does_not_stall():
    import time
    from acs import reader
    t0 = time.monotonic()
    assert not reader.NUMBER.fullmatch("1" * 60000 + "a")
    assert time.monotonic() - t0 < 2


@pytest.mark.parametrize("html", ['<meta content="%7B%22EmberENV%22%3A1%7D">', '<div id="emberApp">'])
def test_an_ember_shell_is_still_one(html):
    from acs.utils.detect import needs_js
    assert needs_js(html)


def test_the_default_view_asks_for_whole_tables(monkeypatch):
    from acs import reader, router
    from acs.models import CrawlResult
    asked = []

    def view(page, chosen, tables_too=False):
        asked.append(tables_too)
        return "<p>x</p>"
    monkeypatch.setattr(reader, "view", view)
    monkeypatch.setattr(reader, "read", lambda *a, **k: {"kind": "listing", "texts": ["a"], "p": [1.0], "words": [1],
                                                          "chosen": [True], "confidence": 0.9, "tree": None, "pieces": [[]]})
    router._read(CrawlResult(url="https://x.example/", task="text", success=True, layer="curl_cffi", html="<p>a</p>"), False)
    assert asked == [True]


@pytest.mark.parametrize("success", [False, True])
def test_a_failed_fetch_is_an_mcp_error(monkeypatch, success):
    pytest.importorskip("mcp")
    from mcp.types import CallToolResult
    from acs import mcp_server, router
    from acs.models import CrawlResult

    async def run(req):
        return CrawlResult(url=req.url, task="text", success=success, layer="curl_cffi", html="Access denied",
                           error=None if success else "HTTP 403")
    monkeypatch.setattr(router, "run", run)
    import asyncio
    out = asyncio.run(mcp_server.mcp._tool_manager.call_tool("crawl", {"url": "https://x.example/"}, convert_result=True))
    if success:
        assert not isinstance(out, CallToolResult)
    else:
        assert out.isError and out.content[0].text.startswith("NOT RETRIEVED: HTTP 403")
        assert '"success": false' in out.content[1].text      # the tool's own reply is still there


@pytest.mark.parametrize("chrome, suggest", [("chrome:blocked", False), ("chrome:busy", True), ("scrapling:blocked", True)])
def test_chrome_is_not_suggested_after_chrome_was_blocked(chrome, suggest):
    from acs import router
    from acs.models import CrawlRequest
    msg = router._why_failed(CrawlRequest(url="https://x.example/"), ["curl_cffi:blocked", chrome], [], True, "bot_wall")
    assert ("force_layer='chrome'" in msg) is suggest


@pytest.mark.parametrize("reply, flagged", [
    ('{"total": 2, "ok": 0, "failed": 2, "results": []}', True),
    ('{"total": 2, "ok": 1, "failed": 1, "results": []}', False),
    ('{"success": false, "note": "no results", "result": "x"}', True),
    ('{"ok": false, "error": "stale ref"}', True),             # browser()
    ('{"ok": true}', False),
    ('{"query": "q", "results": [], "errors": ["brave: timeout"]}', True),
    ('{"query": "q", "results": [1], "search_errors": ["x"]}', False),
    ('not json', False),
])
def test_what_counts_as_an_mcp_error(reply, flagged):
    pytest.importorskip("mcp")
    from mcp.types import CallToolResult, TextContent
    from acs import mcp_server
    assert isinstance(mcp_server._flag_failure([TextContent(type="text", text=reply)]), CallToolResult) is flagged


@pytest.mark.parametrize("reply, doubt", [
    ({"success": True, "content_confidence": "high"}, None),
    ({"success": True, "content_confidence": "login_wall"}, "log-in page"),
    ({"success": True, "content_confidence": "high", "page_note": "NOT THE PAGE ASKED FOR, probably"}, "NOT THE PAGE"),
    ({"results": [{"crawled": False}, {"crawled": False}], "total": 2}, "snippets only"),
    ({"results": [{"crawled": False}, {"crawled": True}], "total": 2}, None),
])
def test_a_doubtful_success_says_so_first(reply, doubt):
    pytest.importorskip("mcp")
    import json
    from mcp.types import CallToolResult, TextContent
    from acs import mcp_server
    out = mcp_server._flag_failure([TextContent(type="text", text=json.dumps(reply))])
    if doubt is None:
        assert not isinstance(out, CallToolResult)
    else:
        assert isinstance(out, CallToolResult) and not out.isError
        assert out.content[0].text.startswith("UNSURE:") and doubt in out.content[0].text


def test_extract_and_batch_carry_the_doubt(monkeypatch):
    pytest.importorskip("mcp")
    import asyncio, json
    from acs import mcp_server, router
    from acs.models import CrawlResult

    async def run(req):
        return CrawlResult(url=req.url, task="html", success=True, layer="curl_cffi", html="<p>Sign in</p>",
                           content_confidence="login_wall")

    async def ask(prompt, **kw):
        return '{"a": 1}'
    monkeypatch.setattr(router, "run", run)
    from acs.utils import claude_cli
    monkeypatch.setattr(claude_cli, "ask", ask)
    out = asyncio.run(mcp_server.mcp._tool_manager.call_tool(
        "extract", {"url": "https://x.example/", "instruction": "a", "ai_backend": "claude"}, convert_result=True))
    assert out.content[0].text.startswith("UNSURE: this looks like a log-in page"), out

    rows = {"results": [{"url": "u1", "success": True, "page_note": "NOT THE PAGE"}, {"url": "u2", "success": True}], "ok": 2}
    assert mcp_server._doubt(rows).startswith("1 of 2 pages")
    assert mcp_server._doubt({"results": [{"url": "u2", "success": True, "content_confidence": "high"}]}) == ""


def test_the_engine_loads_plain_http_without_a_warning_screen():
    import types
    from acs.own_engine import engine
    fp = types.SimpleNamespace(user_agent="x", locale="en-US", viewport_w=1, viewport_h=1)
    me = types.SimpleNamespace(profile_dir="p", fp=fp, hidden=False, headless=True, _proxy_server=None)
    cls = next(c for c in vars(engine).values() if isinstance(c, type) and "_flags" in vars(c))
    features = [f for f in cls._flags(me, 1) if f.startswith("--disable-features=")]
    assert len(features) == 1 and "HttpsFirstBalancedModeAutoEnable" in features[0]


def test_the_engine_knows_the_address_of_the_document_it_read():
    import asyncio, types
    from acs.own_engine import engine
    cls = next(c for c in vars(engine).values() if isinstance(c, type) and "_outer_html" in vars(c))

    async def send(method, params=None):
        if method == "DOM.getDocument":
            return {"root": {"nodeId": 1, "documentURL": "chrome-error://chromewebdata/"}}
        return {"outerHTML": "<html></html>"}
    me = types.SimpleNamespace(_send=send, _shown_url="")
    asyncio.run(cls._outer_html(me))
    assert me._shown_url.startswith("chrome-error:")


def test_screenshot_and_endpoints_carry_the_doubt(monkeypatch):
    pytest.importorskip("mcp")
    pytest.importorskip("PIL")
    import asyncio, base64, io
    from PIL import Image
    from acs import mcp_server, router
    from acs.models import CrawlResult
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, "PNG")

    async def run(req):
        return CrawlResult(url=req.url, task=req.task, success=True, layer="playwright", page_note="NOT THE PAGE",
                           screenshot_b64=base64.b64encode(buf.getvalue()).decode(), links=[])
    monkeypatch.setattr(router, "run", run)
    call = lambda n: asyncio.run(mcp_server.mcp._tool_manager.call_tool(n, {"url": "https://x.example/"}, convert_result=True))
    assert call("screenshot")[0].text.startswith("UNSURE: NOT THE PAGE")
    assert call("discover_endpoints").content[0].text.startswith("UNSURE: NOT THE PAGE")


def _text_file(body):
    from acs.models import CrawlResult
    return CrawlResult(url="https://x.example/README.md", task="text", success=True, layer="curl_cffi", html=body,
                       content_type="text/plain; charset=utf-8")


def test_a_question_about_a_text_file_quotes_the_lines_unchanged():
    from acs import router
    body = "\n".join(["# Legend", "    def __init__(self):  # zebra_count"] + [f"- server {i} does things" for i in range(900)])
    out = router._read(_text_file(body), False, "zebra_count").html
    assert "    def __init__(self):  # zebra_count" in out and len(out.split()) < 500
    assert router._read(_text_file(body), False, "giraffe") is None             # no match: give the whole text
    assert router._read(_text_file(body), False, "what is this") is None


def test_a_question_about_a_huge_text_file_is_quick():
    import time
    from acs import router
    t0 = time.monotonic()
    router._read(_text_file("\n".join(f"line {i} about things" for i in range(100_000))), False, "things")
    assert time.monotonic() - t0 < 10


@pytest.mark.parametrize("final, warned", [("/magic_links/new", True), ("/users/sign_in", True), ("/sessions/new", True),
                                           ("/dashboard/overview", False), ("/blog/magic-links-explained", False),
                                           ("/training/sessions/newsletter", False)])
def test_a_redirect_to_a_sign_in_page_is_said(final, warned):
    from acs import router
    assert bool(router._moved_note("https://x.example/dashboard", "https://x.example" + final)) is warned
