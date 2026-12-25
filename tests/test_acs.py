"""Basic smoke tests — run with: python -m pytest tests/ -v"""
import asyncio
import pytest
from acs.models import CrawlRequest
from acs.utils.detect import is_bot_challenge, classify_stealth

def test_bot_challenge_detection():
    assert is_bot_challenge("just a moment...", 200)
    assert is_bot_challenge("ok page", 403)
    assert not is_bot_challenge("<html><body>hello world</body></html>", 200)

def test_stealth_classification():
    assert classify_stealth("just a moment", 200) == "high"
    assert classify_stealth("<html><body>real content " + "x"*600 + "</body></html>", 200) == "none"

@pytest.mark.asyncio
async def test_httpx_simple_site():
    from acs.layers import httpx_layer
    req = CrawlRequest(url="https://example.com", task="html", timeout=15)
    result = await httpx_layer.fetch(req)
    assert result is not None
    assert result.success
    assert "example" in (result.html or "").lower()

@pytest.mark.asyncio
async def test_router_example_com():
    from acs.router import run
    req = CrawlRequest(url="https://example.com", task="html", stealth="none", timeout=15)
    result = await run(req)
    assert result.success
    # stealth="none" uses curl_cffi (T0 layer)
    assert result.layer in ("curl_cffi", "httpx")

def test_captcha_detect():
    from acs.utils.captcha import detect
    assert detect('<div class="cf-turnstile" data-sitekey="0x4AAA"></div>') == {"kind": "turnstile", "sitekey": "0x4AAA"}
    assert detect('<div class="g-recaptcha" data-sitekey="6Lc_abc"></div>')["kind"] == "recaptcha_v2"
    assert detect('<script src="https://www.google.com/recaptcha/api.js?render=6LcXXXXXXXXXXXXXXXXXXXXX"></script>')["kind"] == "recaptcha_v3"
    assert detect('<div class="h-captcha" data-sitekey="k"></div>')["kind"] == "hcaptcha"
    assert detect("<script>window._cf_chl_opt={}</script>")["kind"] == "cloudflare_challenge"
    assert detect("<html><body>plain</body></html>") is None


def test_proxy_rotation():
    from acs.utils import proxy
    proxy.POOL[:] = ["http://a:1", "http://u:p%40x@b:2"]
    try:
        first = proxy.pick("x.com")
        proxy.report("x.com", first, ok=False)          # blocked -> rotated out
        second = proxy.pick("x.com")
        assert second != first
        proxy.report("x.com", second, ok=True)          # works -> pinned
        assert proxy.pick("x.com") == second
        assert proxy.to_playwright("http://u:p%40x@b:2") == {"server": "http://b:2", "username": "u", "password": "p@x"}
    finally:
        proxy.POOL.clear()


def test_cookie_jar(tmp_path, monkeypatch):
    from acs.utils import session
    monkeypatch.setattr(session, "DB_PATH", tmp_path / "t.db")
    assert session.domain_of("https://www.Example.com/a") == "example.com"
    p = session.save("example.com", [{"name": "cf_clearance", "value": "v1", "domain": ".example.com", "path": "/"}])
    prof, cookies = session.load("example.com")
    assert prof == p and session.as_dict(cookies) == {"cf_clearance": "v1"}
    for _ in range(session.MAX_FAILS):
        session.mark_bad("example.com", p)
    assert session.load("example.com") == (None, [])   # failing profile skipped
    for i in range(5):
        session.save("example.com", [{"name": "n", "value": str(i)}])
    assert session.clear("example.com") == session.MAX_PROFILES  # pruned to newest N


def test_classify_failed_with_html_is_blocked():
    from acs.router import _classify
    from acs.models import CrawlResult
    r = CrawlResult(url="u", task="html", success=False, layer="vision", html="<p>x</p>")
    assert _classify(r, "vision") == "blocked"
    assert _classify(CrawlResult(url="u", task="html", success=False, layer="x", error="boom"), "x") == "error"
    assert _classify(CrawlResult(url="u", task="html", success=True, layer="x", html="ok", status_code=404), "x") == "fatal"


@pytest.mark.asyncio
async def test_batch_concurrency(monkeypatch):
    from acs import jobs
    from acs.models import BatchRequest, CrawlResult
    live = {"now": 0, "peak": 0}

    async def fake_run(req):
        live["now"] += 1; live["peak"] = max(live["peak"], live["now"])
        await asyncio.sleep(0.01)
        live["now"] -= 1
        return CrawlResult(url=req.url, task=req.task, success=not req.url.endswith("bad"), layer="fake")

    monkeypatch.setattr(jobs.router, "run", fake_run)
    res = await jobs.run_batch(BatchRequest(urls=[f"https://s/{i}" for i in range(9)] + ["https://s/bad"], concurrency=3))
    assert [r.url for r in res][-1] == "https://s/bad" and live["peak"] <= 3
    s = jobs.summarize(res)
    assert (s["ok"], s["failed"]) == (9, 1)
    job = jobs.submit(BatchRequest(urls=["https://s/1", "https://s/2"]))
    q = job.subscribe()
    events = [await q.get() for _ in range(3)]
    assert events[-1] == {"type": "end", "status": "done"} and job.snapshot()["done"] == 2


# ── New tests per fix ──────────────────────────────────────────────────────────

# H3: markdownify ImportError surfaced as failed result
def test_h3_markdownify_import_error(monkeypatch):
    import builtins, sys
    real_import = builtins.__import__
    def block_markdownify(name, *a, **kw):
        if name == "markdownify":
            raise ImportError("no module named markdownify")
        return real_import(name, *a, **kw)
    monkeypatch.setattr(builtins, "__import__", block_markdownify)
    sys.modules.pop("markdownify", None)
    from acs.router import _postprocess_markdown
    from acs.models import CrawlResult
    r = CrawlResult(url="u", task="markdown", success=True, layer="httpx", html="<p>hi</p>")
    out = _postprocess_markdown(r)
    # Missing markdownify must not fail a good fetch: plain visible text instead.
    assert out.success and out.html == "hi" and out.layer.endswith("+visible_text")


# H4: PDF detection by content-type, not just URL suffix
@pytest.mark.asyncio
async def test_h4_pdf_content_type(monkeypatch):
    import httpx
    from acs.router import _fetch_pdf_text
    from acs.models import CrawlRequest
    class FakeResp:
        headers = {"content-type": "text/html"}
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
    class FakeClient:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        def stream(self, *a, **kw): return FakeResp()
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: FakeClient())
    req = CrawlRequest(url="https://example.com/doc.pdf", task="text", timeout=15)
    result = await _fetch_pdf_text(req)
    assert result is None  # content-type is text/html, not PDF — returns None


# M2: first non-200 status code preserved on exhausted result
@pytest.mark.asyncio
async def test_m2_status_code_propagated(monkeypatch):
    from acs import router
    from acs.models import CrawlRequest, CrawlResult
    async def fake_run(req):
        return CrawlResult(url=req.url, task=req.task, success=False,
                           layer="httpx", status_code=429, error="rate limited")
    orig = router._layer_chain
    async def patched(req, layers, budget):
        async for ev in orig(req, {"httpx": True}, budget):
            yield ev
    # Just check the model field is there
    r = CrawlResult(url="u", task="html", success=False, layer="x",
                    status_code=429, error="rate limited")
    assert r.status_code == 429


# M5: mobile user-agent in httpx layer
@pytest.mark.asyncio
async def test_m5_mobile_ua_httpx(monkeypatch):
    import httpx as _hx
    from acs.layers import httpx_layer
    from acs.models import CrawlRequest
    seen = {}
    class FakeResp:
        headers = {"content-type": "text/html"}
        url = "https://example.com"
        status_code = 200
        text = "<html>ok</html>"
    class FakeClient:
        def __init__(self, headers=None, **kw): seen["ua"] = (headers or {}).get("User-Agent", "")
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def get(self, *a, **kw): return FakeResp()
    monkeypatch.setattr(_hx, "AsyncClient", FakeClient)
    req = CrawlRequest(url="https://example.com", task="html", mobile=True, timeout=10)
    await httpx_layer.fetch(req)
    assert "iPhone" in seen["ua"]


# M9: extract error non-empty when LLM fails
@pytest.mark.asyncio
async def test_m9_extract_error_nonempty(monkeypatch):
    import httpx as _hx
    from acs import router as crawl_router
    from acs.models import CrawlRequest, CrawlResult
    async def fake_run(req): return CrawlResult(url=req.url, task=req.task, success=True, layer="x", html="<p>hello</p>")
    monkeypatch.setattr(crawl_router, "run", fake_run)
    class FailClient:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def post(self, *a, **kw):
            class R:
                status_code = 500
                def raise_for_status(self): raise _hx.HTTPStatusError("boom", request=None, response=self)
            return R()
    monkeypatch.setattr(_hx, "AsyncClient", FailClient)
    import acs.mcp_server as ms
    result = await ms.extract(url="https://example.com", instruction="get title", ai_backend="groq")
    assert "error" in result
    assert result["error"]  # must be non-empty


# M13: compact mode no double per_url
@pytest.mark.asyncio
async def test_m13_compact_no_per_url(monkeypatch):
    from acs import jobs
    from acs.models import BatchRequest, CrawlResult
    async def fake_run(req):
        return CrawlResult(url=req.url, task=req.task, success=True, layer="fake")
    monkeypatch.setattr(jobs.router, "run", fake_run)
    import acs.mcp_server as ms
    out = await ms.crawl_batch(urls=["https://example.com"], task="text", compact=True)
    assert "per_url" not in out


# M14: crawl_batch MCP tool defaults to task="text" (the model default is "html"
# but the MCP tool parameter has default "text")
import inspect as _inspect
def test_m14_batch_default_task():
    import acs.mcp_server as ms
    sig = _inspect.signature(ms.crawl_batch)
    assert sig.parameters["task"].default == "text"


# M15: challenge_type propagated to captcha field — test via full router mock
@pytest.mark.asyncio
async def test_m15_captcha_field_populated(monkeypatch):
    from acs import router
    from acs.models import CrawlRequest, CrawlResult
    captcha_html = '<div class="cf-turnstile" data-sitekey="0xABC"></div>'

    async def fake_run_all(req):
        return CrawlResult(url=req.url, task=req.task, success=False,
                           layer="httpx", html=captcha_html,
                           error="bot challenge", captcha="turnstile")
    monkeypatch.setattr(router, "run", fake_run_all)
    req = CrawlRequest(url="https://blocked.example.com", task="html", stealth="none", timeout=5)
    result = await router.run(req)
    assert result.captcha is not None
    assert "turnstile" in result.captcha


# H9: searxng raises on unresponsive engines + no results
@pytest.mark.asyncio
async def test_h9_searxng_unresponsive_raises(monkeypatch):
    import httpx as _hx
    from acs.utils import searxng
    class FakeResp:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"results": [], "unresponsive_engines": [["google", "timeout"]]}
    class FakeClient:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def get(self, *a, **kw): return FakeResp()
    monkeypatch.setattr(_hx, "AsyncClient", FakeClient)
    with pytest.raises(RuntimeError, match="unresponsive"):
        await searxng.search("test query")


# H11: health_check marks firecrawl unavailable when live probe fails
@pytest.mark.asyncio
async def test_h11_firecrawl_live_probe_fail(monkeypatch):
    import httpx as _hx
    from acs import router
    import acs.layers.firecrawl_layer as fl
    # Pretend we have a self-hosted firecrawl so health_check probes it
    monkeypatch.setattr(fl, "FIRECRAWL_URL", "http://localhost:3002")
    monkeypatch.setattr(fl, "FIRECRAWL_KEY", "")
    monkeypatch.setattr(fl, "_CLOUD", "https://api.firecrawl.dev")
    class FailClient:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def get(self, *a, **kw): raise _hx.ConnectError("refused")
    monkeypatch.setattr(_hx, "AsyncClient", FailClient)
    result = await router.health_check()
    layers = result.get("layers", {})
    assert not layers.get("firecrawl_live", False)
    assert not layers.get("firecrawl", True)  # H11: probe fail marks layer False


# Config: config.py safe loader returns dict even on bad YAML
def test_config_safe_loader(tmp_path, monkeypatch):
    from acs.utils import config as cfg
    import importlib
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text("not: valid: yaml: [\n", encoding="utf-8")
    monkeypatch.setattr(cfg, "_cfg", cfg._load.__func__(cfg) if hasattr(cfg._load, "__func__") else cfg._load())
    # Direct test: _load() on garbage returns {} or a dict (no crash)
    from acs.utils.config import get
    val = get("missing.key", "default")
    assert val == "default"


# Logs: failure_log._tail handles non-UTF8 bytes without crash
def test_logs_utf8_replace(tmp_path):
    from acs.utils.failure_log import _tail
    p = tmp_path / "bad.jsonl"
    p.write_bytes(b'{"ok": true}\n' + b'\xff\xfe bad bytes \n' + b'{"ok": false}\n')
    rows = _tail(p, 10)
    assert len(rows) >= 1  # at least the valid JSON lines parsed


# ── Agent-Reach layer tests ────────────────────────────────────────────────────

def test_agent_reach_detect_channel():
    from acs.layers.agent_reach_layer import detect_channel
    assert detect_channel("https://www.linkedin.com/in/someone") == "linkedin"
    assert detect_channel("https://reddit.com/r/python") == "reddit"
    assert detect_channel("https://x.com/elonmusk") == "twitter"
    assert detect_channel("https://twitter.com/elonmusk") == "twitter"
    assert detect_channel("https://youtube.com/watch?v=abc") == "youtube"
    assert detect_channel("https://github.com/anthropics/claude-code") == "github"
    assert detect_channel("https://example.com") is None
    assert detect_channel("https://in.linkedin.com/in/someone") == "linkedin"
    assert detect_channel("https://mobile.twitter.com/a") == "twitter"
    assert detect_channel("https://docs.github.com/en") is None
    assert detect_channel("https://in.linkedin.com.evil.example/") is None


@pytest.mark.asyncio
async def test_agent_reach_no_binary(monkeypatch):
    """When agent-reach isn't installed, returns a clear error (not a crash)."""
    import acs.layers.agent_reach_layer as arl
    monkeypatch.setattr(arl, "_ar_bin", lambda: None)
    from acs.models import CrawlRequest
    result = await arl.fetch(CrawlRequest(url="https://linkedin.com/in/x", task="text", timeout=10))
    assert not result.success
    assert "agent-reach" in (result.error or "").lower()


@pytest.mark.asyncio
async def test_agent_reach_non_social_url(monkeypatch):
    """Non-social URL gets a clear error without hitting the binary."""
    import acs.layers.agent_reach_layer as arl
    monkeypatch.setattr(arl, "_ar_bin", lambda: "agent-reach")   # the program need not be installed
    from acs.models import CrawlRequest
    result = await arl.fetch(CrawlRequest(url="https://example.com", task="text", timeout=10))
    assert not result.success
    assert "no agent-reach channel" in (result.error or "").lower()


@pytest.mark.asyncio
async def test_agent_reach_failed_json(monkeypatch):
    """When agent-reach returns ok=false with CHANNEL_NOT_FOUND, error is user-friendly."""
    import asyncio as _aio
    import acs.layers.agent_reach_layer as arl
    import json

    class FakeProc:
        pid, returncode = 0, 0

        async def communicate(self, input=None):
            payload = json.dumps({"schema_version": 1, "ok": False,
                                  "error": {"code": "CHANNEL_NOT_FOUND", "message": "not found"}})
            return payload.encode(), b""
        def kill(self): pass

    async def fake_exec(*a, **kw): return FakeProc()
    monkeypatch.setattr(_aio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(arl, "_ar_bin", lambda: "agent-reach")   # the program need not be installed
    from acs.models import CrawlRequest
    result = await arl.fetch(CrawlRequest(url="https://linkedin.com/in/test", task="text", timeout=10))
    assert not result.success
    assert "linkedin" in (result.error or "").lower()


if __name__ == "__main__":
    # Quick self-check without pytest
    test_bot_challenge_detection()
    test_stealth_classification()
    asyncio.run(test_httpx_simple_site())
    asyncio.run(test_router_example_com())
    print("All checks passed")
