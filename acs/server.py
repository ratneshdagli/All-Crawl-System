"""ACS — All-Crawl-System. FastAPI REST server."""
import sys

if sys.platform == "win32":
    import asyncio as _asyncio
    _asyncio.set_event_loop_policy(_asyncio.WindowsProactorEventLoopPolicy())

import asyncio
import contextlib
import hmac
import httpx
import json
import logging
import os
import random
import time
from pathlib import Path

# ponytail: idle shutdown — kills the process after IDLE_MINUTES of no requests
IDLE_MINUTES = int(os.environ.get("ACS_IDLE_MINUTES", "0"))   # 0 = never; the ACS-Watchdog task would just restart it
_last_request: float = time.monotonic()
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from acs.models import (AgentRequest, BatchRequest, CrawlRequest, CrawlResult, ExtractRequest,
                        HealthResponse, SpiderRequest, ScheduleRequest,
                        SearchRequest, SearchResponse, SearchResult,
                        ResearchRequest)
from acs import agent, jobs, router as crawl_router, spider, scheduler
from acs.utils import failure_log as _oplog
from acs.utils import limits
from acs.utils import session

app = FastAPI(title="ACS — All-Crawl-System", version="2.2.0")
# C3: restrict CORS to localhost origins only (Tailscale bridge may need a token; see ACS_CORS_ORIGINS)
# /mcp uses allow_origins=["*"] so claude.ai / remote clients can connect
_CORS_ORIGINS = [o.strip() for o in os.environ.get(
    "ACS_CORS_ORIGINS",
    "http://localhost:8900,http://127.0.0.1:8900,http://localhost,http://127.0.0.1"
).split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=_CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])

# ── MCP over HTTP — runs on port 8901 (separate process, no middleware conflict)
# claude.ai connector URL: https://<tunnel>/mcp  (tunnel points to 8901)
_MCP_HTTP_OK = False  # actual status set by the sidecar process

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request as _Req

class _TouchMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: _Req, call_next):
        global _last_request
        _last_request = time.monotonic()
        return await call_next(request)

app.add_middleware(_TouchMiddleware)


# DNS rebinding: a web page can point its own domain at 127.0.0.1 and then call this API as "same origin". Only the names
# this server is really reached by are answered. ACS_ALLOWED_HOSTS adds more ("*" turns the check off); the second-PC
# worker is reached over the tailnet and has its token instead.
@app.middleware("http")
async def _known_hosts(request, call_next):
    extra = os.environ.get("ACS_ALLOWED_HOSTS", "")
    host = request.headers.get("host", "")
    name = host[:host.find("]") + 1] if host.startswith("[") else host.split(":")[0]
    if (os.environ.get("ACS_ROLE") != "worker" and extra != "*"
            and name.lower() not in {"127.0.0.1", "localhost", "[::1]", *(h.strip().lower() for h in extra.split(",") if h.strip())}):
        return JSONResponse({"detail": f"unknown host '{name}': ACS answers on 127.0.0.1 and localhost. "
                                       "To reach it by another name, add it to ACS_ALLOWED_HOSTS."}, 421)
    return await call_next(request)


# The second-PC worker is reachable over the tailnet: with ACS_WORKER_TOKEN set it answers only callers that send it
# (the main PC does). /health and /openapi.json stay open for PC Bridge's liveness check.
@app.middleware("http")
async def _worker_token(request, call_next):
    tok = os.environ.get("ACS_WORKER_TOKEN")
    if (tok and os.environ.get("ACS_ROLE") == "worker" and request.url.path not in ("/health", "/openapi.json")
            and not hmac.compare_digest(request.headers.get("x-acs-worker-token", ""), tok)):
        return JSONResponse({"detail": "this worker needs the x-acs-worker-token header (set ACS_WORKER_TOKEN on the main PC)"}, 401)
    return await call_next(request)


# Detailed REST log (logs/ops-server.jsonl). /mcp tool calls are logged by the tool wrapper, so here only errors.
@app.middleware("http")
async def _log_requests(request, call_next):
    t0, path = time.monotonic(), request.url.path
    try:
        response = await call_next(request)
    except Exception as e:
        _oplog.op("http", method=request.method, path=path, error=f"{type(e).__name__}: {e}")
        logging.getLogger("acs.http").error("%s %s crashed", request.method, path, exc_info=True)
        raise
    if response.status_code >= 400 or path not in ("/health", "/ext/status", "/mcp"):
        extra = {}
        if path == "/mcp" and response.status_code >= 400:     # which client, speaking which protocol?
            extra = {k: request.headers.get(k) for k in ("user-agent", "mcp-protocol-version", "mcp-method", "accept")}
        _oplog.op("http", method=request.method, path=path, status=response.status_code,
                  ms=int((time.monotonic() - t0) * 1000), **extra)
    return response

_oplog.op("start", process=_oplog.PROCESS, argv=sys.argv)


# One MCP endpoint for every local Claude session (http://127.0.0.1:8900/mcp), instead of each session
# starting its own ~50-110 MB `acs.mcp_server` process with its own caches and browsers.
# Localhost only, same trust as the REST API; the host/origin check blocks DNS-rebinding from web pages.
try:
    from acs.mcp_server import mcp as _mcp
except Exception:
    _mcp = None
_mcp_stack = contextlib.AsyncExitStack()
if _mcp is not None:
    from mcp.server.transport_security import TransportSecuritySettings
    # SSE, not one JSON blob: Claude Code drops a call whose first byte takes over 60 s (long crawls did).
    _mcp.settings.json_response = False
    _mcp.settings.stateless_http = True        # survives server restarts: no session ids to lose
    _mcp.settings.streamable_http_path = "/mcp"
    _mcp.settings.transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["127.0.0.1:8900", "localhost:8900"],
        allowed_origins=["http://127.0.0.1:8900", "http://localhost:8900"])
    _mcp_asgi = _mcp.streamable_http_app()


@app.on_event("startup")
async def _startup():
    if os.environ.get("ACS_ROLE") != "worker":   # the second-PC worker only crawls; schedules run here once
        scheduler.startup()
    # (No Chrome is started here any more: the cdp layer opens one only when it needs it, then closes it.)
    if _mcp is not None:
        await _mcp_stack.enter_async_context(_mcp.session_manager.run())
    if IDLE_MINUTES:
        asyncio.create_task(_idle_watcher())


async def _idle_watcher():
    while True:
        await asyncio.sleep(60)
        if time.monotonic() - _last_request > IDLE_MINUTES * 60:
            os.kill(os.getpid(), 9)


@app.on_event("shutdown")
async def _shutdown():
    if os.environ.get("ACS_ROLE") != "worker":
        scheduler.shutdown()
    await _mcp_stack.aclose()

_STATIC = Path(__file__).parent / "static"
if _STATIC.exists():
    app.mount("/app", StaticFiles(directory=_STATIC, html=True), name="static")


def _strip_allow_private(req):
    """C3: callers cannot grant themselves private-host access; that is opt-in at startup only."""
    if getattr(req, "allow_private", False):
        return req.model_copy(update={"allow_private": False})
    return req


_camofox = {"at": 0.0, "up": False}


async def _camofox_up() -> bool:
    """Is the Camofox service (or the python package) there? Looked at once per 15 s."""
    from acs.layers import camoufox_layer
    if camoufox_layer._HAS_PKG:
        return True
    if time.monotonic() - _camofox["at"] > 15:
        try:
            async with httpx.AsyncClient(timeout=1.5) as c:
                up = (await c.get(f"{camoufox_layer._LOCAL}/health")).status_code == 200
            # ponytail: /health is 200 even when the browser files are gone (seen: cache on an unplugged drive). On the
            # same Windows PC, also require the installed-version file; remote services are trusted as they answer.
            local = os.environ.get("LOCALAPPDATA")
            if up and local and "127.0.0.1" in camoufox_layer._LOCAL:
                up = (Path(local) / "camoufox" / "camoufox" / "Cache" / "version.json").exists()
            _camofox["up"] = up
        except Exception:
            _camofox["up"] = False
        _camofox["at"] = time.monotonic()
    return _camofox["up"]


@app.get("/load")
async def load() -> dict:
    """Cheap load reading for the other ACS PC (the health check is slow): is there room for a browser here, and
    which offloadable layers are installed. No secrets."""
    from acs import offload
    layers = [l for l in sorted(offload.OFFLOADABLE)
              if getattr(crawl_router.LAYER_MODULES.get(l), "_AVAILABLE", True) is not False]
    if "camoufox" in layers and not await _camofox_up():
        layers.remove("camoufox")
    return {**limits.snapshot(), "layers": layers, "role": os.environ.get("ACS_ROLE") or "main"}


@app.post("/crawl", response_model=CrawlResult)
async def crawl(req: CrawlRequest, request: Request) -> CrawlResult:
    # The other ACS PC sends browser work here: when this PC is at its peak, say so at once (503) instead of
    # queueing behind other browsers, so that PC can run the job itself.
    if request.headers.get("x-acs-offload") and (why := limits.pressure()):
        raise HTTPException(503, f"worker at its limit: {why}")
    # M6: catch totally malformed URLs before they hit the router
    try:
        import urllib.parse as _up
        _up.urlparse(req.url).hostname  # raises on http://[bad
    except Exception as exc:
        raise HTTPException(422, f"Malformed URL: {exc}")
    return await crawl_router.run(_strip_allow_private(req))


@app.post("/crawl/batch")
async def crawl_batch(batch: BatchRequest) -> dict:
    """Crawl many URLs in parallel (batch.concurrency, default 5) and wait for all."""
    results = await jobs.run_batch(_strip_allow_private(batch))
    return {**jobs.summarize(results), "results": [r.model_dump() for r in results]}


@app.post("/crawl/async")
async def crawl_async(batch: BatchRequest) -> dict:
    """Start a background job; poll GET /jobs/{id} or stream WS /jobs/{id}/stream."""
    job = jobs.submit(_strip_allow_private(batch))
    return {"job_id": job.id, "status": job.status, "total": job.total}


@app.get("/jobs/{job_id}")
async def job_status(job_id: str, include_results: bool = True) -> dict:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="unknown job")
    return job.snapshot(include_results)


@app.websocket("/jobs/{job_id}/stream")
async def job_stream(ws: WebSocket, job_id: str):
    await ws.accept()
    job = jobs.get(job_id)
    if not job:
        await ws.send_json({"type": "error", "error": "unknown job"})
        await ws.close()
        return
    # subscribe + snapshot together (no await between) so no result is missed or duplicated
    q = job.subscribe()
    backlog = list(job.results)
    finished = job.finished is not None
    try:
        for i, r in enumerate(backlog, 1):
            await ws.send_json({"type": "result", "done": i, "total": job.total, "result": r})
        if finished:
            await ws.send_json({"type": "end", "status": job.status})
        else:
            while True:
                event = await q.get()
                await ws.send_json(event)
                if event["type"] == "end":
                    break
        await ws.close()
    except WebSocketDisconnect:
        pass
    finally:
        job.unsubscribe(q)


# ── ACS Chrome extension (extension/): the user's real, logged-in Chrome ──
from fastapi import Header, Request
from acs.layers import chrome_layer as _chrome


@app.websocket("/ext")
async def ext_socket(ws: WebSocket, token: str = ""):
    # Only an extension holding the token from extension/acs_token.js; web pages cannot fake this Origin.
    if not ws.headers.get("origin", "").startswith("chrome-extension://") or not _chrome.token_ok(token):
        await ws.close(code=1008)
        return
    await ws.accept()
    try:
        await _chrome.bridge.serve(ws)
    except WebSocketDisconnect:
        pass


def _ext_auth(given: str):
    if not _chrome.token_ok(given):
        raise HTTPException(403, "bad or missing x-acs-token")


@app.get("/ext/status")
async def ext_status(x_acs_token: str = Header("")) -> dict:
    _ext_auth(x_acs_token)
    return {"connected": _chrome.bridge.ws is not None, "version": _chrome.bridge.version}


@contextlib.asynccontextmanager
async def _watching(request: Request):
    """Tell the bridge when the HTTP caller has hung up, so it sends nothing for them.
    request.is_disconnected() never says so behind our middlewares, hence a task waiting on the socket."""
    watcher = asyncio.create_task(request.receive())   # the body is read; only the disconnect is left
    token = _chrome.caller_gone.set(watcher.done)
    try:
        yield
    finally:
        _chrome.caller_gone.reset(token)
        watcher.cancel()


@app.post("/ext/fetch")
async def ext_fetch(body: dict, request: Request, x_acs_token: str = Header("")) -> dict:
    _ext_auth(x_acs_token)
    timeout = min(max(int(body.get("timeout", 30)), 5), 120)
    async with _watching(request):
        try:
            actions = body.get("actions") or []
            return await _chrome.bridge.call("fetch", timeout + 10 + 12 * len(actions) + 15 * bool(body.get("scroll")) + 20 * bool(body.get("shot")),
                                             url=str(body.get("url", "")), wait_ms=int(body.get("wait_ms", 2000)),
                                             timeout=timeout, scroll=bool(body.get("scroll")), actions=actions[:15],
                                             shot=str(body.get("shot") or ""))
        except (ConnectionError, asyncio.TimeoutError) as e:
            return {"ok": False, "error": str(e) or "timed out"}


# Every Google question goes through this endpoint: starts are spaced a little so they never go out in one burst.
_google_lock = asyncio.Lock()
_google_next = 0.0
_google_stop_until = 0.0


async def _google_paced(ask) -> dict:
    """Questions run side by side, their starts a random ACS_GOOGLE_GAP_S/2 to ACS_GOOGLE_GAP_S apart.
    After Google's unusual-traffic page: a 30 minute stop."""
    global _google_next, _google_stop_until
    async with _google_lock:                        # only the start waits its turn, not the whole question
        await asyncio.sleep(max(0.0, _google_next - time.monotonic()))
        left = _google_stop_until - time.monotonic()
        if left > 0:
            return {"ok": False, "error": f"Google asked for a human check, so questions are stopped for "
                                          f"{left / 60:.0f} more minutes. Use research(query, mode='answer') or search(query) instead."}
        gap = float(os.environ.get("ACS_GOOGLE_GAP_S", "5"))
        _google_next = time.monotonic() + random.uniform(gap / 2, gap)
    r = await ask()
    if r.get("blocked"):
        _google_stop_until = time.monotonic() + 1800
    return r


@app.post("/ext/ask_google")
async def ext_ask_google(body: dict, request: Request, x_acs_token: str = Header("")) -> dict:
    """Ask Google AI Mode in a new tab of the user's Chrome (typed with real input). Token-only, never public."""
    _ext_auth(x_acs_token)
    timeout = min(max(int(body.get("timeout", 90)), 20), 180)
    async with _watching(request):
        try:
            return await _google_paced(lambda: _chrome.bridge.call(
                "ask_google", timeout + 40, query=str(body.get("query", "")), timeout=timeout))
        except (ConnectionError, asyncio.TimeoutError) as e:
            return {"ok": False, "error": str(e) or "timed out"}


@app.post("/ext/reload")
async def ext_reload(x_acs_token: str = Header("")) -> dict:
    """Make the extension reload its files from disk after an update. Token-only."""
    _ext_auth(x_acs_token)
    try:
        return await _chrome.bridge.call("reload", 5)
    except (ConnectionError, asyncio.TimeoutError) as e:
        return {"ok": False, "error": str(e) or "timed out"}


@app.post("/ext/cookies")
async def ext_cookies(body: dict, x_acs_token: str = Header("")) -> dict:
    """Cookies of one site from the user's Chrome (for logged-in downloads). Token-only, localhost-only."""
    _ext_auth(x_acs_token)
    try:
        return await _chrome.bridge.call("cookies", 15, domain=str(body.get("domain", "")))
    except (ConnectionError, asyncio.TimeoutError) as e:
        return {"ok": False, "error": str(e) or "timed out"}


@app.post("/ext/browser")
async def ext_browser(body: dict, request: Request, x_acs_token: str = Header("")) -> dict:
    """One browser-session command for the extension (tabs, snapshot, act, upload...). Token-only, local only.
    The guards (URL, upload paths, eval, public refusal) live in acs/browser.py, which builds these bodies."""
    _ext_auth(x_acs_token)
    if os.environ.get("ACS_PUBLIC") == "1":
        raise HTTPException(403, "browser control is not available on the public endpoint")
    wait = min(max(float(body.get("wait", 40)), 5), 400)
    if body.get("cmd") == "batch":   # steps go through acs/browser.py one by one, so every one is guarded
        raise HTTPException(400, "send steps one at a time through acs.browser: a raw batch would skip the guards")
    async with _watching(request):
        try:
            return await _chrome.bridge.call("browser", wait, cmd=str(body.get("cmd", "")), args=body.get("args") or {})
        except (ConnectionError, asyncio.TimeoutError) as e:
            return {"ok": False, "error": str(e) or "timed out waiting for the extension"}


@app.delete("/cookies/{domain}")
async def clear_cookies(domain: str) -> dict:
    try:
        return {"domain": domain, "deleted_profiles": session.clear(session.domain_of(domain))}
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.delete("/cache")
async def clear_cache(url: str | None = None) -> dict:
    """Clear page/neg cache. Pass ?url=<url> for one URL, omit to flush all."""
    if url:
        removed = 0
        crawl_router._raw_cache.clear()      # its keys are hashes: flush it all
        for cache in (crawl_router._page_cache, crawl_router._neg_cache):
            keys = [k for k, v in list(cache.items()) if (k[0] if isinstance(k, tuple) else getattr(v, "url", None)) == url]
            for k in keys:
                del cache[k]
                removed += 1
        return {"cleared": removed, "url": url}
    crawl_router._page_cache.clear()
    crawl_router._raw_cache.clear()
    crawl_router._neg_cache.clear()
    crawl_router.reset_cooldowns()
    return {"cleared": "all"}


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    h = await crawl_router.health_check()
    h.setdefault("features", {})["mcp_http"] = _MCP_HTTP_OK
    return HealthResponse(status="ok", **h)


@app.post("/agent")
async def run_agent(req: AgentRequest) -> StreamingResponse:
    """LLM-driven browser agent. Streams SSE events (data: JSON\\n\\n)."""
    req = _strip_allow_private(req)
    async def _stream():
        async for event in agent.run_stream(req):
            yield f"data: {json.dumps(event)}\n\n"
    return StreamingResponse(_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/extract")
async def extract(req: ExtractRequest) -> dict:
    """LLM-based structured extraction from a URL or raw HTML."""
    import httpx as _httpx
    html = req.html
    if not html and req.url:
        cr = await crawl_router.run(CrawlRequest(url=req.url, task="html"))
        if not cr.success or not cr.html:
            raise HTTPException(502, f"Crawl failed: {cr.error}")
        html = cr.html

    if not html:
        raise HTTPException(422, "Provide url or html")

    from acs.utils.detect import llm_text
    cleaned = llm_text(html)        # no menus/footers: the 12,000-char window goes to the page's own content
    from acs.research import extract_window
    truncated = extract_window(cleaned, req.instruction, 12000)
    schema = "Use this JSON schema:\n" + req.schema_json + "\n" if req.schema_json else ""
    prompt = (f"Extract from page text: {req.instruction}\n"
              f"{schema}"
              f"Return ONLY valid JSON.\n\nTEXT:\n{truncated}")

    model = req.ai_model

    from acs.config import GEMINI_BASE, GEMINI_HEADERS, GROQ_BASE, GROQ_HEADERS, GROQ_MODEL, need_model
    from acs.utils import claude_cli

    async def _call_llm(content_str: str):
        if req.ai_backend == "claude":
            return await claude_cli.ask(content_str, model=model), model or "claude"
        if req.ai_backend == "gemini":
            m = model or "gemini-2.0-flash"
            async with _httpx.AsyncClient(timeout=30) as c:
                r = await c.post(
                    f"{GEMINI_BASE}/models/{m}:generateContent", headers=GEMINI_HEADERS,
                    json={"contents": [{"parts": [{"text": content_str}]}],
                          "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}})
                r.raise_for_status()
                return r.json()["candidates"][0]["content"]["parts"][0]["text"], m
        else:
            base = GROQ_BASE if req.ai_backend == "groq" else req.lmstudio_url
            m = model or (GROQ_MODEL if req.ai_backend == "groq" else "local-model")
            auth = GROQ_HEADERS if req.ai_backend == "groq" else {"Authorization": "Bearer dummy"}
            need_model(m)
            async with _httpx.AsyncClient(timeout=30) as c:
                r = await c.post(f"{base}/chat/completions",
                                 headers=auth,
                                 json={"model": m, "messages": [{"role": "user", "content": content_str}], "temperature": 0})
                if r.status_code == 413:
                    half = content_str[:len(content_str)//2]
                    r2 = await c.post(f"{base}/chat/completions",
                                      headers=auth,
                                      json={"model": m, "messages": [{"role": "user", "content": half}], "temperature": 0})
                    r2.raise_for_status()
                    return r2.json()["choices"][0]["message"]["content"], m
                r.raise_for_status()
                return r.json()["choices"][0]["message"]["content"], m

    try:
        raw, model = await _call_llm(prompt)

        import re as _re
        raw = _re.sub(r"<think>.*?</think>", "", raw, flags=_re.S).strip()
        if raw.startswith("```"):
            parts = raw.split("```")
            raw = parts[1][4:].strip() if parts[1].startswith("json") else parts[1].strip()
        result = json.loads(raw)
    except Exception as e:
        raise HTTPException(502, f"LLM extraction failed: {e}")

    from acs.utils.quoted import unquoted
    unseen = await asyncio.to_thread(unquoted, result, html)
    return {"result": result, "url": req.url, "backend": req.ai_backend, "model": model,
            **({"not_on_page": unseen[:50]} if unseen else {})}


@app.post("/crawl/site")
async def crawl_site(req: SpiderRequest) -> StreamingResponse:
    """Recursive site spider. Streams SSE events (data: JSON\\n\\n)."""
    async def _stream():
        async for ev in spider.run_spider(
                req.url, req.depth, req.max_pages, req.stealth,
                req.include, req.exclude, req.follow_pagination):
            yield f"data: {json.dumps(ev)}\n\n"
    return StreamingResponse(_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/schedule")
async def create_schedule(req: ScheduleRequest) -> dict:
    """Create a recurring crawl schedule (cron expression)."""
    job_id = scheduler.add_schedule(
        {"url": req.url, "task": req.task, "stealth": req.stealth},
        req.cron, req.webhook_url)
    return {"job_id": job_id, "url": req.url, "cron": req.cron}


@app.get("/schedules")
async def list_schedules() -> dict:
    return {"schedules": scheduler.list_schedules()}


@app.delete("/schedules/{job_id}")
async def delete_schedule(job_id: str) -> dict:
    ok = scheduler.remove_schedule(job_id)
    if not ok:
        raise HTTPException(status_code=404, detail="schedule not found")
    return {"deleted": job_id}


@app.get("/sessions")
async def list_sessions() -> dict:
    """List all domains with saved cookie profiles."""
    return {"domains": session.list_domains()}


_status_cache: dict = {}
_status_cache_at: float = 0.0
_STATUS_TTL = 20.0  # seconds — health probe is slow (~2-3 s), cache it

@app.get("/status")
async def status() -> dict:
    """Live status for dashboards: active jobs, per-domain memory, layer health."""
    global _status_cache, _status_cache_at
    import time as _time
    now = _time.monotonic()
    if now - _status_cache_at > _STATUS_TTL:
        h = await crawl_router.health_check()
        _status_cache = [{"name": k, "up": v} for k, v in h["layers"].items()]
        _status_cache_at = now
    return {
        "jobs": jobs.list_all()[:100],
        "sites": crawl_router.domain_stats()[:100],
        "layers": _status_cache,
    }


@app.post("/cdp/start")
async def cdp_start() -> dict:
    """Start Chrome with --remote-debugging-port=9222 if not already running."""
    from acs.layers import cdp_layer
    already = await cdp_layer.is_connected()
    if already:
        return {"ok": True, "started": False, "message": "Chrome CDP already running"}
    ok = await cdp_layer.ensure_running()
    return {"ok": ok, "started": ok, "message": "Chrome started" if ok else "Chrome not found — set ACS_CHROME_PATH"}


@app.get("/cdp/screenshot")
async def cdp_screenshot() -> dict:
    """Return a JPEG screenshot of the current CDP browser tab as base64."""
    try:
        from playwright.async_api import async_playwright
        from acs.layers._browser import started
        import base64
        async with started(async_playwright()) as pw:
            browser = await pw.chromium.connect_over_cdp(
                "http://localhost:9222", timeout=5000)
            ctx = browser.contexts[0] if browser.contexts else None
            if not ctx or not ctx.pages:
                return {"ok": False, "error": "No open tabs in CDP browser"}
            page = ctx.pages[0]
            url = page.url
            buf = await page.screenshot(type="jpeg", quality=70)
            return {"ok": True, "url": url,
                    "screenshot_b64": base64.b64encode(buf).decode()}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@app.post("/cdp/navigate")
async def cdp_navigate(body: dict) -> dict:
    """Navigate the CDP browser to a URL (always opens a new page)."""
    import urllib.parse as _up
    url = body.get("url", "")
    if not url:
        raise HTTPException(422, "url required")
    # C3: reject non-http(s) schemes (file://, data:, etc.)
    _p = _up.urlparse(url)
    if _p.scheme not in ("http", "https"):
        raise HTTPException(422, f"Scheme '{_p.scheme}' not allowed; use http or https")
    try:
        from playwright.async_api import async_playwright
        from acs.layers._browser import started
        async with started(async_playwright()) as pw:
            browser = await pw.chromium.connect_over_cdp(
                "http://localhost:9222", timeout=5000)
            ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
            page = await ctx.new_page()   # C3: never hijack existing user tabs
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            return {"ok": True, "url": page.url, "title": await page.title()}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@app.post("/search", response_model=SearchResponse)
async def search(req: SearchRequest) -> SearchResponse:
    """Web search: SearXNG, falling back to DuckDuckGo then Bing."""
    from acs import research as _rs
    d = (await _rs.video_search(req.query, max_results=req.max_results) if req.kind == "video" else
         await _rs.search(req.query, language=req.language, max_results=req.max_results, engines=req.engines))
    if not d["results"]:
        raise HTTPException(503, "no search results: " + "; ".join(d["errors"]))
    return SearchResponse(query=req.query, results=[SearchResult(**r) for r in d["results"]],
                          total=d["total"])


@app.post("/research")
async def research(req: ResearchRequest) -> dict:
    """Search, crawl the top hits; mode="answer" adds a cited answer written from those pages."""
    from acs import research as _rs
    d = await _rs.research(req.query, language=req.language, max_results=req.max_results, task=req.task,
                           stealth=req.stealth, per_page_chars=req.per_page_chars, mode=req.mode)
    if not d["results"]:
        raise HTTPException(503, "no search results: " + "; ".join(d.get("search_errors", [])))
    return d


@app.post("/download")
async def download_ep(body: dict) -> dict:
    """{"url", "kind": auto|file|video|audio|transcript, "lang", "cookies_from_browser"} -> saved path or transcript."""
    from acs import download as _dl
    return await _dl.download(str(body.get("url", "")), kind=body.get("kind", "auto"),
                              lang=body.get("lang", "en"), cookies_from_browser=body.get("cookies_from_browser"))


@app.get("/failures")
async def get_failures(n: int = 100) -> dict:
    """Return the last N crawl failures with timestamps, URLs, errors."""
    from acs.utils.failure_log import recent_failures
    return {"failures": recent_failures(n), "count": n}


@app.get("/logs")
async def get_logs(n: int = 200) -> dict:
    """Return the last N crawl requests (all, success + failures)."""
    from acs.utils.failure_log import recent_requests
    return {"requests": recent_requests(n), "count": n}


@app.get("/stats")
async def get_stats() -> dict:
    """Aggregate success/failure rates and layer hit counts."""
    from acs.utils.failure_log import stats
    return stats()


@app.get("/")
async def root():
    if _STATIC.exists():
        return RedirectResponse("/app/")
    return {"service": "ACS — All-Crawl-System", "docs": "/docs"}




# Last, so every REST route above wins; only /mcp reaches the MCP app.
if _mcp is not None:
    from starlette.routing import Mount
    app.router.routes.append(Mount("/", app=_mcp_asgi))
