"""Pages ACS dropped on the public benchmark although one of its own layers had fetched them."""
import asyncio
from types import SimpleNamespace

from acs import router
from acs.models import CrawlRequest, CrawlResult
from acs.utils import detect
from acs.utils.detect import is_bot_challenge
from acs.utils.netguard import private_host_reason

_TEXT = "<p>" + "Real article words here. " * 400 + "</p>"


def test_waf_names_in_a_real_pages_script_are_not_a_bot_check():
    page = "<html><script>window.awsWafCookieDomainList = ['.bank.example'];</script><body>" + _TEXT
    assert not is_bot_challenge(page, 200)
    assert is_bot_challenge("<html><script>window.awsWafCookieDomainList = [];</script><body></body>", 200)


def test_only_a_browsers_error_status_is_final():
    page = CrawlResult(url="https://example.com", task="html", success=True, layer="x", html=_TEXT, status_code=502)
    assert router._classify(page, "curl_cffi") == "blocked"
    assert router._classify(page, "playwright") == "fatal"
    gone = page.model_copy(update={"status_code": 404})
    assert router._classify(gone, "curl_cffi") == "fatal"


def test_backslash_is_refused_only_where_it_can_change_the_host():
    run = lambda url: asyncio.run(private_host_reason(url))
    assert "backslash" in run("https://example.com\\@127.0.0.1/")
    assert "backslash" in run("https://example.com/a\\b")
    assert "backslash" not in (run("https://93.184.216.34/x?id=a\\b") or "")


def test_an_article_in_paragraphs_does_not_come_back_as_the_whole_page():
    page = "<html><body>" + "<div>comment or menu entry</div>" * 500
    article = "\n".join(["A paragraph of the article that goes on for a while. " * 6] * 3)
    assert not router._kept_too_little(article, page)
    assert router._kept_too_little("\n".join(["Listing item"] * 40), page)


def test_a_short_chinese_article_is_not_taken_for_a_listing():
    page = "<nav>" + "<a>首页预报预警雷达云图</a>" * 300 + "</nav><p>正文</p>"
    article = "\n".join(["6月以来，江南华南降雨持续，多地累计雨量超过常年同期，气象部门提醒公众注意防范山洪和城市内涝等次生灾害。" * 2] * 4)
    assert not router._kept_too_little(article, page)
    assert router._kept_too_little("\n".join(["降雨高温最新消息"] * 40), page)


def test_scrapling_goes_next_after_a_failed_plain_fetch():
    chain = ["curl_cffi", "playwright", "patchright", "scrapling"]
    router._scrapling_next(chain, "curl_cffi")
    assert chain == ["curl_cffi", "scrapling", "playwright", "patchright"]
    router._scrapling_next(chain, "playwright")     # after a browser the order stays
    assert chain == ["curl_cffi", "scrapling", "playwright", "patchright"]


def test_a_wall_with_its_script_inline_is_not_a_page():
    wall = "<html><script>" + "var a=1;" * 2000 + "</script><body><h1>Access Denied</h1><p>Reference 18.2f</p></body></html>"
    assert detect.is_bot_challenge(wall, 200)
    article = "<body>" + "<p>How to fix an access denied error in Windows, step by step.</p>" * 100 + "</body>"
    assert not detect.is_bot_challenge(article, 200)


def test_a_redirect_stub_is_rendered():
    assert detect.looks_unrendered("<body>Redirecting to www.example.com</body>")
    assert not detect.looks_unrendered("<body>The museum moved to a new building in 2019.</body>")


def test_a_blocked_render_does_not_end_the_chain(monkeypatch):
    thin = "<html><script src=a.js></script><body>Skyscanner</body></html>"
    full = "<html><body>" + "<p>Cheap flights from Pune to Delhi, compared across airlines.</p>" * 40 + "</body></html>"
    pages = {"curl_cffi": (200, thin), "playwright": (403, "<body>Access Denied</body>"), "patchright": (200, full)}

    def layer(name):
        async def fetch(req):
            status, html = pages[name]
            return CrawlResult(url=req.url, task=req.task, success=status == 200, layer=name, html=html, status_code=status)
        return SimpleNamespace(fetch=fetch)

    monkeypatch.setattr(router, "LAYER_MODULES", {n: layer(n) for n in pages})
    monkeypatch.setattr(router, "STEALTH_CHAINS", {"auto": list(pages)})
    got = asyncio.run(router._layer_chain(CrawlRequest(url="https://skyscanner.example/", task="html")))
    assert got.layer == "patchright" and "Cheap flights" in got.html


def test_article_true_skips_the_whole_page_fallback():
    from acs import router
    from acs.models import CrawlResult
    post = "".join(f"<p>Opening post, short line {i} of the thread, with a few more words.</p>" for i in range(6))
    replies = "".join(f"<div class='comment'><span>reply number {i} here</span></div>" for i in range(200))
    page = CrawlResult(url="http://example.com/t", task="text", success=True, layer="httpx",
                       html=f"<html><body><article>{post}</article><section id='comments'>{replies}</section></body></html>")
    assert "reply number 150" in router._postprocess_text(page).html
    assert "reply number 150" not in router._postprocess_text(page, article=True).html


def test_slow_text_cleanup_does_not_stall_other_requests(monkeypatch):
    """A heavy page's cleanup runs in a thread: the server keeps answering and timeouts can fire."""
    import asyncio
    import time

    from acs import router
    from acs.models import CrawlRequest, CrawlResult

    async def fetched(req):
        return CrawlResult(url=req.url, task=req.task, success=True, layer="httpx", html="<p>x</p>")

    def slow(result, article=False, comments=True):
        time.sleep(1)
        return result

    monkeypatch.setattr(router, "_layer_chain", fetched)
    monkeypatch.setattr(router, "_postprocess_text", slow)

    async def go():
        job = asyncio.create_task(router.run(CrawlRequest(url="http://example.com/slow-cleanup", task="text", force_layer="httpx")))
        t = time.monotonic()
        await asyncio.sleep(0.2)
        waited = time.monotonic() - t
        await job
        return waited

    assert asyncio.run(go()) < 0.7


def test_google_ai_mode_page_is_reduced_to_the_reply():
    from acs.research import ai_mode_answer
    page = "\n".join(["History", "AI Mode reply for q?", "HTTPS is HTTP ", "[Highlight start]", "with encryption",
                      "[Highlight end]", ".", "GeeksforGeeks", "Port\t443", "AI Mode reply for q?", "Export to Sheets",
                      "Want more?", "Try without personalization", "GeeksforGeeks", "HTTP vs HTTPS"])
    assert ai_mode_answer(page)["answer"] == "HTTPS is HTTP with encryption.\nPort\t443\nWant more?"


def test_google_questions_run_side_by_side_and_stop_at_the_human_check(monkeypatch):
    import asyncio

    from acs import server

    monkeypatch.setenv("ACS_GOOGLE_GAP_S", "0.3")
    monkeypatch.setattr(server, "_google_next", 0.0)
    monkeypatch.setattr(server, "_google_stop_until", 0.0)
    began, ended = [], []

    async def answer():
        began.append(server.time.monotonic())
        await asyncio.sleep(0.6)
        ended.append(server.time.monotonic())
        return {"ok": True}

    async def check():
        return {"ok": False, "blocked": True}

    async def go():
        both = await asyncio.gather(server._google_paced(answer), server._google_paced(answer))
        assert all(r["ok"] for r in both)
        assert 0.14 <= began[1] - began[0] < ended[0] - began[0]      # spaced, and overlapping
        await server._google_paced(check)
        assert "human check" in (await server._google_paced(answer))["error"]
        assert len(began) == 2

    asyncio.run(go())
