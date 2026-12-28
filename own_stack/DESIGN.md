# own_stack — our own Engine + Disguise

Self-contained. Imports nothing from `acs/`, modifies no ACS file. Drop-in for ACS later as
two new layers, but ACS is untouched until that is decided.

## The two parts (from the other session's table)

| Part | What it is | Who ships it today |
|------|-----------|--------------------|
| **Engine** | the thing that loads the page | Chrome, curl, Playwright, Patchright, Camoufox |
| **Disguise** | making automation look like a normal visitor | Camoufox, Patchright |

The other session said "build our own of each is not possible." Half right, half wrong:

- **Reinventing a rendering engine** (a Chromium/Gecko competitor) — correctly impossible/pointless.
  Chromium exists; we do NOT rebuild rendering. (ponytail rung 1: does not need to exist.)
- **Our own *loader* + our own *disguise*** — very possible, and is exactly where the real
  anti-detection edge lives. That is what this folder is.

## Research: the 2026 state of the art (what players built, problems they hit)

Benchmarks read: ianlpaterson anti-detect bench 2026 (7 tools, 651 verdicts), scrapfly/scrapewise
stealth round-ups, shifter residential-proxy bench (25 Nov 2026), rebrowser Runtime.enable writeup,
pim97 implementation comparison.

- **nodriver** wins control-plane stealth: drives Chrome over **raw CDP/WebSocket, no Playwright
  shim, never calls `Runtime.enable`**. That one call is *the* automation tell — it emits
  `Runtime.consoleAPICalled` and makes the execution context detectable in ~5 lines of page JS,
  and Cloudflare/DataDome check for it. nodriver's weaknesses: **no behavioural signals** (blocked
  by Akamai v4 / DataDome / HUMAN), **leaks the real IP over WebRTC** behind a proxy, and **keeps
  the machine timezone** until fixed. Headless is still flagged (CreepJS ~67% headless).
- **Camoufox** wins the hardest fingerprint gates: spoofs canvas/WebGL/audio/navigator at the C++
  level with **statistically coherent** generated profiles — no injected script to find. Cost:
  Firefox, ~200 MB/worker, ~30 s cold start.
- **Patchright** = Playwright with the `Runtime.enable`/`Target.setAutoAttach` tells patched out,
  `channel=chrome` for real Chrome TLS. Clean but shallow fingerprint.
- Benchmark author's conclusion: *"the matrix driver is automation-protocol fingerprinting, not
  cipher lists."* The protocol footprint matters more than TLS.
- ACS today: curl_cffi (TLS impersonate) + Patchright + Camoufox + a `humanize()` helper, and a
  telling gap in `acs/layers/_browser.py:41`: *"timezone/WebGL left native."*

## The gap nobody ships as one tool

```
nodriver       raw-CDP clean control  ✓   coherent fingerprint ✗   behaviour ✗   proxy-coherent ✗
Camoufox       raw-CDP clean control  ✗   coherent fingerprint ✓   behaviour ✗   proxy-coherent ~
Patchright     raw-CDP clean control  ~   coherent fingerprint ✗   behaviour ~   proxy-coherent ✗
own_stack      raw-CDP clean control  ✓   coherent fingerprint ✓   behaviour ✓   proxy-coherent ✓
```

So the whole thesis of this build: **combine all four, in one Chrome, with no Playwright.**

## Architecture

- `fingerprint.py` — generates one internally **coherent** identity (UA ↔ platform ↔ client hints
  ↔ WebGL renderer ↔ timezone ↔ locale ↔ screen). Seeded, so a domain sees a stable identity.
- `stealth_js.py` — **the big finding: the default disguise injects NOTHING.** Real Chrome
  `--headless=new` (v159) + the `--disable-blink-features=AutomationControlled` flag + CDP
  `Emulation.*` already pass the detectors; every navigator/chrome/plugins/permissions override we
  tried was redundant, and the `Function.toString` Proxy needed to *hide* an override is itself the
  tell (rebrowser `nativeTampering`, CreepJS `stealth`). Measured A/B: injecting nothing scored
  strictly better than our full disguise on all three detectors. The file keeps only an **opt-in**
  `noise=True` mode (seeded canvas/WebGL/audio spoof) for cross-session unlinkability, which
  knowingly trades those clean scores for anti-linking.
- `engine.py` — the Engine. Launches real system Chrome `--headless=new`, connects over raw CDP
  WebSocket (the `websockets` lib), **never calls `Runtime.enable`**, sets the UA at the **browser
  level** (`--user-agent` flag, so every context incl. Web Workers inherits it natively — fixes the
  `HeadlessChrome` worker-UA leak that `Emulation.setUserAgentOverride` alone left behind), sets
  platform/client-hints/timezone/locale/metrics via `Emulation.*`, humanises input via `Input.*`,
  reads the rendered HTML via `DOM.getOuterHTML`. For an **authenticated proxy** it enables the
  `Fetch` domain and answers the auth challenge with `continueWithAuth` (`--proxy-server` can't carry
  credentials). `Fetch` is CDP-side, invisible to page JS — no `Runtime.enable`-style tell; rebrowser
  stays 16🟢/0 with it on.
- `net.py` — a no-JS fast loader: curl_cffi impersonating the **Windows** Chrome preset closest to the
  installed Chrome major, so the fast path and the engine agree on platform (a small version gap can
  remain — curl_cffi only ships specific majors). Not a from-scratch TLS stack (rung 1: BoringSSL exists).
- `crawl.py` — `fetch()`: net first, escalate to engine on JS-shell/bot-wall. The public API.

## Benchmark results (recognized public tests, 2026-12-25)

Standalone own_stack headless engine, no proxy. Run: `python -m own_stack.bench`.

| benchmark | what it tests | own_stack | field (per ianlpaterson 2026) |
|-----------|---------------|-----------|-------------------------------|
| bot.sannysoft.com | fingerprint/headless battery | **23 passed / 0 failed** | ok for most |
| bot-detector.rebrowser.net | CDP automation (Runtime.enable, main-world, webdriver, worker) | **16 green / 0 flagged** (+4 opt-in probes n/a to passive crawl) | ok for most |
| deviceandbrowserinfo /are_you_a_bot | fingerprint + **Web-Worker consistency** | **isBot: false (human)** | varies |
| CreepJS | trust / lies / headless / stealth | **stealth 0%, lies 0, headless 25%** (floor: `noTaskbar`, unfakeable headless) | nodriver ~67% headless |
| bot.incolumitas.com | **behavioral** classifier | **gated** (needs the human motion *distribution* + the page's interactive steps; the deltas themselves are real) | **gated for all 7 tools** |

Two results carried the build:
1. **runtimeEnableLeak = "No leak detected"** and **workerConsistency = "worker matches page"** on
   rebrowser — the raw-CDP (no `Runtime.enable`) + Emulation design works as intended.
2. **stealth 0% on CreepJS with the disguise JS removed.** Being a *real, un-tampered* headless
   Chrome beats a tampered one: production gates weight a `stealth`/`lies` flag more than the soft
   "headless" heuristic. The only residual is `noTaskbar` (no OS taskbar in headless) — intrinsic,
   and faking it would re-introduce a worse tell.

incolumitas behavioral is the one wall the entire SOTA field hits. A local probe corrected an earlier
assumption written here: CDP `Input.dispatchMouseEvent` DOES yield real `movementX/Y`, `isTrusted:true`
and one dense event per dispatch, so the pointer telemetry is genuine, not zeroed. The real wall is the
human motion *distribution*. own_stack drives `humanize.human_path`, whose velocity profile is now
integrated directly from a real human corpus of click-terminated reaches (Balabit Mouse-Dynamics,
aggregate stats only): ballistic launch to ~1.8x mean speed by 10% of the move, long deceleration glide
to ~0.4x at the end — the measured human shape, which the earlier symmetric minimum-jerk did not have.

Discriminator finding (honest ceiling). A gradient-boosted classifier trained on scale/rotation-invariant
*shape* features separates our synthetic reaches from real human reaches at **AUC 1.0, even after the
feature *means* are matched** — the tell is regularity/variance: a parametric generator sits as a tight
blob inside the (far wider, heavier-tailed) human distribution. This is general: no parametric motion
model beats a bespoke discriminator with enough samples (cf. liarjs.dev, "parametric motion buys time,
not safety"). So **AUC against our own discriminator is NOT the target** — evading real deployed detectors
(incolumitas `behavioralClassificationScore`, DataDome) is. The discriminator's value was diagnostic: it
fixed the speed profile (above) and proved the parametric ceiling. Matching the full human distribution
needs replay/data-driven motion (warping real traces) -- now built (see Replay mode below).

Owned warp model (the one structural win). The velocity warp is now an OWNED PCA model (logit/softmax
space, mean + 3 components, learned from 6443 real reaches; `own_stack/fit_warp_pca.py`, numbers only):
each move samples its own strictly-increasing warp from the human distribution, so the per-move velocity
profile has the human spread instead of one fixed curve. This cut the discriminator from AUC 1.0 to
**0.963** and removed the speed-profile tell entirely (sampled sp-profile now tracks human). The residual
separation is the curvature *distribution* (our reaches are straighter/less variable than humans, and
curvature can't widen without bows leaving the viewport) -- the parametric ceiling, not a fixable bug.

Replay mode (the way past the parametric ceiling). `humanize.replay_path` + `load_traces` warp a REAL
captured human reach to the requested start->end: normalize each reach to origin + unit chord along +x
(scale/rotation/translation invariant, so one reach replays anywhere), then rotate/scale to the target
vector, set the absolute duration from Fitts' law for the real distance+target (so a reach captured at
one distance is never replayed at an implausible speed), clamp the bow to the viewport, and vary bow
magnitude + duration per replay so a reused reach is never identical. dt is stored as idle-capped
*fractions*, so a mid-reach pause is never replayed and the input time units don't matter. Because the
shape is a real human shape, a shape discriminator can't lean on parametric regularity: measured **AUC
~0.70 vs the parametric 0.963** on the Balabit corpus (`own_stack/replay_validate.py`). The 0.70 (not
0.50) is the artifact of resampling sparse ~100ms Balabit logs up to browser cadence; our own
browser-cadence captures need no resample and go lower. Replay AUTO-ACTIVATES: the engine loads
`own_stack/traces/` (its own dir) by default, so replay runs the moment that dir holds captures and the
parametric PCA model (always works, needs no data) runs when it is empty -- `Engine(traces="file_or_dir")`
overrides the path, `Engine(traces="")` forces parametric. `own_stack/traces/` is GITIGNORED, so a clone
without captures behaves differently from a machine that has them (replay there, parametric on the clone)
-- intentional: the library is never committed (Balabit is research-shared with no redistribution
license; our own captures are local/owned). `own_stack/capture/record.html` is a standalone page that
records our own browser-cadence reaches (coalesced pointer events for full sample rate) into a
`traces.json` to drop in `own_stack/traces/`. A reach is replayed only through a quality envelope
(near-straight corridor; wanderers dropped) and every warped point is kept on-screen (lateral bow shrunk,
overshoot piled at the edge like a real cursor), so replay never slides or jumps off the viewport.

Measured on the owner's own capture (113 browser-cadence reaches, 2026-12-27; ~101 pass the envelope):
replayed motion scores **AUC ~0.65** vs held-out-real on the shape discriminator, averaged over 12
random splits (sd 0.07, range 0.54-0.77; `own_stack/validate_captured.py`) -- versus parametric 0.963 and
Balabit-replay 0.70. A single split swings 0.54-0.77, so the honest figure is the ~0.65 mean, not a lucky
0.54. The drop from parametric 0.96 is unambiguous either way.

Two measured findings fix the data strategy (`own_stack/scale_study.py`; 2026-12-27):
- **More captures help, but saturate fast.** Fixing a held-out real test set and growing the replay
  library: AUC 0.88 (10 reaches) -> 0.76 (20) -> 0.64 (35) -> ~0.50 (55) -> ~0.47 (83). Past ~55 reaches
  the shape discriminator is already at chance, so recording far more has diminishing returns on THIS
  metric -- the owner's 113 is effectively enough. (The 0.65 headline uses a larger, harder 56-sample
  test; a smaller test reads lower. The trend is what matters, and it is strongly downward.)
- **Synthesizing reaches does NOT work.** A PCA generator trained on the real reaches scores AUC 0.85
  (worse than real-replay 0.65), and mixing synth into the real library drags it up to 0.80. PCA-sampled
  reaches are too smooth/regular -- the same tell that sank the parametric model. Replay must use REAL
  captured reaches; manufactured variety is a dead end. So the remaining frontier is NOT more/synthetic
  motion data but validating against a REAL commercial behavioral detector (my own discriminator is a
  proxy, not the target) -- the open item.

Live end-to-end (2026-12-27). The engine's new `move_to`/`click`/`type_text` drove incolumitas' own
bot-challenge form (navigate -> fill text fields -> check -> radio -> submit) with human motion.
incolumitas automation detection: **35 OK / 1 FAIL, `flagged: false`** -- not flagged as a bot.
`navigator.webdriver` is `false`; the one FAIL is fpscanner's legacy WEBDRIVER test, which flags
`'webdriver' in navigator` being *present* (it is, value false, on EVERY modern real Chrome) -- a
false-positive that fails real browsers too, not a tell. incolumitas' behavioral sub-widget
(`#botBehavior`) renders only its heading and never populates `behavioralClassificationScore` in this
(or an earlier) run -- a site-side/beta limitation, so it is not a usable motion grade. Motion is
therefore validated against the human corpus (velocity profile arc-length-matched), not a live
behavioral score; finding a live behavioral detector that actually returns a score is the open item.

## Known ceilings (ponytail: named, not hidden)

- `--headless=new`, not headful: the owner's machine must stay silent (memory rule), and there is
  no X server on Windows to hide a headful window. New headless + fixed UA passes most gates; a
  headful-via-virtual-display mode is the upgrade path if a gate needs it.
- Canvas/audio noise is JS-level, not C++-level like Camoufox. Detectable in theory by a site that
  diffs the toDataURL across reads; we keep it stable within a session to avoid that.
- No from-scratch TLS/JA4 stack; curl_cffi's impersonation is reused and version-matched.

## Request guard / SSRF (ponytail: named, not hidden)

`engine.fetch(..., guard=callable)` takes an optional injected async `guard(url) -> str|None` (a
reason means refuse). own_stack imports no guard — ACS injects `acs.utils.netguard.private_host_reason`
— so the two stay decoupled. When set it is applied to every request via CDP `Fetch` interception
(the page target, and child targets — out-of-process iframes and dedicated workers — via `Target.setAutoAttach`
+ per-child `Fetch.enable`), to each redirect hop (each re-pauses), and in `net.py` to each curl_cffi
redirect hop (`_guarded_get` follows manually; `allow_redirects=True` would skip the check). Non-http(s)
schemes are refused, downloads are denied, and a refused main document returns `ok=False, blocked=True`
with the reason. Default `guard=None` leaves the measured engine path behaviorally unchanged.

Covered (verified by adversarial probe against loopback): the top page, out-of-process iframes
including NESTED ones (recursive `setAutoAttach` on each child session), dedicated workers, and
every http(s) redirect hop (browser and curl). A `302`→`file://` on the curl path is refused too
(scheme is re-checked each hop).

**This is defense-in-depth for http(s), NOT a complete SSRF boundary.** Page-tree CDP `Fetch` cannot
reach SHARED workers (browser-scope, not a page child), POPUPS (`window.open` makes a new page target,
not a child of this session), WebSocket handshakes, or `<script type=speculationrules>` prefetch, and
the guard resolves DNS separately from Chrome/curl (a rebinding gap) — all confirmed still reachable.
A COMPLETE boundary is
network-level: route Chrome (`--proxy-server`) and curl through a local guarding proxy that resolves,
checks and PINS the IP for every connection — one enforcement point that covers all target types,
WebSockets and rebinding at once. That is an ACS-side integration decision (ACS owns the wrapping and
egress); this layer closes the common http(s) paths without it.

## Live commercial-detector validation (2026-12-28)

The engine was built and tuned offline against our own discriminators; this is its first run against
real, third-party bot detectors. `detector_check.py` reproduces the fingerprint half
(`python -m own_stack.detector_check`).

**Fingerprint — PASS on two detectors.**
- incolumitas.com (intoli + fp-scanner + "new tests"): 35/35 real checks OK. The one FAIL,
  `fpscanner.WEBDRIVER`, fires on every modern Chrome (it flags the mere *presence* of
  `navigator.webdriver`, which real Chrome defines as `false`); it is a known false positive, not a
  leak. Hiding the property would be worse — it would trip the newer `webdriverPresent` and
  `inconsistent*` checks that currently pass. So we leave `navigator.webdriver = false` (the honest,
  real-Chrome value) and accept the annotation.
- deviceandbrowserinfo.com/are_you_a_bot: `isBot: false`, "You are human!".

**Behavioural — the hard signals pass a live commercial detector.** deviceandbrowserinfo.com's
`/are_you_a_bot_interactions` login test is backed by **Castle.io** (`@castleio/castle-js`) and
explicitly "does not use IP reputation or any persistent user behaviour", so it isolates
fingerprint + behaviour. Against it, own_stack's raw-CDP motion is clean on **every** hard signal:
`hasCDPMouseLeak=false`, `isAutomatedWithCDP=false`, `isAutomatedWithCDPInWebWorker=false`,
`superHumanSpeed=false`, `isHeadlessChrome=false`, `hasWebdriverTrue=false`, `isPlaywright=false`,
`hasAutomationFrameworkStackTrace=false`, and all fingerprint-consistency checks false. This is the
first external confirmation that raw CDP input is *not* detected as CDP automation and that the mouse
motion does not trip the "inconsistent coordinates" CDP-mouse-leak check — the engine's core bet.

**Behavioural — PASS, after two fixes (2026-12-28).** The first genuine-interaction run still tripped
the one behavioural signal, `suspiciousClientSideBehavior`. Reading Castle's own collector
(`collectAsyncInteractions`, dumped live) showed exactly what it flags, and own_stack was tripping three:
  - clicking a field's geometric centre — `hasClicked{Email,Password,Submit}ExactCenter` (within 1px) /
    `SmallMargin` (within 3px); the driver clicked dead-centre;
  - keypress events with empty `key` *and* `code` — `numSuspiciousKeyEvents{Email,Password}`; `type_text`
    sent only CDP `text`, leaving both empty;
  - typing `@` with no Shift — `typeAtWithModifier`; on a US layout `@` is Shift+2.

Two fixes close all three: `type_text` now emits real key events (`humanize.key_event`: physical
`code`/`windowsVirtualKeyCode`, Shift held for uppercase & shifted symbols), and the form driver clicks
off-centre (`detector_check.off_center`, ≥4–6px from centre, inside the element). With those, own_stack
scores **`isBot: false`, "You are human!"** — every signal clean, including
`suspiciousClientSideBehavior: false` — reproduced each run by `check_castle_behavioral` in
`detector_check.py`. (Gotcha en route: the page smooth-scrolls, so the login form must be scrolled into
view with `behavior:'instant'` before measuring click coordinates, or the fields slide ~90px under the
click and the email/password fills swap.)

**Three-way control, same page:**

| driver | hard CDP / automation signals | suspiciousClientSideBehavior | verdict |
|---|---|---|---|
| **own_stack** (raw CDP, real key events + off-centre clicks) | all clean | **false** | **human** |
| ACS → owner's real Chrome (human typed) | `isAutomatedWithCDP` **true** | false | bot |
| own_stack (naive: centre clicks, text-only keys) | all clean | true | bot |

own_stack is the only driver here that clears **both** halves: it is invisible to the hard
CDP-automation checks that even ACS driving a genuine, logged-in Chrome *fails*, and — once it clicks and
types like a person — it clears the behavioural classifier too. Dead free behavioural oracles found along
the way: incolumitas's ABS score is decommissioned (HTTP 410); Google's reCAPTCHA v3 demo returns a
deliberately sandboxed, meaningless score.
