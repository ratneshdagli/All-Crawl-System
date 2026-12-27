"""Search must survive a dead SearXNG; remote must fall back to local; default timeout must not cap the chain."""
import asyncio

from acs import research, router
from acs.models import CrawlRequest, CrawlResult


def test_search_falls_back_when_searxng_down(monkeypatch):
    async def dead(*a, **k):
        raise RuntimeError("SearXNG not reachable")

    async def ddg(q, lang, n):
        return [{"title": "A", "url": "https://a.example/", "content": "", "engine": "duckduckgo", "score": 0},
                {"title": "A again", "url": "https://a.example", "content": "", "engine": "duckduckgo", "score": 0},
                {"title": "bad", "url": "javascript:x", "content": "", "engine": "duckduckgo", "score": 0}]
    monkeypatch.setattr(research.searxng, "search", dead)
    monkeypatch.setattr(research, "_duckduckgo", ddg)
    d = asyncio.run(research.search("q"))
    assert d["source"] == "duckduckgo" and [h["url"] for h in d["results"]] == ["https://a.example/"]
    assert d["errors"][0].startswith("searxng:")


def test_bing_link_unwrapped():
    import base64
    target = "https://example.org/page?x=1"
    wrapped = "https://www.bing.com/ck/a?!&&p=abc&u=a1" + base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")
    assert research._bing_url(wrapped) == target


def test_remote_falls_back_and_default_timeout_does_not_cap_chain(monkeypatch):
    seen = []

    async def fake(name, ok):
        async def f(req):
            seen.append(name)
            return CrawlResult(url=req.url, task=req.task, success=ok, layer=name,
                               html="<html><body>" + "real content " * 200 + "</body></html>" if ok else None,
                               error=None if ok else "down")
        return f
    monkeypatch.setattr(router.remote_layer, "fetch", asyncio.run(fake("remote", False)))
    monkeypatch.setitem(router.STEALTH_CHAINS, "auto", ["curl_cffi"])
    monkeypatch.setattr(router.LAYER_MODULES["curl_cffi"], "fetch", asyncio.run(fake("curl_cffi", True)))
    r = asyncio.run(router._layer_chain(CrawlRequest(url="https://x.example/", task="html", force_layer="remote")))
    assert seen == ["remote", "curl_cffi"] and r.success
    assert "timeout" not in CrawlRequest(url="https://x.example/").model_fields_set


def test_download_guards_and_vtt():
    from acs import download
    assert not asyncio.run(download.download("http://127.0.0.1:8900/x"))["success"]          # SSRF
    assert not asyncio.run(download.download("file:///etc/passwd"))["success"]
    assert "kind must be" in asyncio.run(download.download("https://example.com/", kind="exe"))["error"]
    vtt = "WEBVTT\nKind: captions\n\n00:00.000 --> 00:01.000\nhello <c>there</c>\n\n00:01.000 --> 00:02.000\nhello there\nnext line\n"
    assert download._vtt_to_text(vtt) == "hello there next line"


def test_firecrawl_cloud_only_after_self_hosted(monkeypatch):
    from acs.layers import firecrawl_layer as f
    monkeypatch.setattr(f, "FIRECRAWL_URL", "http://127.0.0.1:3003")
    monkeypatch.setattr(f, "CLOUD_KEY", "k")
    assert [t[0] for t in f._targets()] == ["firecrawl", "firecrawl_cloud"]
    monkeypatch.setattr(f, "CLOUD_KEY", "")
    assert [t[0] for t in f._targets()] == ["firecrawl"]


def test_fallback_drops_unrelated_hits(monkeypatch):
    async def dead(*a, **k):
        raise RuntimeError("down")

    async def junk(q, lang, n):
        return [{"title": "WhatsApp Web", "url": "https://web.whatsapp.com/", "content": "", "engine": "bing", "score": 0},
                {"title": "Camoufox docs", "url": "https://camoufox.com/", "content": "", "engine": "bing", "score": 0}]
    monkeypatch.setattr(research.searxng, "search", dead)
    monkeypatch.setattr(research, "_duckduckgo", dead)
    monkeypatch.setattr(research, "_bing", junk)
    d = asyncio.run(research.search("what is camoufox"))
    assert [h["url"] for h in d["results"]] == ["https://camoufox.com/"]


def test_bot_wall_moves_chrome_up(monkeypatch):
    seen = []
    wall = "<html><head><title>Just a moment...</title></head><body>cf-chl-bypass challenges.cloudflare.com</body></html>"

    def fake(name, html):
        async def f(req):
            seen.append(name)
            return CrawlResult(url=req.url, task=req.task, success=True, layer=name, html=html, status_code=200 if name == "chrome" else 403)
        return f
    monkeypatch.setattr(router.limits, "light_check", lambda: None)   # not about this PC's free RAM
    monkeypatch.setitem(router.STEALTH_CHAINS, "auto", ["curl_cffi", "playwright", "chrome"])
    monkeypatch.setattr(router.LAYER_MODULES["curl_cffi"], "fetch", fake("curl_cffi", wall))
    monkeypatch.setattr(router.LAYER_MODULES["playwright"], "fetch", fake("playwright", wall))
    monkeypatch.setattr(router.LAYER_MODULES["chrome"], "fetch",
                        fake("chrome", "<html><body>" + "real review text " * 300 + "</body></html>"))
    r = asyncio.run(router._layer_chain(CrawlRequest(url="https://wall.example/", task="html")))
    assert seen == ["curl_cffi", "chrome"] and r.success and r.layer == "chrome"


def test_transcript_picks_one_track():
    from acs.download import pick_track
    manual = {"en": [], "en-IN": []}
    assert pick_track(manual, {"en-orig": []}, "en-IN") == ("en-IN", False)
    assert pick_track(manual, {}, "en") == ("en", False)
    assert pick_track({"en-GB": []}, {"en": []}, "en") == ("en-GB", False)        # manual variant beats auto
    assert pick_track({}, {"hi-orig": [], "en": [], "fr": []}, "hi") == ("hi-orig", True)
    assert pick_track({}, {}, "en") == (None, None)


def test_ai_keys_call_providers_directly_else_gateway(monkeypatch):
    import importlib
    from acs import config
    for k in ("GROQ_API_KEY", "GEMINI_API_KEY", "GROQ_GATEWAY", "GEMINI_GATEWAY", "ACS_AI_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    c = importlib.reload(config)
    assert "127.0.0.1:8795" in c.GROQ_BASE and "127.0.0.1:8795" in c.GEMINI_BASE and c.GEMINI_HEADERS == {}
    monkeypatch.setenv("GROQ_API_KEY", "gk")
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    c = importlib.reload(config)
    assert c.GROQ_BASE == "https://api.groq.com/openai/v1" and c.GROQ_HEADERS == {"Authorization": "Bearer gk"}
    assert c.GEMINI_BASE.startswith("https://generativelanguage.googleapis.com") and c.GEMINI_HEADERS == {"x-goog-api-key": "mk"}
    monkeypatch.delenv("GROQ_API_KEY")
    monkeypatch.delenv("GEMINI_API_KEY")
    importlib.reload(config)


def test_youtube_panel_transcript_parsing():
    from acs.download import parse_panel
    new = ('<transcript-segment-view-model><div class="ytwTranscriptSegmentViewModelTimestamp">0:02</div>'
           '<div class="ytwTranscriptSegmentViewModelTimestampA11yLabel">2 seconds</div>'
           '<span role="text">Hello there.</span></transcript-segment-view-model>')
    old = ('<ytd-transcript-segment-renderer><div class="segment-timestamp">0:06</div>'
           '<yt-formatted-string class="segment-text style-scope">Hello there.</yt-formatted-string>'
           '</ytd-transcript-segment-renderer>')
    # repeated words stay: a transcript must not be de-duplicated
    assert parse_panel(f"<html><body>{new}{old}</body></html>") == [("0:02", "Hello there."), ("0:06", "Hello there.")]


def test_throttled_captions_fall_back_to_panel(monkeypatch):
    from acs import download
    tried = []

    def throttled(*a):
        err = download.RateLimited("429")
        err.meta = {"title": "T", "uploader": "Chan", "duration_s": 99, "auto_generated": True}
        raise err

    async def panel(url, anonymous=False):
        tried.append(anonymous)
        return {"success": True, "transcript": "from panel", "title": None}

    monkeypatch.setattr(download, "_ytdlp", throttled)
    monkeypatch.setattr(download, "_panel_transcript", panel)
    monkeypatch.setattr(download, "_video_meta", lambda url, lang: {"title": "T2", "uploader": "Chan", "auto_generated": False})
    monkeypatch.setattr(download, "_throttled_until", 0.0)
    monkeypatch.delenv("ACS_PUBLIC", raising=False)
    url = "https://www.youtube.com/watch?v=x"
    r = asyncio.run(download.download(url, kind="transcript"))
    # this PC: Chrome first, and the details yt-dlp learned are kept (the panel has none of them)
    assert r["transcript"] == "from panel" and tried == [False]
    assert (r["title"], r["uploader"], r["duration_s"], r["auto_generated"]) == ("T", "Chan", 99, True)
    # while throttled, the next video does not touch the caption endpoint at all, but still gets its details
    monkeypatch.setattr(download, "_ytdlp", lambda *a: {"success": False, "error": "caption endpoint was hit"})
    r = asyncio.run(download.download(url, kind="transcript"))
    assert r["transcript"] == "from panel" and r["uploader"] == "Chan" and r["auto_generated"] is False


def test_public_endpoint_reads_the_panel_anonymously_never_in_the_owners_chrome(monkeypatch):
    from acs import download
    tried = []

    def throttled(*a):
        raise download.RateLimited("429")

    async def panel(url, anonymous=False):
        tried.append(anonymous)
        return {"success": True, "transcript": "from panel"} if anonymous else {"success": False, "error": "chrome used"}

    monkeypatch.setattr(download, "_ytdlp", throttled)
    monkeypatch.setattr(download, "_panel_transcript", panel)
    monkeypatch.setattr(download, "_throttled_until", 0.0)
    monkeypatch.setenv("ACS_PUBLIC", "1")
    url = "https://www.youtube.com/watch?v=x"
    assert asyncio.run(download.download(url, kind="transcript"))["transcript"] == "from panel"
    assert tried == [True]
    # when even that fails the error says what happened and what to do, and nothing loops
    async def failing(url, anonymous=False):
        return {"success": False, "error": "no transcript panel"}
    monkeypatch.setattr(download, "_panel_transcript", failing)
    monkeypatch.setattr(download, "_throttled_until", 0.0)
    r = asyncio.run(download.download(url, kind="transcript"))
    assert not r["success"] and "no transcript panel" in r["error"] and "Do not loop" in r["error"]


def test_video_search_returns_video_details_and_falls_back(monkeypatch):
    from acs import research
    monkeypatch.setattr(research, "_ytsearch", lambda q, n: [
        {"id": "abc", "url": "https://www.youtube.com/watch?v=abc", "title": "Talk", "channel": "Chan", "duration": 3725, "view_count": 1200},
        {"id": "def", "title": "Short", "uploader": "Other", "duration": 65}])
    d = asyncio.run(research.video_search("talk", max_results=5))
    assert d["source"] == "youtube" and d["total"] == 2
    assert d["results"][0]["channel"] == "Chan" and d["results"][0]["content"] == "Chan | 1:02:05 | 1,200 views"
    assert d["results"][1]["url"] == "https://www.youtube.com/watch?v=def" and d["results"][1]["content"] == "Other | 1:05"

    def broken(q, n):
        raise RuntimeError("blocked")

    async def web(query, **kw):
        return {"source": "searxng", "errors": [], "results": [
            {"title": "A", "url": "https://www.youtube.com/watch?v=1", "content": ""},
            {"title": "B", "url": "https://example.com/watch", "content": ""},
            {"title": "C", "url": "https://www.youtube.com/@chan", "content": ""}]}

    monkeypatch.setattr(research, "_ytsearch", broken)
    monkeypatch.setattr(research, "search", web)
    d = asyncio.run(research.video_search("talk"))
    assert [h["title"] for h in d["results"]] == ["A"] and "blocked" in d["errors"][0] and "note" in d


def test_visible_text_keeps_diagram_labels_but_not_icons():
    from acs.utils.detect import visible_lines
    page = ('<p>Intro</p><svg viewBox="0 0 8 8"><path d="M0 0"/></svg>'
            '<script>var icon = "<svg><text>LEAK</text></svg>";</script>'
            '<svg><g><text x="1"><tspan>Prompt Engineering</tspan></text><text>RAGs</text></g></svg><p>Outro</p>')
    assert visible_lines(page).split("\n") == ["Intro", "Prompt Engineering", "RAGs", "Outro"]


def test_hard_sites_do_not_switch_a_working_layer_off(monkeypatch):
    """The bot-wall benchmark: three slow sites disabled Scrapling for every site, although it was answering."""
    async def fetch(req):
        if "slow" in req.url:
            raise asyncio.TimeoutError
        return CrawlResult(url=req.url, task=req.task, success=True, layer="curl_cffi", status_code=200,
                           html="<html><body>" + "real text " * 300 + "</body></html>")
    monkeypatch.setitem(router.STEALTH_CHAINS, "auto", ["curl_cffi"])
    monkeypatch.setattr(router.LAYER_MODULES["curl_cffi"], "fetch", fetch)
    crawl = lambda u: asyncio.run(router._layer_chain(CrawlRequest(url=u, task="html")))
    router.reset_cooldowns()
    for name in ("slow1", "fine", "slow2", "slow3", "slow4", "slow5"):
        crawl(f"https://{name}.example/")
    assert "curl_cffi" not in router._global_timeout_until


def test_research_does_not_wait_for_pages_it_will_not_use(monkeypatch):
    delays = {"a": 0.05, "b": 0.01, "c": 30, "d": 30}

    async def search(q, **k):
        return {"results": [{"title": u, "url": u, "content": "snippet"} for u in delays],
                "source": "test", "errors": []}

    async def crawl(url, task, stealth, timeout):
        await asyncio.sleep(delays[url])
        return CrawlResult(url=url, task=task, success=True, layer="x", html="page " + url)
    monkeypatch.setattr(research, "search", search)
    monkeypatch.setattr(research, "_crawl", crawl)

    def run(**k):
        return asyncio.run(asyncio.wait_for(research.research("q", **k), 5))["results"]
    # the two best-ranked pages are in: nothing else is waited for, and the slower first hit is not skipped
    assert [(r["url"], r["crawled"]) for r in run(max_results=2)] == [("a", True), ("b", True)]
    # a slow page is given up on after soft_wait; its search snippet stays
    rows = run(max_results=3, soft_wait=0.2)
    assert [r["crawled"] for r in rows] == [True, True, False] and rows[2]["content"] == "snippet"
    assert "slow page" in rows[2]["error"]
    # no room left behind: the slow pages are waited for, so they cannot pile up
    monkeypatch.setattr(research, "_MAX_STRAGGLERS", 0)
    delays.update(c=0.3, d=0.3)
    assert [r["url"] for r in run(max_results=3, soft_wait=0.05)] == ["a", "b", "c"]


def test_cancel_while_the_browser_driver_starts_still_stops_it():
    from acs.layers._browser import started
    seen = []

    class Driver:
        async def __aenter__(self):
            await asyncio.sleep(0.2)
            seen.append("up")
            return self

        async def __aexit__(self, *a):
            seen.append("stopped")

    async def main():
        async def use():
            async with started(Driver()):
                seen.append("used")
        t = asyncio.ensure_future(use())
        await asyncio.sleep(0.05)
        t.cancel()
        await asyncio.sleep(0)
        t.cancel()                                  # a second cancel must not stop the clean-up
        await asyncio.gather(t, return_exceptions=True)
        assert t.cancelled() and seen == []         # the caller does not wait for the start-up
        await asyncio.sleep(0.3)
    asyncio.run(main())
    assert seen == ["up", "stopped"]
