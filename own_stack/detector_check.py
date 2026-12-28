"""Validate own_stack against LIVE commercial bot detectors (the engine's biggest open question: it
was built and tuned offline, never run against a real gate). Network-dependent dev tool -- not part of
the pytest suite, which stays offline.

Reliable fingerprint oracles (read their own rendered verdict, no form interaction needed):
  * incolumitas.com          -- intoli + fp-scanner + "new tests" suite
  * deviceandbrowserinfo.com/are_you_a_bot -- fingerprint-only isBot

Two notes from running it:
  * fp-scanner's WEBDRIVER test reports FAIL on EVERY modern Chrome (it flags the mere presence of
    navigator.webdriver, which real Chrome defines as `false`); it is a known false positive, not an
    own_stack leak -- hiding the property would instead trip the newer webdriverPresent / inconsistent
    checks that currently pass. So it is annotated, not counted as a real failure.
  * incolumitas's behavioral score (ABS, abs.incolumitas.com) is decommissioned (HTTP 410), so there
    is no free behavioral score there any more.

Behavioral oracle (interactive -- the engine drives a real login):
  * deviceandbrowserinfo.com/are_you_a_bot_interactions -- Castle.io-backed, no IP reputation.
    check_castle_behavioral drives the login with off-centre clicks + engine.type_text and reads the
    server verdict. own_stack passes it fully: isBot=false, every signal clean incl.
    suspiciousClientSideBehavior=false, isAutomatedWithCDP=false, hasCDPMouseLeak=false. See DESIGN.md.

Run:  python -m own_stack.detector_check
"""
from __future__ import annotations

import asyncio
import json
import random
import re

from .engine import Engine

# fp-scanner checks that are known false positives on a normal modern Chrome -> not real own_stack leaks
KNOWN_FALSE_POSITIVES = {"WEBDRIVER"}


def summarize(groups: dict) -> tuple[int, int, list[str]]:
    """Flatten {group:{test:'OK'|'FAIL'}} -> (n_ok, n_real_fail, [real_fail names]). A FAIL whose test
    name is a known false positive is not counted as a real failure."""
    ok = fails = 0
    real = []
    for gname, tests in groups.items():
        if not isinstance(tests, dict):
            continue
        for tname, verdict in tests.items():
            if str(verdict).upper() == "OK":
                ok += 1
            else:
                if tname in KNOWN_FALSE_POSITIVES:
                    continue  # annotated, not a real leak
                fails += 1
                real.append(f"{gname}.{tname}={verdict}")
    return ok, fails, real


async def _eval_main(eng: Engine, expr: str):
    """Read a value from the MAIN world (page globals like window.cstlxp). Runtime.evaluate with no
    contextId; no Runtime.enable, so no stealth cost (verified: own_stack still scores
    isAutomatedWithCDP=false while using this). Used only to wait for the detector's own script to load."""
    res = await eng._send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
    return res.get("result", {}).get("value")


async def _read_json_el(eng: Engine, selector: str) -> dict | None:
    txt = await eng.eval_isolated(
        f"(function(){{var e=document.querySelector({json.dumps(selector)});return e?e.innerText:null;}})()")
    if not txt:
        return None
    try:
        return json.loads(txt)
    except Exception:
        return None


async def check_incolumitas(eng: Engine) -> None:
    r = await eng.goto("https://bot.incolumitas.com/", behavior=True, timeout=45, settle=3.0)
    print(f"\n[incolumitas] loaded ok={r.ok} status={r.status}")
    groups = {}
    det = await _read_json_el(eng, "#detection-tests")   # {intoli:{...}, fpscanner:{...}}
    if isinstance(det, dict):
        groups.update(det)
    new = await _read_json_el(eng, "#new-tests")
    if isinstance(new, dict):
        groups["newTests"] = new
    # Only a reading of the CORE suites is a verdict: a missing/empty suite -> fails==0 would otherwise
    # masquerade as PASS. Require intoli AND fp-scanner, both non-empty.
    if not (isinstance(det, dict) and det.get("intoli") and det.get("fpscanner")):
        print("  INCONCLUSIVE: core detection suites not read (page layout may have changed)")
        return
    ok, fails, real = summarize(groups)
    print(f"  OK={ok}  real-FAIL={fails}  (fp-scanner WEBDRIVER false-positive excluded)")
    print("  VERDICT:", "PASS (reads as a real browser)" if fails == 0 else f"LEAKS: {real}")


async def check_dbi_fingerprint(eng: Engine) -> None:
    r = await eng.goto("https://deviceandbrowserinfo.com/are_you_a_bot", behavior=True, timeout=45, settle=2.0)
    txt = await eng.eval_isolated("document.body.innerText")
    m = re.search(r'"isBot"\s*:\s*(true|false)', txt or "", re.I)
    human = "You are human" in (txt or "")
    print(f"\n[deviceandbrowserinfo/are_you_a_bot] loaded ok={r.ok} status={r.status}")
    if not r.ok or not txt or (not m and not human):
        # no page / no verdict rendered: inconclusive, NOT a detection
        print("  INCONCLUSIVE: no isBot verdict read (ok=%s)" % r.ok)
        return
    print("  isBot:", m.group(1) if m else "?", "| says-human:", human)
    print("  VERDICT:", "PASS" if (human or (m and m.group(1).lower() == "false")) else "FLAGGED")


_LF = ("var LF=(document.querySelector('input[type=password]')||{}).closest?"
       "document.querySelector('input[type=password]').closest('form'):null;")
_RECT_JS = r"""(function(){ %s
  if(!LF) return JSON.stringify({noform:true});
  LF.scrollIntoView({block:'center', behavior:'instant'});  // instant: no post-measure scroll animation
                                                            // (smooth scroll would move the fields under the click)
  function c(el){ if(!el) return null; var b=el.getBoundingClientRect();
    return {x:b.x+b.width/2, y:b.y+b.height/2, w:b.width, h:b.height}; }
  var email=LF.querySelector('input[type=email], input[name=email]')
         || LF.querySelector('input:not([type=password]):not([type=hidden]):not([type=submit])');
  return JSON.stringify({email:c(email), pw:c(LF.querySelector('input[type=password]')),
                         btn:c(LF.querySelector('button[type=submit], input[type=submit], button'))});
})()""" % _LF
_RESULT_JS = (r"""(function(){var j=document.querySelector('#jsonResult');"""
              r"""return j?j.textContent.trim():'';})()""")   # the server verdict JSON only (no body-text guessing)


def off_center(rect: dict) -> tuple[float, float]:
    """A human-plausible click point inside an element, kept well off the exact centre. Clicking a
    field's geometric centre (within 1-3px) is a bot tell the Castle collector flags
    (hasClicked*ExactCenter / *SmallMargin). Pure: unit-tested in _selfcheck."""
    cx, cy, w, h = rect["x"], rect["y"], rect["w"], rect["h"]
    ox = random.uniform(0.12, 0.38) * (w / 2) * random.choice([-1, 1])
    oy = random.uniform(0.15, 0.35) * (h / 2) * random.choice([-1, 1])
    if abs(ox) < 6:
        ox = 6.0 if ox >= 0 else -6.0
    if abs(oy) < 4:
        oy = 4.0 if oy >= 0 else -4.0
    return cx + ox, cy + oy


async def check_castle_behavioral(eng: Engine) -> None:
    """Full behavioural login on the Castle.io-backed test, driven by the engine itself: off-centre
    clicks + engine.type_text (real key events). Reads the server verdict. A real human clears
    suspiciousClientSideBehavior and a naive automated fill does not -- so this is the end-to-end proof
    that own_stack's motion + typing read as human. The password carries a special char (the field's
    pattern requires one), uppercase and '!' -> Shift held by type_text."""
    r = await eng.goto("https://deviceandbrowserinfo.com/are_you_a_bot_interactions",
                       behavior=False, timeout=45, settle=2.0)
    # wait for Castle's async script to load + bind the submit handler before interacting (a flat sleep
    # is not enough -- clicking Login before the handler is bound renders no verdict)
    for _ in range(12):
        if await _eval_main(eng, "typeof window.cstlxp") == "object":
            break
        await asyncio.sleep(1.0)
    print(f"\n[deviceandbrowserinfo/are_you_a_bot_interactions | Castle.io] loaded ok={r.ok} status={r.status}")
    try:
        rects = json.loads(await eng.eval_isolated(_RECT_JS))
    except Exception:
        rects = {}
    if rects.get("noform") or not all(rects.get(k) for k in ("email", "pw", "btn")):
        print("  INCONCLUSIVE: login form not found (page layout may have changed)")
        return
    if any(rects[k]["w"] < 12 or rects[k]["h"] < 8 for k in ("email", "pw", "btn")):
        print("  INCONCLUSIVE: a field is too small/hidden to click inside safely")
        return
    await eng.click(*off_center(rects["email"]))
    await asyncio.sleep(0.5)
    await eng.type_text("test.user@example.com")
    await asyncio.sleep(0.6)
    await eng.click(*off_center(rects["pw"]))
    await asyncio.sleep(0.4)
    await eng.type_text("Test123!")
    await asyncio.sleep(0.8)
    await eng.click(*off_center(rects["btn"]))
    full = {}
    for _ in range(12):
        await asyncio.sleep(1.5)
        raw = ""
        try:
            raw = await eng.eval_isolated(_RESULT_JS)      # the #jsonResult verdict JSON, or '' until rendered
        except Exception:
            raw = ""
        if raw:
            try:
                full = json.loads(raw)
            except Exception:
                full = {}
            break
    # verdict comes ONLY from the server's boolean isBot -- never from body text (a false PASS risk)
    if not isinstance(full.get("isBot"), bool):
        print("  INCONCLUSIVE: no verdict JSON rendered (submit may not have fired)")
        return
    det = full.get("details", {})
    print("  isBot:", full["isBot"],
          "| suspiciousClientSideBehavior:", det.get("suspiciousClientSideBehavior"),
          "| isAutomatedWithCDP:", det.get("isAutomatedWithCDP"),
          "| hasCDPMouseLeak:", det.get("hasCDPMouseLeak"))
    print("  VERDICT:", "FLAGGED (bot)" if full["isBot"] else "PASS (reads as human)")


async def main() -> None:
    # one real (headful, off-screen) browser per detector -- the strongest, most human posture
    async with Engine(hidden=True) as eng:
        await check_incolumitas(eng)
    async with Engine(hidden=True) as eng:
        await check_dbi_fingerprint(eng)
    async with Engine(hidden=True) as eng:
        await check_castle_behavioral(eng)


def _selfcheck() -> None:
    sample = {"intoli": {"userAgent": "OK", "webDriver": "OK"},
              "fpscanner": {"HEADCHR_UA": "OK", "WEBDRIVER": "FAIL"}}
    ok, fails, real = summarize(sample)
    assert ok == 3 and fails == 0 and real == [], (ok, fails, real)   # WEBDRIVER FAIL is excluded
    bad = {"fpscanner": {"HEADCHR_UA": "FAIL", "WEBDRIVER": "FAIL"}}
    ok, fails, real = summarize(bad)
    assert ok == 0 and fails == 1 and real == ["fpscanner.HEADCHR_UA=FAIL"], (ok, fails, real)
    # off_center never lands within 3px of the exact centre (the bot tell) yet stays inside the element.
    # Two rects: a wide field (exercises the oy clamp) and a small 20x20 (exercises the ox clamp).
    for rect in ({"x": 500.0, "y": 300.0, "w": 580.0, "h": 48.0}, {"x": 40.0, "y": 40.0, "w": 20.0, "h": 20.0}):
        for seed in range(300):
            random.seed(seed)
            px, py = off_center(rect)
            assert abs(px - rect["x"]) > 3 and abs(py - rect["y"]) > 3, (rect, seed, px, py)
            assert abs(px - rect["x"]) <= rect["w"] / 2 and abs(py - rect["y"]) <= rect["h"] / 2, (rect, seed, px, py)
    random.seed()
    print("detector_check self-check OK")


if __name__ == "__main__":
    import sys
    if "--selfcheck" in sys.argv:
        _selfcheck()
    else:
        asyncio.run(main())
