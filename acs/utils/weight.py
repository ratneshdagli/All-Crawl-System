"""Measure page transfer weight + collect live DOM metrics via Playwright."""
import asyncio
import time
from concurrent.futures import ThreadPoolExecutor

try:
    from playwright.sync_api import sync_playwright
    _AVAILABLE = True
except ImportError:
    _AVAILABLE = False

_WEIGHT_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="weight")

_JS_DOM = """
() => {
    const imgs = Array.from(document.images);
    const seen = new Set();
    let bigTotal = 0, bigNoAlt = 0;
    const offenders = [];
    for (const img of imgs) {
        // Require offsetWidth > 0 to exclude hidden/mobile images not rendered at this viewport
        if (img.offsetWidth > 0 && (img.naturalWidth > 200 || img.offsetWidth > 200)) {
            const key = img.currentSrc || img.src || String(Math.random());
            if (!seen.has(key)) {
                seen.add(key);
                bigTotal++;
                const missing = img.getAttribute('alt') === null;
                const empty = !missing && img.alt.trim() === '';
                if (missing) bigNoAlt++;
                if ((missing || empty) && offenders.length < 5) {
                    offenders.push({src: key, missing: missing});
                }
            }
        }
    }
    const metaEl = document.querySelector('meta[name="description"]')
                || document.querySelector('meta[property="og:description"]');
    return {
        title: document.title || null,
        meta: metaEl ? metaEl.content : null,
        scrollW: document.documentElement.scrollWidth,
        scrollH: document.documentElement.scrollHeight,
        imgBig: bigTotal,
        imgBigNoAlt: bigNoAlt,
        imgBigOffenders: offenders,
        vpW: window.innerWidth,
        vpH: window.innerHeight,
    };
}
"""

_EMPTY = {
    "weight_bytes": None, "scroll_width": None, "scroll_height": None,
    "dom_title": None, "dom_meta": None,
    "dom_img_big_count": None, "dom_img_big_no_alt_count": None,
    "dom_img_big_offenders": None,
    "dom_viewport_width": None, "dom_viewport_height": None,
    "request_count": None, "fcp_ms": None, "lcp_ms": None, "load_ms": None, "partial": None,
}


_JS_PERF = """
() => {
    const nav = performance.getEntriesByType('navigation')[0];
    const fcp = performance.getEntriesByName('first-contentful-paint')[0];
    const lcp = performance.getEntriesByType('largest-contentful-paint').pop();
    return {fcp: fcp ? Math.round(fcp.startTime) : null,
            lcp: lcp ? Math.round(lcp.startTime) : null,
            load: nav && nav.loadEventEnd > 0 ? Math.round(nav.loadEventEnd) : null};
}
"""


def _do_measure_sync(url: str, timeout: int, via=None) -> dict:
    """Never throws away what it has: if the page is too heavy to finish loading in `timeout` seconds,
    returns the weight/request count/paint timings collected so far with partial=True."""
    out = dict(_EMPTY)
    t_end = time.monotonic() + timeout
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, proxy=via)
            try:
                context = browser.new_context(viewport={"width": 1366, "height": 768})
                page = context.new_page()
                cdp = context.new_cdp_session(page)      # accurate for cross-origin resources
                cdp.send("Network.enable")
                bytes_list, requests = [], []
                cdp.on("Network.loadingFinished", lambda p: bytes_list.append(p.get("encodedDataLength", 0)))
                cdp.on("Network.requestWillBeSent", lambda p: requests.append(1))
                partial = None
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=max(5, timeout) * 1000)
                    left = max(1, int(t_end - time.monotonic()))
                    try:
                        page.wait_for_load_state("load", timeout=left * 1000)
                        for _ in range(12):
                            page.evaluate("window.scrollBy(0, 1500)")
                        page.wait_for_timeout(min(4000, max(0, int((t_end - time.monotonic()) * 1000))))
                    except Exception:
                        partial = f"page had not finished loading after {timeout}s; values are what was collected so far"
                except Exception as e:
                    partial = f"navigation did not complete in {timeout}s ({type(e).__name__}); values are what was collected so far"
                try:
                    dom = page.evaluate(_JS_DOM)
                except Exception:
                    dom = {}
                try:
                    perf = page.evaluate(_JS_PERF)
                except Exception:
                    perf = {}
            finally:
                browser.close()
        out.update({
            "weight_bytes": sum(bytes_list) or None,
            "request_count": len(requests) or None,
            "fcp_ms": perf.get("fcp"), "lcp_ms": perf.get("lcp"), "load_ms": perf.get("load"),
            "partial": partial,
            "scroll_width": dom.get("scrollW"),
            "scroll_height": dom.get("scrollH"),
            "dom_title": dom.get("title"),
            "dom_meta": dom.get("meta"),
            "dom_img_big_count": dom.get("imgBig"),
            "dom_img_big_no_alt_count": dom.get("imgBigNoAlt"),
            "dom_img_big_offenders": dom.get("imgBigOffenders"),
            "dom_viewport_width": dom.get("vpW"),
            "dom_viewport_height": dom.get("vpH"),
        })
        return out
    except Exception as e:
        out["partial"] = f"measuring failed: {type(e).__name__}: {str(e)[:150]}"
        return out


async def measure_weight(url: str, timeout: int = 60, allow_private: bool = False) -> dict:
    """
    Returns weight_bytes (via CDP Network.loadingFinished — accurate for cross-origin),
    scroll_width/height, dom_title, dom_meta, dom_img_big_count, dom_img_big_no_alt_count,
    dom_img_big_offenders (first 5 big imgs with missing or empty alt).
    Runs sync Playwright in a thread to avoid asyncio event loop conflicts.
    All fields may be None on failure.
    """
    if not _AVAILABLE:
        return dict(_EMPTY)
    from acs.utils.limits import Busy, browser_slot
    try:
        async with browser_slot(wait=timeout):
            loop = asyncio.get_event_loop()
            from acs.utils import egress
            via = None if allow_private else await egress.for_browser()
            return await loop.run_in_executor(_WEIGHT_POOL, _do_measure_sync, url, timeout, via)
    except Busy as e:
        return {**_EMPTY, "partial": f"not measured: {e}"}
