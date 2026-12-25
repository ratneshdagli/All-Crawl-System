"""Offline checks for the public-endpoint guards and the social reader."""
import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from acs.layers import agent_reach_layer as ar, curlcffi_layer, httpx_layer
from acs.models import CrawlRequest
from acs.utils import netguard
from acs.utils.detect import is_low_quality
from acs.utils.netguard import private_host_reason


def test_netguard_blocks_non_public():
    for url in ("http://127.0.0.1/", "http://100.64.0.1/", "http://192.168.1.1/", "http://[::1]/",
                "http:127.0.0.1:8900/logs", "file:///C:/x", "http://127.0.0.1:8900\\@example.com/"):
        assert asyncio.run(private_host_reason(url)), url
    assert asyncio.run(private_host_reason("http://93.184.215.14/")) is None


def test_public_mode_refuses_proxy_and_cdp(monkeypatch):
    from acs import router
    monkeypatch.setenv("ACS_PUBLIC", "1")
    for kw in ({"proxy": "http://127.0.0.1:1"}, {"force_layer": "cdp"}, {"allow_private": True}):
        r = asyncio.run(router.run(CrawlRequest(url="https://example.com", **kw)))
        assert not r.success and "disabled" in r.error


def test_public_mode_refuses_fill_and_submit(monkeypatch):
    from acs import router
    monkeypatch.setenv("ACS_PUBLIC", "1")
    for act in ({"fill": {"selector": "#a", "text": "x"}}, {"submit": "button"}):
        r = asyncio.run(router.run(CrawlRequest(url="https://example.com", actions=[act])))
        assert not r.success and "disabled" in r.error
    with pytest.raises(ValueError):
        CrawlRequest(url="https://example.com", actions=[{"fill": "no selector"}])


def test_low_quality_stubs():
    assert is_low_quality("<html><body></body></html>")
    assert is_low_quality("OK")
    assert not is_low_quality("<html><body><p>book a cookie</p></body></html>")
    assert not is_low_quality("203.0.113.7")


@pytest.mark.parametrize("pin", ["0", "1"])      # the redirect check alone, and with the DNS-pinning proxy on top
@pytest.mark.parametrize("layer", [httpx_layer, curlcffi_layer])
def test_redirect_into_localhost_is_never_sent(layer, pin, monkeypatch):
    monkeypatch.setenv("ACS_PIN_DNS", pin)
    hits = []

    class Inner(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()

    class Outer(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("location", f"http://127.0.0.1:{inner}/secret")
            self.end_headers()

    def serve(handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server.server_address[1]

    inner, outer = serve(Inner), serve(Outer)
    real = netguard.private_host_reason

    async def only_outer_is_public(url):
        return None if f":{outer}/" in url else await real(url)

    monkeypatch.setattr(netguard, "private_host_reason", only_outer_is_public)
    r = asyncio.run(layer.fetch(CrawlRequest(url=f"http://127.0.0.1:{outer}/", use_cookies=False)))
    assert not r.success and hits == []
    if pin == "0":
        assert "Blocked" in r.error


def test_scraped_video_page_says_it_is_not_a_transcript(monkeypatch):
    from acs import router
    from acs.models import CrawlResult

    async def scraped(req):
        return CrawlResult(url=req.url, task=req.task, success=True, layer="playwright", html="page chrome")

    monkeypatch.setattr(router, "_route", scraped)
    video = asyncio.run(router.run(CrawlRequest(url="https://youtu.be/abc", task="text")))
    other = asyncio.run(router.run(CrawlRequest(url="https://www.youtube.com/@channel", task="text")))
    assert "no transcript" in video.html and other.html == "page chrome"


def test_public_extract_ignores_caller_model(monkeypatch):
    import httpx
    from acs import mcp_server

    seen = []

    async def post(self, url, **kw):
        seen.append(url)
        raise RuntimeError("stop here")

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setenv("ACS_PUBLIC", "1")
    asyncio.run(mcp_server.extract(html="<p>x</p>", ai_backend="gemini", ai_model="../../../../_stats?x="))
    assert seen and "_stats" not in seen[0]


def test_markdown_drops_script_text():
    from acs import router
    from acs.models import CrawlResult

    r = router._postprocess_markdown(CrawlResult(
        url="https://example.com", task="markdown", success=True, layer="curl_cffi",
        html="<head><script>var gtag=1</script><style>p{}</style></head><body><p>hello</p></body>"))
    assert r.html.strip() == "hello"


def test_social_reply_parsing():
    assert ar.items_text({"ok": True, "items": []}) == ""
    assert "hello" in ar.items_text({"items": [{"title": "t", "text": "hello"}]})


def test_llm_text_drops_menus_so_specs_fit_the_window():
    from acs.utils.detect import llm_text
    menu = "".join(f"<li>Menu entry {i}</li>" for i in range(2000))
    html = f"<body><nav>{menu}</nav><main><p>{'Warranty 6 months. PPS 3.3-11V. ' * 30}</p></main><footer>Contact us</footer></body>"
    t = llm_text(html)
    assert "Warranty" in t and "Menu entry" not in t and len(t) < 12000


def test_text_returns_whole_thread_when_main_content_keeps_only_first_post(monkeypatch):
    import trafilatura
    from acs import router
    from acs.models import CrawlResult
    posts = "".join(f"<div class='post'><p>Post number {i}: " + "words about the split voice " * 25 + "</p></div>" for i in range(12))
    html = f"<body><nav>menu</nav><main>{posts}</main></body>"
    monkeypatch.setattr(trafilatura, "extract", lambda *a, **k: "Post number 0: first post only")
    monkeypatch.setattr(router, "_read", lambda *a: None)      # the older path, used when the reader finds nothing
    r = router._postprocess_text(CrawlResult(url="https://x.test/t", task="text", success=True, layer="curl_cffi", html=html))
    assert "Post number 11" in r.html and r.layer.endswith("+visible_text") and r.escalation_log


def test_rest_api_refuses_a_rebound_host_name(monkeypatch):
    from fastapi.testclient import TestClient
    from acs import server
    monkeypatch.delenv("ACS_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("ACS_ROLE", raising=False)
    c = TestClient(server.app, base_url="http://127.0.0.1:8900")
    assert c.get("/load", headers={"host": "attacker.example:8900"}).status_code == 421
    for good in ("127.0.0.1:8900", "localhost:8900", "[::1]:8900"):
        assert c.get("/load", headers={"host": good}).status_code == 200, good
    monkeypatch.setenv("ACS_ALLOWED_HOSTS", "acs.lan")
    assert c.get("/load", headers={"host": "acs.lan"}).status_code == 200


def test_block_detection_reads_the_page_not_its_scripts():
    """Three misjudgements the quality benchmark found (benchmarks/results)."""
    from acs.utils.detect import content_confidence
    short_page = "<p>Contact us by e-mail. Our shop opens at nine.</p>" * 3
    assert not is_low_quality(f"<html><body>{short_page}<script>var e='server not found'</script></body></html>")
    assert is_low_quality("<html><body><script>" + "var a=1;" * 300 + "</script></body></html>")
    # a small shop page with "Log in" and "Sign up" in its menu is not a login wall
    menu = "<a>Log in</a> <a>Sign up</a> " + "<p>Fresh pasta, sauces and pantry goods, made daily in Boulder.</p>" * 9
    assert content_confidence(f"<html><body>{menu}</body></html>") == "high"
    assert content_confidence("<html><body>Log in or sign up to continue</body></html>") == "login_wall"


def test_a_robot_check_sent_as_401_is_not_final():
    from acs import router
    from acs.models import CrawlResult
    page = lambda body: CrawlResult(url="http://x.test/", task="html", success=True, layer="curl_cffi",
                                    status_code=401, html=f"<html><body>{body}</body></html>")
    assert router._classify(page("Ich bin kein Roboter"), "curl_cffi") != "fatal"
    assert router._classify(page("Please enter your password"), "curl_cffi") == "fatal"
