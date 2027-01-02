"""Shared Chromium page flow for the playwright and patchright layers.

Adds on top of a plain page load:
  - stable per-domain fingerprint (viewport, DPR, UA without "HeadlessChrome")
  - per-domain cookie jar reuse/persist (acs.utils.session)
  - proxy from req.proxy (router picks it from the pool)
  - Bezier mouse movement + wheel scrolling before reading the DOM
  - CAPTCHA token solve + inject when a solver key is configured
"""
import asyncio
import contextlib
from urllib.parse import urlsplit
import base64
import random
import time
from typing import Optional

from acs.models import CrawlRequest, CrawlResult
from acs.utils import captcha, proxy, session
from acs.utils.detect import is_bot_challenge, visible_text
from acs.utils.netguard import guard_page, redirect_reason
from acs.utils import egress
from acs.utils.weight import _JS_DOM

MOBILE_VP = {"width": 390, "height": 844, "device_scale_factor": 3, "is_mobile": True, "has_touch": True}
MOBILE_UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/131.0.6778.69 Mobile Safari/537.36")
_DESKTOP_SIZES = [(1920, 1080), (1536, 864), (1366, 768), (1440, 900), (1600, 900), (1280, 800)]
_DPR = [1, 1, 1, 1.25, 1.5]


def context_opts(domain: str, mobile: bool, browser_version: str) -> dict:
    """Same domain -> same fingerprint every visit (a changing one looks like a new bot)."""
    if mobile:
        return {"viewport": {k: MOBILE_VP[k] for k in ("width", "height")},
                "device_scale_factor": 3, "is_mobile": True, "has_touch": True,
                "user_agent": MOBILE_UA, "locale": "en-US"}
    rnd = random.Random(domain)
    w, h = rnd.choice(_DESKTOP_SIZES)
    major = browser_version.split(".")[0] or "131"
    return {"viewport": {"width": w, "height": h}, "device_scale_factor": rnd.choice(_DPR),
            "locale": "en-US", "color_scheme": "light",
            # ponytail: timezone/WebGL left native; a timezone that disagrees with the exit IP is a stronger tell.
            "user_agent": (f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                           f"(KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36")}


def _bezier(p0, p1, p2, p3, t):
    u = 1 - t
    return (u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
            u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1])


_BANNER_SELECTORS = [
    "button:has-text('Accept All')", "button:has-text('Accept all')",
    "button:has-text('Accept cookies')", "button:has-text('Accept Cookies')",
    "button:has-text('Accept')", "button:has-text('I agree')",
    "button:has-text('I Accept')", "button:has-text('Agree')",
    "button:has-text('Got it')", "button:has-text('OK')",
    "button:has-text('Allow all')", "button:has-text('Allow All')",
    "[id*='accept'][id*='cookie']", "[class*='accept-all']",
    "[aria-label*='accept cookies' i]", "[data-testid*='accept']",
]


async def _dismiss_banners(page) -> None:
    """Click the first visible cookie/GDPR accept button."""
    for sel in _BANNER_SELECTORS:
        try:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=400):
                await btn.click()
                await asyncio.sleep(random.uniform(0.4, 0.8))
                return
        except Exception:
            continue


async def humanize(page, width: int, height: int) -> None:
    """Bezier mouse paths + full-page multi-pass scroll + cookie banner dismissal."""
    await _dismiss_banners(page)

    # Two curved mouse paths
    pos = (random.uniform(0, width), random.uniform(0, height))
    for _ in range(2):
        end = (random.uniform(width * .1, width * .9), random.uniform(height * .1, height * .9))
        c1 = (pos[0] + random.uniform(-200, 200), pos[1] + random.uniform(-200, 200))
        c2 = (end[0] + random.uniform(-200, 200), end[1] + random.uniform(-200, 200))
        steps = random.randint(18, 32)
        for i in range(1, steps + 1):
            x, y = _bezier(pos, c1, c2, end, i / steps)
            await page.mouse.move(x, y)
            await asyncio.sleep(random.uniform(0.004, 0.018))
        pos = end

    # Full-page scroll in viewport-sized increments to trigger lazy loads
    try:
        scroll_h = await page.evaluate(
            "Math.max(document.body.scrollHeight, document.documentElement.scrollHeight)")
    except Exception:
        scroll_h = height * 3
    scrolled = 0
    while scrolled < scroll_h - height:
        step = random.randint(int(height * 0.55), int(height * 0.85))
        await page.mouse.wheel(0, step)
        scrolled += step
        await asyncio.sleep(random.uniform(0.35, 1.1))  # dwell: simulates reading

    # Scroll back partway to a natural reading position
    await page.mouse.wheel(0, -random.randint(int(scrolled * 0.3), int(scrolled * 0.6)))
    await asyncio.sleep(random.uniform(0.2, 0.5))


# Clicking anything that would submit a form is refused: actions are read-only by design.
_SUBMITS = ("el => !!el.closest('form') && (el.type === 'submit' || el.tagName === 'INPUT' || "
            "(el.tagName === 'BUTTON' && !el.getAttribute('type')))")


async def run_actions(page, req: CrawlRequest) -> list:
    """req.scroll + req.actions on a Playwright page. Returns a log; a failed step never fails the fetch."""
    steps = ([{"scroll": "bottom"}] if req.scroll else []) + list(req.actions or [])
    log = []
    for step in steps:
        (kind, arg), = step.items()
        try:
            if kind == "scroll":
                if str(arg) == "bottom":
                    for _ in range(25):     # until the page stops growing (lazy sections load as you near them)
                        h = await page.evaluate("document.documentElement.scrollHeight")
                        await page.mouse.wheel(0, random.randint(500, 1100))    # reading-sized steps, not jumps
                        await asyncio.sleep(random.uniform(0.35, 1.0))
                        if await page.evaluate("window.scrollY + innerHeight >= document.documentElement."
                                               "scrollHeight - 5") and \
                                await page.evaluate("document.documentElement.scrollHeight") == h:
                            break
                else:
                    await page.mouse.wheel(0, int(arg))
                    await asyncio.sleep(random.uniform(0.4, 0.9))
            elif kind == "wait":
                await asyncio.sleep(min(int(arg), 15000) / 1000 * random.uniform(0.85, 1.25))
            elif kind == "wait_for":
                await page.wait_for_selector(str(arg), timeout=10000)
            elif kind == "fill":
                found = page.locator(arg["selector"])
                shown = found.filter(visible=True)
                await (shown if await shown.count() else found).first.fill(arg["text"], timeout=10000)
                await asyncio.sleep(random.uniform(0.3, 0.8))
                arg = arg["selector"]       # the log must not repeat what was typed
            elif kind in ("click", "submit"):
                found = page.locator(str(arg))          # sites often keep a hidden copy first: click a visible one
                visible = found.filter(visible=True)
                el = (visible if await visible.count() else found).first
                if kind == "click" and await el.evaluate(_SUBMITS):
                    log.append(f"click {arg}: refused (this button submits a form: use {'submit': '<selector>'} to press it on purpose)")
                    continue
                box = await el.bounding_box()
                if box:     # glide the pointer to a spot inside the element (not its exact centre), then pause like a person
                    for _ in range(random.randint(8, 16)):
                        await page.mouse.move(box["x"] + box["width"] * random.uniform(.3, .7),
                                              box["y"] + box["height"] * random.uniform(.3, .7))
                        await asyncio.sleep(random.uniform(0.01, 0.03))
                    await asyncio.sleep(random.uniform(0.15, 0.5))
                await el.click(timeout=10000, delay=random.randint(40, 120))
                await asyncio.sleep(random.uniform(1.0, 1.8))
            log.append(f"{kind} {arg}: ok")
        except Exception as e:
            log.append(f"{kind} {arg}: failed ({str(e).splitlines()[0][:120]})")
    return log


_stopping: set = set()      # asyncio keeps only weak references to tasks


def _stop(pw_cm) -> asyncio.Task:
    task = asyncio.ensure_future(pw_cm.__aexit__(None, None, None))
    _stopping.add(task)
    task.add_done_callback(_stopping.discard)
    return task


@contextlib.asynccontextmanager
async def started(pw_cm):
    """`async with` for Playwright (or anything built on it) that survives being cancelled. With plain
    `async with`, a cancel while the driver starts (or a second one while it closes) leaves a node process behind."""
    starting = asyncio.ensure_future(pw_cm.__aenter__())
    try:
        value = await asyncio.shield(starting)
    except asyncio.CancelledError:      # give the caller up now; stop the driver as soon as it is up
        starting.add_done_callback(lambda t: None if t.cancelled() or t.exception() else _stop(pw_cm))
        raise
    try:
        yield value
    finally:
        await asyncio.shield(_stop(pw_cm))


# Starting Playwright's driver (a node process) took about 0.9 s, once per page. One per layer is kept running;
# every request still gets its own browser.
_drivers: dict = {}     # layer -> (event loop, starting or started driver)


async def _driver(layer: str, make):
    loop = asyncio.get_running_loop()
    kept = _drivers.get(layer)
    if not kept or kept[0] is not loop or (kept[1].done() and (kept[1].cancelled() or kept[1].exception())):
        kept = _drivers[layer] = (loop, asyncio.ensure_future(make().__aenter__()))
    return await asyncio.shield(kept[1])    # a caller giving up must not stop the driver others use


def _close_when_up(starting) -> None:
    if not starting.cancelled() and not starting.exception():
        task = asyncio.ensure_future(starting.result().close())
        _stopping.add(task)
        task.add_done_callback(_stopping.discard)


async def launched(layer: str, make, options: dict):
    """A new browser from the layer's driver. A driver that has died is replaced once."""
    for attempt in (0, 1):
        try:
            pw = await _driver(layer, make)
            starting = asyncio.ensure_future(pw.chromium.launch(**options))
            try:
                return await asyncio.shield(starting)
            except asyncio.CancelledError:
                starting.add_done_callback(_close_when_up)
                raise
        except Exception as e:
            if attempt or "closed" not in str(e).lower():
                raise
            _drivers.pop(layer, None)


_QUIET_S = 0.6
# A page can sit still, fetch nothing, and still be about to change. Each sign of that is counted, and while there is
# one the wait runs its full length, as it always did. Finishing early is only for pages that show none of them.
_COUNT_PENDING = """(() => {
  const due = new Set(); let live = 0;
  const later = (name, cancel, repeats) => {
    const set = window[name], clear = window[cancel];
    window[name] = {[name](fn, ms, ...rest) {
      if (name !== 'requestAnimationFrame' && !(ms >= 50 && ms <= 2000)) return set.call(window, fn, ms, ...rest);
      let key;
      const run = typeof fn !== 'function' || repeats ? fn
        : function (...a) { due.delete(key); return fn.apply(this, a); };
      const id = name === 'requestAnimationFrame' ? set.call(window, run) : set.call(window, run, ms, ...rest);
      key = name[0] + name.length + ':' + id;
      due.add(key);
      return id;
    }}[name];
    window[cancel] = {[cancel](id) { due.delete(name[0] + name.length + ':' + id); return clear.call(window, id); }}[cancel];
  };
  later('setTimeout', 'clearTimeout', false);
  later('setInterval', 'clearInterval', true);
  later('requestAnimationFrame', 'cancelAnimationFrame', false);
  for (const name of ['EventSource', 'WebSocket', 'Worker', 'SharedWorker']) {   // can speak at any moment
    if (window[name]) window[name] = new Proxy(window[name], {construct(t, a, n) { live++; return Reflect.construct(t, a, n); }});
    if (window[name]) window[name].prototype.constructor = window[name];
  }
  if (window.AbortSignal && AbortSignal.timeout) {
    const timeout = AbortSignal.timeout;
    AbortSignal.timeout = function (ms) { if (ms <= 2000) live++; return timeout.call(AbortSignal, ms); };
  }
  Object.defineProperty(window, '__acsPending', {value: () => due.size + live});
})()"""
_PAGE_STATE = ("() => [document.readyState, document.body ? document.body.textContent.length : 0, "
               "document.getElementsByTagName('*').length, document.documentElement.scrollHeight, "
               "!window.__acsPending || window.__acsPending() + "
               "document.querySelectorAll('meta[http-equiv=refresh i]').length + "
               # an animation or transition that will end can write text when it does; endless spinners do not count
               "document.getAnimations().filter(a => a.playState === 'running' && "
               "Number.isFinite(a.effect?.getComputedTiming().endTime)).length]")    # no counter: never settled


def watch_loading(page) -> set:
    """The requests still in the air that can change what the page says."""
    busy = set()
    page.on("request", lambda r: busy.add(r) if r.resource_type in
            ("document", "script", "xhr", "fetch", "stylesheet") else None)
    page.on("requestfinished", lambda r: busy.discard(r))
    page.on("requestfailed", lambda r: busy.discard(r))
    return busy


async def settle(page, busy: set, most_s: float) -> None:
    """Wait until the page is loaded, fetching nothing, nothing pending and unchanged for _QUIET_S; at most most_s."""
    clock = asyncio.get_running_loop().time
    end, since, last = clock() + most_s, clock(), None
    while clock() < end:
        try:
            state = await page.evaluate(_PAGE_STATE)
        except Exception:       # moving to another page
            state = None
        if busy or state is None or state[0] != "complete" or state[-1] or state != last:
            since, last = clock(), state
        elif clock() - since >= _QUIET_S:
            return
        await asyncio.sleep(0.1)


async def content_of(page) -> str:
    """page.content(), tried again when the page is in the middle of moving on (Playwright refuses to read then)."""
    for attempt in range(4):
        try:
            return await page.content()
        except Exception as e:
            if attempt == 3 or "navigating" not in str(e):
                raise
            await asyncio.sleep(0.5 * (attempt + 1))


def watch_statuses(page) -> list:
    """Statuses of the pages the tab itself showed: a challenge answers 403, then moves on to 200."""
    statuses = []

    def answered(r):
        if r.request.is_navigation_request() and r.frame == page.main_frame and not (
                300 <= r.status < 400 or r.status == 204
                or "attachment" in r.headers.get("content-disposition", "")):   # saved, not shown
            statuses.append(r.status)
    page.on("response", answered)
    return statuses


def shown_status(resp, statuses: list, page_url: str, html: str) -> int:
    """The status of what is on screen. A refusal is only taken back when the tab is still on the page asked for (a
    challenge reloads it; a sign-in or "not in your region" page is somewhere else) and that page says something."""
    status = resp.status if resp else 200
    later = statuses[-1] if statuses else status
    if later >= 400 or status < 400 or (urlsplit(page_url)[1:3] == urlsplit(resp.url)[1:3]
            and visible_text(html).strip() and 'type="password"' not in html.lower()):
        return later
    return status


async def browse(make_driver, layer: str, req: CrawlRequest, launch_args=None,
                 human: bool = False) -> Optional[CrawlResult]:
    t0 = time.monotonic()
    domain = session.domain_of(req.url)
    try:
        launch = {"headless": True}
        base_args = ["--disable-http2"] + (launch_args or [])
        launch["args"] = base_args
        via = await egress.for_browser(req)
        if via:
            launch["proxy"] = via
        browser = await launched(layer, make_driver, launch)
        try:
            opts = context_opts(domain, req.mobile or req.task == "mobile", browser.version)
            ctx = await browser.new_context(**opts)
            profile, cookies = session.load(domain) if req.use_cookies else (None, [])
            if cookies:
                try:
                    await ctx.add_cookies(cookies)
                except Exception:
                    profile = None  # malformed jar; start a fresh profile
            page = await ctx.new_page()
            await guard_page(page, req)
            statuses = watch_statuses(page)
            # not on the stealth layer (human): a replaced setTimeout can be noticed, and it waits in full anyway
            early = not human and req.task in ("text", "markdown", "html", "links") and req.wait_ms <= 2000
            if early:
                await page.add_init_script(_COUNT_PENDING)
            busy = watch_loading(page)
            if req.task in ("text", "markdown", "html", "links"):
                # Text-only jobs: skip images/video/fonts - less memory per tab and faster loads.
                await page.route("**/*", lambda r: r.abort() if r.request.resource_type in
                                 ("image", "media", "font") else r.fallback())
            resp = await page.goto(req.url, wait_until="domcontentloaded", timeout=req.timeout * 1000)
            status = resp.status if resp else 200
            if human:
                await humanize(page, opts["viewport"]["width"], opts["viewport"]["height"])
            if req.wait_ms:
                if early:
                    await settle(page, busy, req.wait_ms / 1000)
                else:   # stealth, pictures, measurements, or a caller asking for longer: the full time
                    await asyncio.sleep(req.wait_ms / 1000)
            action_log = await run_actions(page, req) if (req.scroll or req.actions) else []
            html = await content_of(page)

            seen = captcha.detect(html) if is_bot_challenge(html, status) or "sitekey" in html else None
            note = seen["kind"] if seen else None
            if seen and seen["sitekey"] and captcha.configured():
                token = await captcha.solve(seen["kind"], seen["sitekey"], page.url)
                if token:
                    await page.evaluate(captcha.INJECT_JS, [seen["kind"], token])
                    await asyncio.sleep(4)
                    html = await content_of(page)
                    note = f"{seen['kind']}:solved"
            elif is_bot_challenge(html, status):
                await asyncio.sleep(6)  # managed challenges often clear themselves in a stealth browser
                html = await content_of(page)

            status = shown_status(resp, statuses, page.url, html)
            if is_bot_challenge(html):
                session.mark_bad(domain, profile)
                return CrawlResult(url=req.url, task=req.task, success=False, layer=layer,
                                   html=html, status_code=status, error="bot challenge",
                                   captcha=note, latency_ms=int((time.monotonic() - t0) * 1000))
            # A redirect (HTTP or script) may have landed on a private host: withhold the page.
            redir = await redirect_reason(req, page.url)
            if redir:
                return CrawlResult(url=req.url, task=req.task, success=False, layer=layer,
                                   error=redir, latency_ms=int((time.monotonic() - t0) * 1000))
            if status in (403, 429, 503):
                if len(visible_text(html)) < 200:   # still an error page, not a cleared challenge
                    return CrawlResult(url=req.url, task=req.task, success=False, layer=layer,
                                       html=html, status_code=status, error=f"HTTP {status}",
                                       latency_ms=int((time.monotonic() - t0) * 1000))
                status = 200  # initial response was the challenge; it has since cleared
            if req.use_cookies:
                session.save(domain, await ctx.cookies(), profile)

            result = CrawlResult(url=req.url, task=req.task, success=True, layer=layer, html=html,
                                 status_code=status, captcha=note, escalation_log=action_log, final_url=page.url,
                                 latency_ms=int((time.monotonic() - t0) * 1000))
            try:
                # Resize to consistent viewport for DOM metrics — skip for
                # screenshot/mobile so the screenshot uses its own viewport
                if req.task not in ("screenshot", "mobile"):
                    await page.set_viewport_size({"width": 1366, "height": 768})
                result.dom_metrics = await page.evaluate(_JS_DOM)
            except Exception:
                pass
            if req.task in ("screenshot", "mobile"):
                quality = getattr(req, "screenshot_quality", 70)
                if getattr(req, "screenshot_width", None):
                    await page.set_viewport_size({"width": req.screenshot_width, "height": opts["viewport"]["height"]})
                result.screenshot_b64 = base64.b64encode(
                    await page.screenshot(full_page=True, type="jpeg", quality=quality)).decode()
            if req.task == "endpoints":
                result.links = list(set(await page.eval_on_selector_all(
                    "a[href]", "els=>els.map(e=>e.href)")))
            return result
        finally:
            await asyncio.shield(browser.close())
    except Exception as e:
        return CrawlResult(url=req.url, task=req.task, success=False, layer=layer,
                           error=str(e), latency_ms=int((time.monotonic() - t0) * 1000))
