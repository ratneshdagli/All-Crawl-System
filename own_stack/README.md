# own_stack

**Our own Engine + our own Disguise** — the two parts another session said were "not possible."
Self-contained: imports nothing from `acs/`, modifies no ACS file, and does not run or hinder ACS.

- **Engine** — a raw Chrome DevTools Protocol driver over a WebSocket. No Playwright, no Patchright,
  no Selenium. Drives **real system Chrome** in new-headless and **never calls `Runtime.enable`**
  (the #1 automation tell). Reads the rendered page via the DOM domain, injects the disguise via
  `Page.addScriptToEvaluateOnNewDocument`, drives input via the Input domain, emulates
  UA/timezone/locale/metrics via the Emulation domain.
- **Disguise** — a from-scratch **coherent** fingerprint (UA ↔ platform ↔ client hints ↔ WebGL ↔
  screen ↔ timezone ↔ locale, seeded per domain) applied via launch flags + CDP `Emulation.*`, plus
  Bezier mouse/scroll behaviour. **It injects no page JS by default** — real Chrome + the
  automation-control flag + Emulation already pass the detectors, and any JS override only adds a
  tamper signature (see "the key design decision" below).

See `DESIGN.md` for the research (2026 SOTA: nodriver, Camoufox, Patchright) and why this specific
combination is the gap none of them fill.

## Use

```python
import asyncio
from own_stack import crawl

async def main():
    r = await crawl.fetch("https://example.com")           # net first, auto-escalates to the engine
    print(r.layer, r.status, len(r.html))

asyncio.run(main())
```

```python
from own_stack import engine
r = await engine.fetch("https://site.com", geo="DE", proxy="http://host:port", screenshot=True)
# geo="DE" -> coherent Berlin timezone + de-DE locale + de languages, all tied together
```

Options: `render=True/False/None` (force engine / force net / auto), `proxy`, `geo`, `behavior`,
`noise` (opt-in canvas/WebGL/audio spoofing — off by default, see below), `timeout`.

## Results (2026-12-25, this machine, datacenter IP, no proxy)

Recognized public benchmarks:

| benchmark | result |
|-----------|--------|
| bot.sannysoft.com | **23 passed / 0 failed** |
| bot-detector.rebrowser.net | **16 green / 0 flagged** (`runtimeEnableLeak: no leak`, `workerConsistency: matches`, `nativeTampering: clean`; 4 greys are opt-in probes) |
| deviceandbrowserinfo /are_you_a_bot | **isBot: false → human** (incl. Web-Worker consistency) |
| CreepJS | **stealth 0%, lies 0, headless 25%** (floor = `noTaskbar`, intrinsic to headless) |
| bot.incolumitas.com (behavioral) | **gated** — needs real human pointer deltas; gated for all 7 SOTA tools in the 2026 field benchmark |

Real sites: **12/14 loaded ok**. The 2 misses (g2, glassdoor) are enterprise Cloudflare 403 on a
datacenter IP — a proxy problem, not an engine problem (ACS misses glassdoor too). Full head-to-head
vs ACS in `bench_results/acs_comparison.md`: own_stack, standalone, matches or beats every ACS layer
that isn't the owner's own logged-in Chrome, and got similarweb where all 15 ACS layers failed.

Reproduce: `python -m own_stack.bench`   ·   offline tests: `python -m pytest own_stack/test_own_stack.py -q`

## Proxies (incl. authenticated residential/mobile)

The IP — not the browser — is what blocks g2/glassdoor-class gates. Pass a proxy and set `geo` to
its country so the fingerprint's timezone/locale/language match the exit IP:

```python
r = await crawl.fetch("https://www.g2.com", geo="US",
                      proxy="http://user:pass@res.proxyservice.com:8000")
```

Supported forms: `host:port`, `scheme://host:port`, `[scheme://]user:pass@host:port` (password may
contain `@`/`:`). Both paths handle credentials:
- **net path** (curl_cffi) takes `user:pass@host` directly.
- **engine path** (Chrome) can't put credentials on `--proxy-server`, so own_stack strips them and
  answers the proxy's auth challenge over **CDP `Fetch`** (`continueWithAuth`). Fetch interception is
  CDP-side and invisible to page JS — verified it does **not** regress rebrowser's
  `documentInterception`/`nativeTampering` (still 16🟢/0 flagged with it on).

With a proxy set, `--force-webrtc-ip-handling-policy=disable_non_proxied_udp` seals the WebRTC
real-IP leak (the direct UDP path that would bypass the proxy is disabled). You supply the proxy
service/credentials; everything above is wired and tested bar a live residential endpoint.

## The key design decision: inject nothing

The default disguise adds **no page JS at all**. Measured A/B across three detectors: injecting
nothing scored *strictly better* than our full disguise. Two reasons:

1. **The real browser already passes.** Chrome `--headless=new` (v159) + the
   `--disable-blink-features=AutomationControlled` flag + CDP `Emulation.*` (UA / platform /
   client-hints / timezone / locale / screen — which reach Web Workers too) clear sannysoft,
   rebrowser and deviceandbrowserinfo on their own. Every override we added was redundant.
2. **Hiding an override is the tell.** The `Function.toString` Proxy needed to make an override
   read as native is exactly what rebrowser's `nativeTampering` and CreepJS's `stealth` detectors
   look for. Removing the disguise JS took CreepJS stealth to **0%** and rebrowser nativeTampering
   to green. A real, un-tampered headless Chrome beats a tampered one.

`noise=True` is the one opt-in: seeded canvas/WebGL/audio spoofing for cross-session unlinkability.
It *does* tamper and *does* break worker-consistency (main-world spoof can't reach a Web Worker), so
it knowingly trades the clean scores above for anti-linking. Use it only when that trade is worth it.

## Known ceilings (not hidden — see DESIGN.md)

- Headless, not headful (the owner's machine must stay silent; no X server on Windows). New headless
  + fixed UA passes the tests above; a virtual-display headful mode is the upgrade path.
- Enterprise Cloudflare / strong IP-reputation gates need a residential/mobile proxy (see Proxies).
- Noise mode's canvas/WebGL spoof is JS-level, so it can't reach workers (hence off by default).

## Plugging into ACS later (NOT done — ACS is untouched)

This drops in as two ACS layers: `own_net` beside `curl_cffi`, and `own_engine` beside
`patchright`/`cdp`. No ACS file is changed until that is decided.
