"""The Engine: a raw Chrome DevTools Protocol driver over a WebSocket.

No Playwright, no Patchright, no Selenium. We launch real system Chrome in new-headless mode and
speak CDP by hand. The single most important property: **we never call `Runtime.enable`**. That one
command is the automation tell every modern gate (Cloudflare, DataDome) checks for — it broadcasts
executionContext/console events that a few lines of page JS can catch. We read the rendered page via
the DOM domain instead, inject the disguise via Page.addScriptToEvaluateOnNewDocument, drive input
via the Input domain, and emulate UA/timezone/locale/metrics via the Emulation domain.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import random
import re
import socket
import subprocess
import time
from dataclasses import dataclass
from typing import Optional

import httpx
import websockets

from .fingerprint import Fingerprint, generate
from . import stealth_js
from . import humanize

_CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expanduser(r"~\AppData\Local\Google\Chrome\Application\chrome.exe"),
    "/usr/bin/google-chrome", "/usr/bin/chromium-browser", "/usr/bin/chromium",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


def find_chrome() -> str:
    custom = os.environ.get("OWN_STACK_CHROME") or os.environ.get("ACS_CHROME_PATH")
    if custom and os.path.exists(custom):
        return custom
    for p in _CHROME_PATHS:
        if os.path.exists(p):
            return p
    raise FileNotFoundError("Chrome not found; set OWN_STACK_CHROME to the chrome binary path")


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port  # ponytail: tiny race between close and Chrome bind; acceptable for a launcher


def _parse_proxy(proxy: str) -> tuple[str, Optional[str], Optional[str]]:
    """Split a proxy into (server_for_chrome, username, password). Chrome's --proxy-server flag
    CANNOT carry credentials, so we strip them here and feed them to CDP Fetch auth instead.
    Accepts host:port, scheme://host:port, [scheme://]user:pass@host:port. Password may contain '@'
    (we split creds off the LAST '@') and ':' only splits the FIRST (user:pass)."""
    scheme, rest = ("", proxy)
    if "://" in rest:
        scheme, rest = rest.split("://", 1)
    user = pwd = None
    if "@" in rest:
        creds, rest = rest.rsplit("@", 1)
        user, _, pwd = creds.partition(":")
        pwd = pwd or None
    server = f"{scheme}://{rest}" if scheme else rest
    if server.startswith("socks5h://"):
        # Chrome's --proxy-server has no 'socks5h'; its 'socks5' already resolves DNS at the proxy
        # (no local DNS leak), so translate. curl (net.py) keeps socks5h for the same remote-DNS behavior.
        server = "socks5://" + server[len("socks5h://"):]
    return server, user, pwd


@dataclass
class Result:
    url: str
    final_url: str
    status: Optional[int]
    html: str
    ok: bool
    layer: str = "own_engine"
    screenshot_b64: Optional[str] = None
    error: Optional[str] = None
    blocked: bool = False   # refused by the SSRF guard (private/local host or bad scheme), NOT a bot wall
    ms: int = 0


class Engine:
    """One Chrome process, driven over raw CDP. Use as an async context manager."""

    def __init__(self, fingerprint: Optional[Fingerprint] = None, proxy: Optional[str] = None,
                 headless: bool = True, profile_dir: Optional[str] = None, noise: bool = False,
                 hidden: bool = False, cookies: Optional[list] = None, guard=None,
                 traces: Optional[str] = None):
        self.fp = fingerprint or generate()
        self._mouse: Optional[tuple] = None     # last pointer position, for continuous human motion
        # Replay mode: path to a captured real-trace library (file or dir). Default: the package's own
        # traces/ dir -- replay turns on automatically once it holds captures, else the parametric model
        # runs (load_traces returns [] for an empty/missing dir). Pass traces="" to force parametric.
        self._traces = traces if traces is not None else os.path.join(os.path.dirname(__file__), "traces")
        self._trace_lib: Optional[list] = None  # loaded lazily on first move
        self.proxy = proxy
        # Cookies (CDP format) to inject before navigation -- e.g. a saved cf_clearance so a repeat
        # visit skips the Cloudflare challenge. Empty by default: the Engine stays stateless.
        self.cookies = cookies or []
        self._proxy_server, self._proxy_user, self._proxy_pass = (
            _parse_proxy(proxy) if proxy else (None, None, None))
        self.headless = headless
        # hidden: launch a REAL (non-headless) Chrome but park its window far off-screen, so it never
        # appears on the owner's monitors (owner's rule: windows allowed if they don't cover the screen
        # or steal the work). A genuine headful browser has none of the headless tells new-headless
        # still leaks, so CreepJS "headless" drops to ~0. Overrides headless.
        # ponytail: off-screen, NOT minimized — Windows suspends a minimized window's renderer even
        # with the anti-throttle flags, which hangs page loads. Off-screen keeps the renderer live.
        self.hidden = hidden
        self.noise = noise   # opt-in canvas/WebGL/audio spoofing (see stealth_js); default off
        self.profile_dir = profile_dir or os.path.join(
            os.environ.get("TEMP", "/tmp"), f"own_stack_{os.getpid()}_{random.randint(0, 1<<20)}")
        self.proc: Optional[subprocess.Popen] = None
        self.ws = None
        self._id = 0
        self._fetch_id = 10_000_000   # disjoint id range for fire-and-forget Fetch continues
        self._pending: dict[int, asyncio.Future] = {}
        self._events: asyncio.Queue = asyncio.Queue()
        self._reader_task: Optional[asyncio.Task] = None
        self.session_id: Optional[str] = None
        self.target_id: Optional[str] = None
        # Optional injected SSRF guard: async guard(url) -> str | None (a reason means refuse). When
        # set, EVERY request is paused via CDP Fetch and checked, so none reaches a private/local host.
        # own_stack never imports a guard -- it stays decoupled; ACS injects netguard.private_host_reason.
        self.guard = guard
        self._guard_block_reason: Optional[str] = None   # set if the MAIN document itself was refused
        self._main_frame_id: Optional[str] = None

    # --- launch / connect -------------------------------------------------------------------------
    def _flags(self, port: int) -> list[str]:
        f = [
            f"--remote-debugging-port={port}",
            f"--user-data-dir={self.profile_dir}",
            "--no-first-run", "--no-default-browser-check", "--no-service-autorun",
            "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding", "--disable-features=Translate,AcceptCHFrame",
            "--disable-blink-features=AutomationControlled",   # drops navigator.webdriver at source
            # Set the UA at the browser level so EVERY context inherits it natively — including Web
            # Workers, which CDP Emulation.setUserAgentOverride does not reliably reach, leaving a
            # "HeadlessChrome" worker UA (CreepJS hasHeadlessWorkerUA). No JS override = no tamper tell.
            f"--user-agent={self.fp.user_agent}",
            "--password-store=basic", "--use-mock-keychain",
            "--mute-audio",   # standing rule: work windows never make sound on the owner's machine
            # WebRTC real-IP leak behind a proxy (shifter bench fix):
            "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            f"--lang={self.fp.locale}",
            f"--window-size={self.fp.viewport_w},{self.fp.viewport_h}",
        ]
        if self.hidden:
            # Headful but hidden: real browser, window parked far off-screen so it never lands on a
            # monitor. The anti-throttle flags above keep an off-screen/occluded window rendering at
            # full speed. (Not minimized: a minimized window's renderer is suspended and page loads
            # hang, flags notwithstanding.)
            f.append("--window-position=-32000,-32000")
        elif self.headless:
            f.append("--headless=new")   # new headless ~ headful; old headless is flagged
        if self._proxy_server:
            # Credentials (if any) are stripped here and supplied via CDP Fetch auth in _reader,
            # because --proxy-server cannot carry them. --force-webrtc-ip-handling-policy above then
            # seals the real-IP WebRTC leak: with a proxy set, non-proxied UDP (the direct path that
            # would bypass the proxy) is disabled, so WebRTC cannot reach out around it.
            f.append(f"--proxy-server={self._proxy_server}")
            # By default Chrome bypasses the proxy for loopback/localhost; <-loopback> removes that
            # implicit bypass so nothing (not even a page probing 127.0.0.1) escapes the proxy.
            f.append("--proxy-bypass-list=<-loopback>")
        f.append("about:blank")
        return f

    async def __aenter__(self):
        chrome = find_chrome()
        port = _free_port()
        self.proc = subprocess.Popen(
            [chrome, *self._flags(port)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            ws_url = await self._wait_ws(port)
            self.ws = await websockets.connect(ws_url, max_size=None, ping_interval=None)
            self._reader_task = asyncio.create_task(self._reader())
            await self._attach()
            await self._prepare()
            return self
        except BaseException:
            # Cancelled (ACS cancels on timeout) or failed before the context is usable: __aexit__
            # won't run, so the Chrome we just launched + its temp profile would leak. Clean up and
            # re-raise. __aexit__ is safe with partial state (ws/reader may be None).
            await self.__aexit__(None, None, None)
            raise

    async def _wait_ws(self, port: int, timeout: float = 20.0) -> str:
        deadline = time.monotonic() + timeout
        async with httpx.AsyncClient(timeout=2) as c:
            while time.monotonic() < deadline:
                try:
                    r = await c.get(f"http://127.0.0.1:{port}/json/version")
                    if r.status_code == 200:
                        return r.json()["webSocketDebuggerUrl"]
                except Exception:
                    pass
                await asyncio.sleep(0.2)
        raise TimeoutError("Chrome did not open its CDP port in time")

    async def _reader(self):
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                method = msg.get("method")
                # Authenticated-proxy handling: continue every paused request unmodified, and answer
                # the proxy's auth challenge. Fire-and-forget (no future) so we never await inside the
                # read loop (that would deadlock, since only this loop delivers responses).
                if method == "Fetch.requestPaused":
                    sid = msg.get("sessionId")   # the (possibly child) session this request belongs to
                    if self.guard is not None:
                        # Run the guard OFF the read loop: awaiting DNS here would stall every other CDP
                        # response. The request stays paused until the task continues or fails it.
                        asyncio.create_task(self._guard_request(msg["params"], sid))
                    else:
                        await self._raw_send("Fetch.continueRequest",
                                             {"requestId": msg["params"]["requestId"]}, sid=sid)
                    continue
                if method == "Fetch.authRequired":
                    await self._fetch_auth(msg["params"], msg.get("sessionId"))
                    continue
                if method == "Target.attachedToTarget" and self.guard is not None:
                    # A child target (out-of-process iframe or worker) auto-attached. Enable Fetch
                    # on ITS session, then release it: a cross-site iframe/worker is a SEPARATE CDP
                    # target the page session's Fetch does NOT cover, so without this it reaches the
                    # network unguarded. CDP runs per-session commands in order, so Fetch.enable lands
                    # before runIfWaitingForDebugger releases the child -- no unguarded first request.
                    csid = msg["params"]["sessionId"]
                    await self._raw_send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]}, sid=csid)
                    # Recurse: setAutoAttach on the page session reaches only DIRECT children, so a
                    # nested out-of-process iframe (A->B->C) would escape. Re-arm auto-attach on THIS
                    # child so its own children attach too -- before releasing it.
                    await self._raw_send("Target.setAutoAttach",
                                         {"autoAttach": True, "waitForDebuggerOnStart": True,
                                          "flatten": True}, sid=csid)
                    await self._raw_send("Runtime.runIfWaitingForDebugger", {}, sid=csid)
                    continue
                mid = msg.get("id")
                if mid is not None:
                    fut = self._pending.pop(mid, None)
                    if fut and not fut.done():
                        fut.set_result(msg)
                    # else: a fire-and-forget Fetch-continue response — drop it
                else:
                    await self._events.put(msg)
        except Exception:
            pass

    async def _raw_send(self, method: str, params: dict, sid: Optional[str] = None):
        """Send a command WITHOUT registering a future (id in a disjoint range). For use from inside
        _reader, where awaiting a real _send would deadlock. sid targets a specific (child) session;
        defaults to the main page session."""
        self._fetch_id += 1
        payload = {"id": self._fetch_id, "method": method, "params": params}
        sid = sid or self.session_id
        if sid:
            payload["sessionId"] = sid
        with contextlib.suppress(Exception):
            await self.ws.send(json.dumps(payload))

    async def _fetch_auth(self, params: dict, sid: Optional[str] = None):
        if params.get("authChallenge", {}).get("source") == "Proxy" and self._proxy_user is not None:
            resp = {"response": "ProvideCredentials",
                    "username": self._proxy_user, "password": self._proxy_pass or ""}
        else:
            resp = {"response": "Default"}   # server (non-proxy) auth: let the browser handle it
        await self._raw_send("Fetch.continueWithAuth",
                             {"requestId": params["requestId"], "authChallengeResponse": resp}, sid=sid)

    # --- request guard (SSRF / scheme) ------------------------------------------------------------
    @staticmethod
    def _scheme_ok(url: str) -> bool:
        return url.lower().startswith(("http://", "https://"))

    async def _request_reason(self, url: str) -> Optional[str]:
        """Reason to refuse this request, or None to allow. Non-http(s) is always refused; otherwise the
        injected guard decides. A guard that raises fails CLOSED (refuse) -- never leak on a guard bug."""
        if not self._scheme_ok(url):
            return "Blocked non-http(s) URL"
        if self.guard is None:
            return None
        try:
            return await self.guard(url)
        except Exception as e:
            return f"guard error (refused): {str(e)[:80]}"

    async def _guard_request(self, params: dict, sid: Optional[str] = None):
        """Fetch.requestPaused handler when a guard is set: allow or fail each request. Covered: the
        top page, its out-of-process iframes (incl. NESTED, via recursive auto-attach), dedicated
        workers, and every redirect hop (each re-pauses). Records the reason when the MAIN document is
        refused, so goto() reports ok=False with it.
        KNOWN RESIDUAL (page-tree CDP Fetch cannot reach these): SHARED workers (browser-scope, not a
        page child), POPUPS (window.open -> a new page target, not a child of this session), WebSocket
        handshakes, <script type=speculationrules> prefetch, and DNS rebinding between the guard's
        lookup and Chrome's. A COMPLETE SSRF boundary needs network-level
        enforcement (a guarding local proxy with pinned DNS) -- see DESIGN.md. This layer is
        defense-in-depth for http(s) requests, not the whole boundary."""
        rid = params.get("requestId")
        url = params.get("request", {}).get("url", "")
        reason = await self._request_reason(url)
        if reason:
            if (params.get("resourceType") == "Document"
                    and params.get("frameId") == self._main_frame_id):
                self._guard_block_reason = reason
            await self._raw_send("Fetch.failRequest",
                                 {"requestId": rid, "errorReason": "AccessDenied"}, sid=sid)
        else:
            await self._raw_send("Fetch.continueRequest", {"requestId": rid}, sid=sid)

    async def _send(self, method: str, params: dict | None = None,
                    session: bool = True, timeout: float = 30.0, sid: Optional[str] = None) -> dict:
        self._id += 1
        mid = self._id
        payload = {"id": mid, "method": method, "params": params or {}}
        if sid:
            payload["sessionId"] = sid
        elif session and self.session_id:
            payload["sessionId"] = self.session_id
        fut = asyncio.get_running_loop().create_future()
        self._pending[mid] = fut
        await self.ws.send(json.dumps(payload))
        msg = await asyncio.wait_for(fut, timeout=timeout)
        if "error" in msg:
            raise RuntimeError(f"CDP {method} failed: {msg['error']}")
        return msg.get("result", {})

    async def _attach(self):
        res = await self._send("Target.createTarget", {"url": "about:blank"}, session=False)
        self.target_id = res["targetId"]
        res = await self._send("Target.attachToTarget",
                               {"targetId": self.target_id, "flatten": True}, session=False)
        self.session_id = res["sessionId"]

    async def _prepare(self):
        """Everything that must be set up BEFORE navigation. Note: no Runtime.enable, ever."""
        fp = self.fp
        await self._send("Page.enable")
        await self._send("Network.enable")
        await self._send("Emulation.setUserAgentOverride", {
            "userAgent": fp.user_agent, "acceptLanguage": fp.accept_language,
            "platform": fp.platform, "userAgentMetadata": fp.client_hints()})
        with contextlib.suppress(Exception):
            await self._send("Emulation.setTimezoneOverride", {"timezoneId": fp.timezone})
        with contextlib.suppress(Exception):
            await self._send("Emulation.setLocaleOverride", {"locale": fp.locale})
        with contextlib.suppress(Exception):
            await self._send("Emulation.setDeviceMetricsOverride", {
                "width": fp.viewport_w, "height": fp.viewport_h,
                "deviceScaleFactor": fp.dpr, "mobile": False,
                "screenWidth": fp.screen_w, "screenHeight": fp.screen_h})
        disguise = stealth_js.build(fp, noise=self.noise)
        if disguise:   # default mode injects nothing (see stealth_js) — skip the empty registration
            await self._send("Page.addScriptToEvaluateOnNewDocument", {"source": disguise})
        if self.guard is not None or self._proxy_user is not None:
            # Fetch interception is CDP-side (invisible to page JS, unlike Runtime.enable), so it keeps
            # the clean stealth posture. With a guard, intercept EVERY request (patterns ["*"]) so each
            # one -- tab, iframe, worker, every redirect hop -- is checked before it leaves. For a bare
            # authenticated proxy (no guard), only the auth challenge is handled; requests pass through.
            enable: dict = {"handleAuthRequests": self._proxy_user is not None}
            if self.guard is not None:
                enable["patterns"] = [{"urlPattern": "*"}]
            await self._send("Fetch.enable", enable)
        if self.guard is not None:
            # Auto-attach child targets (out-of-process iframes, dedicated workers) so _reader enables
            # Fetch on each: the page session's Fetch does NOT cover a cross-site iframe/worker, which
            # is a separate CDP target. waitForDebuggerOnStart holds the child until we enable Fetch.
            # (Popups open as NEW page targets, not children of this session, so they are NOT covered
            # here -- see the residual list in _guard_request / DESIGN.md.)
            await self._send("Target.setAutoAttach",
                             {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True})
            # Downloads off. NO suppress: a guarded fetch must fail rather than silently keep downloads on.
            await self._send("Browser.setDownloadBehavior", {"behavior": "deny"}, session=False)
        if self.cookies:
            # Restore a prior session (Network is enabled above). setCookies is CDP-side, invisible to
            # page JS. One bad cookie would reject the whole array, so suppress and carry on: worst
            # case we simply face the challenge again.
            with contextlib.suppress(Exception):
                await self._send("Network.setCookies", {"cookies": self.cookies})

    # --- navigation -------------------------------------------------------------------------------
    async def goto(self, url: str, timeout: float = 30.0, behavior: bool = True,
                   settle: float = 1.5, screenshot: bool = False) -> Result:
        t0 = time.monotonic()
        if self.guard is not None and not self._scheme_ok(url):
            return Result(url=url, final_url=url, status=None, html="", ok=False,
                          error="Blocked non-http(s) URL", blocked=True, ms=0)
        self._guard_block_reason = None
        status: Optional[int] = None
        main_frame = None
        with contextlib.suppress(Exception):
            ft = await self._send("Page.getFrameTree")
            main_frame = ft["frameTree"]["frame"]["id"]
        self._main_frame_id = main_frame
        loaded = asyncio.get_running_loop().create_future()

        any_status = None
        refusal_status = None

        async def watch():
            nonlocal status, any_status, refusal_status
            while True:
                msg = await self._events.get()
                m = msg.get("method")
                p = msg.get("params", {})
                # LAST main-frame Document response wins, not the first: a Cloudflare/DataDome/Akamai
                # interstitial serves 403 first, then the real page loads 200 after the challenge
                # clears. Freezing on the first 403 made own report a block for a page it actually got.
                if m == "Network.responseReceived" and p.get("type") == "Document":
                    s = p.get("response", {}).get("status")
                    # 204 (No Content) / 304 / 3xx carry no body that replaces the page: a block page
                    # that then fires a JS redirect to a 204 must keep the block status, not inherit 204.
                    if s is None or s in (204, 304) or 300 <= s < 400:
                        continue
                    any_status = s   # fallback: a cross-origin redirect swaps the frame id, so the
                    if main_frame is not None and p.get("frameId") == main_frame:  # real doc isn't
                        status = s    # "main". Only the top frame sets status; an iframe cannot.
                        if s in (403, 429, 503):
                            # a MAIN-FRAME refusal we may later see "overturned" by a 2xx redirect.
                            # (An ad/widget iframe 403 must NOT arm the wall check on a clean page.)
                            refusal_status = s
                elif m == "Page.loadEventFired" and not loaded.done():
                    loaded.set_result(True)

        watcher = asyncio.create_task(watch())
        try:
            nav = await self._send("Page.navigate", {"url": url}, timeout=timeout)
            nav_error = nav.get("errorText")   # net::ERR_... => navigation failed, Chrome drew its
            with contextlib.suppress(asyncio.TimeoutError):   # own error page; never fabricate a 200.
                await asyncio.wait_for(loaded, timeout=timeout)
            await asyncio.sleep(settle)   # let late XHR/render settle
            if behavior:
                # bound it: a hung/unresponsive renderer must not let _humanize's many Input sends
                # (each _send has a 30s timeout) stall the fetch far past the caller's own timeout.
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(self._humanize(), 10)
                await asyncio.sleep(0.4)
            html = await self._await_challenge(await self._outer_html(), deadline=time.monotonic() + 12)
            final_url = await self._current_url()
            if self._guard_block_reason:
                # The MAIN document itself was refused by the guard (private/local host, bad scheme).
                # Report the reason, never a fabricated status.
                return Result(url=url, final_url=final_url or url, status=None, html="", ok=False,
                              error=self._guard_block_reason, blocked=True,
                              ms=int((time.monotonic() - t0) * 1000))
            shot = await self._screenshot() if screenshot else None
            eff = status if status is not None else any_status
            dead = bool(nav_error) or self._looks_dead(html)
            if dead:
                # A net-error page or a bot wall. Do not let it masquerade as success: drop a
                # fabricated/redirect 2xx to the real block status if one was seen, else to None.
                if eff is None or 200 <= eff < 400:
                    eff = status if (status and status >= 400) else None
            elif eff is None and html and len(html) > 2000:
                eff = 200   # a document loaded and rendered; its HTTP status event was never seen
            # A refusal (403/429/503) that then returns 2xx is only genuine if we weren't bounced to a
            # wall: still on the requested host+path, real text, no password field. Otherwise a 403
            # that script-redirects to a sign-in / "not in your region" page would read as success. The
            # legitimate case (a Cloudflare challenge clearing to the SAME page) keeps its path, so it
            # still passes. (Matches ACS da1cbdb.)
            if self._overturn_blocks(refusal_status, eff, dead, url, final_url, html):
                dead = True
                eff = refusal_status
            return Result(url=url, final_url=final_url, status=eff, html=html,
                          ok=(not dead) and bool(html) and (eff is None or eff < 400),
                          screenshot_b64=shot, ms=int((time.monotonic() - t0) * 1000))
        except Exception as e:
            return Result(url=url, final_url=url, status=status, html="", ok=False,
                          error=str(e)[:300], ms=int((time.monotonic() - t0) * 1000))
        finally:
            watcher.cancel()
            # asyncio.wait, not a bare await: don't swallow an outer cancel landing here (see __aexit__).
            with contextlib.suppress(Exception):
                await asyncio.wait([watcher])

    # Interstitial markers only (the block page itself), NOT the turnstile widget script — a page
    # that merely embeds a Turnstile widget is not a challenge (nowsecure.nl's pass page has one).
    _CF_MARKERS = ("just a moment", "_cf_chl_opt", "cf_chl_opt", "checking your browser")
    # Chrome's own net-error interstitial (dead proxy, DNS fail, refused, timeout). Its HTML is ~185 KB
    # and renders a loadEvent, so without this guard the len>2000 fallback fabricated status=200 and a
    # page whose expected text echoed in the error page (e.g. the hostname) scored as a false pass.
    _ERROR_PAGE = ("main-frame-error", "chrome-error://", "interstitial-wrapper")
    # Served-200 (or any-status) block/challenge pages: if these are present AND the visible text is
    # tiny, the "page" is a wall, not content — never report it as success whatever HTTP status games
    # happened (403->204 redirect, iframe 200 standing in for a blocked main frame).
    _BLOCK_MARKERS = ("captcha-delivery", "px-captcha", "perimeterx", "_pxhd", "errors.edgesuite",
                      "access denied", "access to this page has been denied", "attention required",
                      "you have been blocked", "request unsuccessful") + _CF_MARKERS

    @staticmethod
    def _visible_len(html: str) -> int:
        """Rough count of visible text (tags + script/style stripped)."""
        return len(re.sub(r"<[^>]+>", " ", re.sub(
            r"<(script|style)[^>]*>.*?</\1>", " ", html or "", flags=re.S | re.I)))

    @classmethod
    def _looks_dead(cls, html: str) -> bool:
        """True if the HTML is a Chrome net-error page or a bot wall (not real content). A page that
        looks dead must never be reported as a 2xx success, whatever status event was seen."""
        if not html:
            return True
        low = html.lower()
        if any(m in low for m in cls._ERROR_PAGE):
            return True
        return cls._visible_len(html) < 4000 and any(m in low for m in cls._BLOCK_MARKERS)

    _PW_FIELD = re.compile(r"""type\s*=\s*["']?\s*password""", re.I)

    @classmethod
    def _has_password(cls, html: str) -> bool:
        # Strip script/style first so inline CSS (input[type=password]{}) or JS (el.type="password")
        # don't read as a login field. A genuinely hidden login form can still match -- accepted: it
        # matches ACS's "no password field" rule and only matters once a refusal was overturned.
        stripped = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html or "", flags=re.S | re.I)
        return bool(cls._PW_FIELD.search(stripped))

    @staticmethod
    def _same_path(requested: str, final: str) -> bool:
        """True if final is on the same host+path as requested (scheme/www/query/fragment/trailing
        slash and percent-encoding ignored). Empty final (URL unreadable) gets the benefit of doubt."""
        if not final:
            return True
        from urllib.parse import urlparse, unquote
        a, b = urlparse(requested), urlparse(final)
        if (a.hostname or "").removeprefix("www.").lower() != (b.hostname or "").removeprefix("www.").lower():
            return False   # a redirect to a different host is not "the requested page"
        pa = unquote(a.path).rstrip("/") or "/"
        pb = unquote(b.path).rstrip("/") or "/"
        return pa == pb

    @classmethod
    def _redirected_to_wall(cls, requested: str, final: str, html: str) -> bool:
        """For a refusal later 'overturned' by a 2xx: True if that 2xx is actually a sign-in / region /
        redirect wall rather than the requested page -- off the requested host+path, OR a password
        field (login wall), OR no real text. Known gap: a same-path, text-rich, no-password "not in
        your region"/soft-consent page served at the requested URL is not distinguishable here and
        still passes -- these signals can't catch it."""
        if not cls._same_path(requested, final) or cls._has_password(html):
            return True
        # collapse whitespace so an indented empty shell (lots of tag-gap spaces) doesn't read as text
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(
            r"<(script|style)[^>]*>.*?</\1>", " ", html or "", flags=re.S | re.I))).strip()
        return len(text) < 120

    @classmethod
    def _overturn_blocks(cls, refusal_status, eff, dead: bool,
                         requested: str, final: str, html: str) -> bool:
        """goto()'s overturn gate as a pure, offline-testable predicate: a main-frame refusal that a
        later 2xx tried to overturn, where that 2xx is really a wall."""
        return bool(not dead and refusal_status and eff is not None and 200 <= eff < 400
                    and cls._redirected_to_wall(requested, final, html))

    async def _await_challenge(self, html: str, deadline: float) -> str:
        """A Cloudflare managed (non-interactive) challenge clears itself in a real browser in a few
        seconds. Re-read the DOM until the challenge markers are gone or we run out of time."""
        def is_challenge(h: str) -> bool:
            low = h.lower()
            return self._visible_len(h) < 4000 and any(m in low for m in self._CF_MARKERS)
        while is_challenge(html) and time.monotonic() < deadline:
            await asyncio.sleep(2.5)
            html = await self._outer_html()
        return html

    async def _outer_html(self) -> str:
        """Read the live, rendered DOM without touching the Runtime domain. Retry: the node id is
        invalidated if the page navigates mid-read (a challenge redirect), which showed up as empty
        pages with 'DOM.getOuterHTML failed' on mouser/opentable/seek."""
        for attempt in range(3):
            try:
                root = await self._send("DOM.getDocument", {"depth": 0})
                res = await self._send("DOM.getOuterHTML", {"nodeId": root["root"]["nodeId"]})
                return res.get("outerHTML", "")
            except Exception:
                if attempt == 2:
                    return ""
                await asyncio.sleep(0.7)   # let the navigation settle, then re-read from a fresh root

    async def _current_url(self) -> str:
        with contextlib.suppress(Exception):
            hist = await self._send("Page.getNavigationHistory")
            entries = hist.get("entries", [])
            idx = hist.get("currentIndex", -1)
            if 0 <= idx < len(entries):
                return entries[idx].get("url", "")
        return ""

    async def read_cookies(self) -> list:
        """Current browser cookies (CDP format), for persisting a cleared-challenge/login session.
        Reads via the Network domain -- no Runtime.enable, so no stealth cost."""
        with contextlib.suppress(Exception):
            res = await self._send("Network.getCookies")
            return res.get("cookies", [])
        return []

    async def _screenshot(self) -> Optional[str]:
        with contextlib.suppress(Exception):
            res = await self._send("Page.captureScreenshot", {"format": "jpeg", "quality": 70})
            return res.get("data")
        return None

    async def _humanize(self):
        """Human-shaped mouse paths + a few reading-paced wheel scrolls, via the Input domain.
        This is the behavioural signal nodriver lacks. The path comes from humanize.human_path: a reach
        whose velocity profile is integrated from a real human corpus (ballistic launch + long glide),
        arc-length-warped along a viewport-bounded curved Bezier, with overshoot-and-correct and jittered
        sampling dt -- the motion features behavioural gates (DataDome/Akamai/incolumitas) are documented
        to score. A local probe measured that CDP input
        yields real movementX/Y + isTrusted + one dense event per dispatch, so these reach the page as
        genuine pointer telemetry. Validated 2026-12-28 against the Castle.io-backed behavioural test at
        deviceandbrowserinfo.com: every hard automation signal is clean -- hasCDPMouseLeak=false,
        isAutomatedWithCDP=false, superHumanSpeed=false, isHeadlessChrome=false (see DESIGN.md).
        Caller (goto) bounds this with wait_for, so a hung renderer cannot stall the whole fetch."""
        w, h = self.fp.viewport_w, self.fp.viewport_h
        for _ in range(2):
            end = (random.uniform(w * .1, w * .9), random.uniform(h * .1, h * .9))
            await self.move_to(*end, target_w=random.uniform(16, 60))
        await self.scroll()

    async def scroll(self, *, plan: Optional[list] = None):
        """Human reading-scroll: small wheel-notch bursts with reading pauses (humanize.scroll_plan),
        dispatched at the current pointer via the Input domain -- not one giant wheel jump."""
        px, py = self._mouse or (self.fp.viewport_w / 2.0, self.fp.viewport_h / 2.0)
        xi, yi = int(round(px)), int(round(py))
        for (dy, dt) in (plan if plan is not None else humanize.scroll_plan()):
            if dy:
                with contextlib.suppress(Exception):
                    await self._send("Input.dispatchMouseEvent", {
                        "type": "mouseWheel", "x": xi, "y": yi, "deltaX": 0, "deltaY": dy})
            await asyncio.sleep(dt / 1000.0)

    async def move_to(self, x: float, y: float, *, target_w: float = 24.0):
        """Human mouse move to (x, y), tracking pointer state in self._mouse. Reuses the same
        humanize.human_path + round/clamp + absolute-deadline pacing the background motion uses, so a
        goal-directed move (to click a real element) carries the identical human signal."""
        w, h = self.fp.viewport_w, self.fp.viewport_h
        x = min(max(float(x), 0.0), w)
        y = min(max(float(y), 0.0), h)
        start = self._mouse or (random.uniform(0, w), random.uniform(0, h))
        if self._trace_lib is None and self._traces:     # load the replay library once
            try:
                self._trace_lib = humanize.load_traces(self._traces)
            except Exception:
                self._trace_lib = []
        loop = asyncio.get_running_loop()
        deadline = loop.time()
        for (px, py, dt) in humanize.human_path(start, (x, y), target_w=target_w, bound=(w, h),
                                                library=self._trace_lib or None):
            xi = min(max(int(round(px)), 0), w)
            yi = min(max(int(round(py)), 0), h)
            with contextlib.suppress(Exception):
                await self._send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": xi, "y": yi})
            deadline += dt / 1000.0               # absolute deadline: CDP round-trip doesn't inflate dt
            delay = deadline - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
        self._mouse = (x, y)

    async def click(self, x: float | None = None, y: float | None = None, *, target_w: float = 24.0):
        """Move to (x, y) if given, then a human left click at the current pointer: a short pre-press
        dwell, press, a human press-hold, release."""
        if x is not None and y is not None:
            await self.move_to(x, y, target_w=target_w)
        cx, cy = self._mouse or (0.0, 0.0)
        xi, yi = int(round(cx)), int(round(cy))
        await asyncio.sleep(random.uniform(0.03, 0.12))
        base = {"x": xi, "y": yi, "button": "left", "clickCount": 1}
        with contextlib.suppress(Exception):
            await self._send("Input.dispatchMouseEvent", {"type": "mousePressed", **base})
        await asyncio.sleep(random.uniform(0.04, 0.11))     # human press-hold duration
        with contextlib.suppress(Exception):
            await self._send("Input.dispatchMouseEvent", {"type": "mouseReleased", **base})

    async def type_text(self, text: str):
        """Type text with human keystroke dynamics (humanize.key_delays): a flight gap before each key
        and a key-hold dwell, longer after spaces/punctuation. Each char carries its real US-QWERTY
        key/code/keyCode (humanize.key_event) and holds Shift for uppercase and shifted symbols, so the
        keypress is never the empty-key+empty-code synthetic tell and '@'/'!' arrive with shiftKey set --
        what a real keyboard does, and what behavioural detectors (deviceandbrowserinfo/Castle:
        numSuspiciousKeyEvents, typeAtWithModifier) check. keyDown(text)+keyUp per char via Input."""
        for ch, (dwell, flight) in zip(text, humanize.key_delays(text)):
            if flight:
                await asyncio.sleep(flight / 1000.0)
            code, vk, shift = humanize.key_event(ch)
            meta = {"key": ch, "code": code, "windowsVirtualKeyCode": vk, "modifiers": 8 if shift else 0}
            with contextlib.suppress(Exception):
                await self._send("Input.dispatchKeyEvent", {"type": "keyDown", "text": ch, **meta})
            await asyncio.sleep(dwell / 1000.0)
            with contextlib.suppress(Exception):
                await self._send("Input.dispatchKeyEvent", {"type": "keyUp", **meta})

    async def eval_isolated(self, expression: str) -> object:
        """Run JS in an isolated world (its own context id) — WITHOUT Runtime.enable, so no leak.
        For self-tests that must read what page JS would see. Not used by the normal fetch path."""
        frame = await self._send("Page.getFrameTree")
        frame_id = frame["frameTree"]["frame"]["id"]
        iso = await self._send("Page.createIsolatedWorld",
                               {"frameId": frame_id, "worldName": "own_stack_probe"})
        ctx = iso["executionContextId"]
        res = await self._send("Runtime.evaluate", {
            "expression": expression, "contextId": ctx, "returnByValue": True})
        return res.get("result", {}).get("value")

    async def __aexit__(self, *exc):
        try:
            # Suppress only ordinary errors here, NOT CancelledError: an outer task.cancel() (e.g. a
            # caller's wait_for timeout) must propagate, not be swallowed -- swallowing it let crawl go
            # on to launch a retry. The finally below still guarantees the hard cleanup regardless.
            if self.target_id:
                with contextlib.suppress(Exception):
                    await self._send("Target.closeTarget", {"targetId": self.target_id}, session=False)
            if self._reader_task:
                self._reader_task.cancel()
                # asyncio.wait (not a bare await) so the reader's OWN CancelledError isn't raised here,
                # yet an OUTER cancel arriving during the wait still propagates (wait is cancelled) --
                # a bare `await` under suppress(CancelledError) would swallow that outer cancel.
                with contextlib.suppress(Exception):
                    await asyncio.wait([self._reader_task])
            if self.ws is not None:
                with contextlib.suppress(Exception):
                    await self.ws.close()
        finally:
            # HARD cleanup -- must run even if the graceful close above is cancelled. ACS cancels on
            # timeout; a skipped terminate/rmtree leaked a Chrome process + temp profile with Playwright.
            # terminate/wait/rmtree are synchronous, so a CancelledError here can't skip them.
            if self.proc:
                with contextlib.suppress(Exception):
                    self.proc.terminate()
                with contextlib.suppress(Exception):
                    self.proc.wait(timeout=5)
                with contextlib.suppress(Exception):
                    self.proc.kill()   # terminate didn't take within 5s
            with contextlib.suppress(Exception):
                import shutil
                shutil.rmtree(self.profile_dir, ignore_errors=True)


async def fetch(url: str, *, proxy: Optional[str] = None, geo: str = "US",
                seed: Optional[str] = None, behavior: bool = True, noise: bool = False,
                hidden: bool = False, screenshot: bool = False, timeout: float = 30.0,
                cookies: Optional[list] = None, save_host: Optional[str] = None,
                save_context: str = "", guard=None) -> Result:
    """One-shot: open Chrome, load the page under a coherent disguise, return the rendered HTML.

    cookies: CDP cookies to inject before navigation (session reuse). save_host/save_context: if set
    and the fetch succeeds, persist the resulting cookies for that (host, context) via the cookie jar.
    All default off, so the plain call (run.py / the own_engine ACS evaluates) stays stateless.
    guard: optional async guard(url) -> str|None applied to every request (SSRF / scheme); None = off."""
    from urllib.parse import urlparse
    fp = generate(seed=seed or urlparse(url).hostname, geo=geo)
    async with Engine(fingerprint=fp, proxy=proxy, noise=noise, hidden=hidden,
                      cookies=cookies, guard=guard) as eng:
        r = await eng.goto(url, timeout=timeout, behavior=behavior, screenshot=screenshot)
        if save_host and r.ok:
            from . import cookies as _ck
            _ck.save(save_host, await eng.read_cookies(), save_context)
        return r
