"""Pages ACS dropped on the public benchmark although one of its own layers had fetched them."""
import asyncio

from acs import router
from acs.models import CrawlRequest, CrawlResult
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


def test_scrapling_goes_next_after_a_failed_plain_fetch():
    chain = ["curl_cffi", "playwright", "patchright", "scrapling"]
    router._scrapling_next(chain, "curl_cffi")
    assert chain == ["curl_cffi", "scrapling", "playwright", "patchright"]
    router._scrapling_next(chain, "playwright")     # after a browser the order stays
    assert chain == ["curl_cffi", "scrapling", "playwright", "patchright"]


def test_scrapling_gives_up_early_unless_forced(monkeypatch):
    """A Cloudflare solve that never finishes must not hold a browser slot for the whole request."""
    from acs.layers import scrapling_layer

    class Stuck:
        @staticmethod
        async def async_fetch(url, **kw):
            await asyncio.sleep(5)

    async def direct(req):
        return None

    monkeypatch.setattr(scrapling_layer, "StealthyFetcher", Stuck, raising=False)
    monkeypatch.setattr(scrapling_layer, "_AVAILABLE", True)
    monkeypatch.setattr(scrapling_layer.egress, "for_request", direct)
    monkeypatch.setattr(scrapling_layer, "AUTO_CAP_S", 0.05)
    res = asyncio.run(scrapling_layer.fetch(CrawlRequest(url="https://example.com", timeout=1)))
    assert not res.success and "gave up" in res.error and res.latency_ms < 900
