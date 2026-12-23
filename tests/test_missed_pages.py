"""Pages ACS dropped on the public benchmark although one of its own layers had fetched them."""
import asyncio

from acs import router
from acs.models import CrawlResult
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
