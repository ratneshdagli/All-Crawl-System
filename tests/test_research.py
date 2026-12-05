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
    for k in ("GROQ_API_KEY", "GEMINI_API_KEY", "GROQ_GATEWAY", "GEMINI_GATEWAY"):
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


def test_throttled_captions_fall_back_to_panel_but_never_on_public(monkeypatch):
    from acs import download

    def throttled(*a):
        raise download.RateLimited("429")

    async def panel(url):
        return {"success": True, "transcript": "from panel"}

    monkeypatch.setattr(download, "_ytdlp", throttled)
    monkeypatch.setattr(download, "_panel_transcript", panel)
    monkeypatch.setattr(download, "_throttled_until", 0.0)
    url = "https://www.youtube.com/watch?v=x"
    assert asyncio.run(download.download(url, kind="transcript"))["transcript"] == "from panel"
    # while throttled, the next video does not touch the caption endpoint at all
    monkeypatch.setattr(download, "_ytdlp", lambda *a: {"success": False, "error": "caption endpoint was hit"})
    assert asyncio.run(download.download(url, kind="transcript"))["transcript"] == "from panel"
    monkeypatch.setattr(download, "_ytdlp", throttled)
    monkeypatch.setenv("ACS_PUBLIC", "1")
    assert not asyncio.run(download.download(url, kind="transcript"))["success"]
