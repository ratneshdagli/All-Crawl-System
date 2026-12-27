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
    is no free behavioral score there any more. The Castle.io-backed behavioral test at
    deviceandbrowserinfo.com/are_you_a_bot_interactions does work; see DESIGN.md for that measured
    result (own_stack passes every hard CDP/automation signal incl. hasCDPMouseLeak=false).

Run:  python -m own_stack.detector_check
"""
from __future__ import annotations

import asyncio
import json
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


async def main() -> None:
    # one real (headful, off-screen) browser per detector -- the strongest, most human posture
    async with Engine(hidden=True) as eng:
        await check_incolumitas(eng)
    async with Engine(hidden=True) as eng:
        await check_dbi_fingerprint(eng)


def _selfcheck() -> None:
    sample = {"intoli": {"userAgent": "OK", "webDriver": "OK"},
              "fpscanner": {"HEADCHR_UA": "OK", "WEBDRIVER": "FAIL"}}
    ok, fails, real = summarize(sample)
    assert ok == 3 and fails == 0 and real == [], (ok, fails, real)   # WEBDRIVER FAIL is excluded
    bad = {"fpscanner": {"HEADCHR_UA": "FAIL", "WEBDRIVER": "FAIL"}}
    ok, fails, real = summarize(bad)
    assert ok == 0 and fails == 1 and real == ["fpscanner.HEADCHR_UA=FAIL"], (ok, fails, real)
    print("detector_check self-check OK")


if __name__ == "__main__":
    import sys
    if "--selfcheck" in sys.argv:
        _selfcheck()
    else:
        asyncio.run(main())
