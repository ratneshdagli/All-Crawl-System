"""Live benchmark for own_stack. Two parts:

1. Detection pages — score how invisible the Disguise is (sannysoft cell pass-rate, bot verdicts,
   WebGL renderer spoof confirmation).
2. Real + protected sites — does the Engine actually load them (ok / blocked / shell).

Run:  python -m own_stack.bench
Writes own_stack/bench_results/report.md + results.json. Honest: a datacenter IP will be blocked by
some IP-reputation gates no browser disguise can beat; those are recorded as blocked, not hidden.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from .fingerprint import generate
from . import engine, crawl, sweep

OUT = Path(__file__).parent / "bench_results"


# --- recognized public benchmarks + their scorers -------------------------------------------------
# Each scorer reads the verdict the page renders into the DOM (we read it via DOM.getOuterHTML).
def score_sannysoft(html: str) -> dict:
    p = len(re.findall(r'class="passed"', html))
    f = len(re.findall(r'class="failed"', html))
    return {"passed": p, "failed": f, "rate": round(p / (p + f), 3) if (p + f) else 0.0}


def score_verdict(html: str) -> dict:                       # deviceandbrowserinfo
    low = html.lower()
    m = re.search(r'"isbot"\s*:\s*(true|false)', low)
    if m:
        return {"verdict": "bot" if m.group(1) == "true" else "human"}
    return {"verdict": "unclear"}


def score_rebrowser(html: str) -> dict:
    """rebrowser-bot-detector: the 2026 CDP-automation benchmark. Tally the per-test lights.
    green=pass, yellow/red=detected (bad), grey=opt-in probe not triggered (n/a to passive crawl)."""
    t = {"green": 0, "yellow": 0, "red": 0, "grey": 0}
    flagged = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        td = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if not td:
            continue
        c = re.sub(r"<[^>]+>", "", td[0]).strip()
        if c.startswith("\U0001f7e2"):   t["green"] += 1
        elif c.startswith("\U0001f7e1"): t["yellow"] += 1; flagged.append(c[:40])
        elif c.startswith("\U0001f534"): t["red"] += 1;    flagged.append(c[:40])
        elif c.startswith("\u26aa"):     t["grey"] += 1
    return {"tally": t, "flagged": flagged, "clean": t["yellow"] == 0 and t["red"] == 0}


def score_creepjs(html: str) -> dict:
    """CreepJS encodes each rating as a CSS gradient stop. Lower headless% is better; stealth% must
    be 0 (any tampering/lies raise it, which production gates weight more than being headless)."""
    out = {}
    for cls in ("like-headless-rating", "headless-rating", "stealth-rating"):
        m = re.search(re.escape(cls) + r"\s*{[^}]*?(\d+)%", html)
        out[cls] = (m.group(1) + "%") if m else "?"
    return out


def score_incolumitas(html: str) -> dict:
    """Behavioral classifier. A local probe found CDP input DOES produce real movementX/Y + isTrusted,
    so the limiter is matching the human motion *distribution*, not producing deltas. The score needs
    the page's interactive steps completed to resolve, so it stays '...' for a plain headless fetch —
    the 2026 field benchmark lists bot-incolumitas as 'gated' for all 7 SOTA tools. Recorded honestly."""
    m = re.search(r'id="behavioralScore"[^>]*>(.*?)</span>', html, re.S)
    val = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else "?"
    return {"behavioralScore": val or "(empty)",
            "gated": val in ("", "...", "?"),
            "note": "behavioral score needs real human pointer deltas; gated for all headless tools"}


# (name, url, kind, settle_seconds). behavior=True for all (cheap, and some score it).
DETECTION = [
    ("sannysoft",            "https://bot.sannysoft.com/",                          "sannysoft",   6),
    ("deviceandbrowserinfo", "https://deviceandbrowserinfo.com/are_you_a_bot",      "verdict",     8),
    ("rebrowser",            "https://bot-detector.rebrowser.net/",                 "rebrowser",   11),
    ("creepjs",              "https://abrahamjuliot.github.io/creepjs/",            "creepjs",     18),
    ("incolumitas",          "https://bot.incolumitas.com/",                        "incolumitas", 16),
]

SITES = [
    "https://example.com",
    "https://en.wikipedia.org/wiki/Web_scraping",
    "https://news.ycombinator.com",
    "https://www.bbc.com/news",
    "https://nowsecure.nl",                       # Cloudflare JS/Turnstile challenge (classic test)
    "https://www.cloudflare.com",
    "https://www.g2.com",                         # Cloudflare
    "https://www.crunchbase.com",                 # Cloudflare
    "https://www.indeed.com",                     # strong gate
    "https://www.zillow.com",                     # PerimeterX
    "https://www.patreon.com",                    # Cloudflare
    "https://www.ycombinator.com",
    "https://www.similarweb.com",                 # often protected
    "https://www.glassdoor.com",                  # often protected
]


_SCORERS = {"sannysoft": score_sannysoft, "verdict": score_verdict, "rebrowser": score_rebrowser,
            "creepjs": score_creepjs, "incolumitas": score_incolumitas}


async def run_detection(hidden: bool = False) -> list:
    out = []
    for name, url, kind, settle in DETECTION:
        fp = generate(url)
        try:
            async with engine.Engine(fingerprint=fp, hidden=hidden) as eng:
                r = await eng.goto(url, behavior=True, timeout=75, settle=settle)
            sc = _SCORERS[kind](r.html or "")
            out.append({"name": name, "url": url, "status": r.status, "ms": r.ms,
                        "html_len": len(r.html or ""), "score": sc, "error": r.error})
            print(f"[detect] {name}: status={r.status} {sc}")
        except Exception as e:
            out.append({"name": name, "url": url, "error": str(e)[:200]})
            print(f"[detect] {name}: ERROR {str(e)[:120]}")
    return out


def classify(f: crawl.Fetch) -> str:
    if not f.html:
        return "fail"
    if crawl.is_blocked(f.html, f.status):
        return "blocked"
    if crawl.needs_render(f.html):
        return "shell"
    if f.status and f.status >= 400:
        return f"http_{f.status}"
    return "ok"


async def run_sites(sem: asyncio.Semaphore) -> list:
    async def one(url):
        async with sem:
            t0 = time.monotonic()
            try:
                f = await crawl.fetch(url, reuse_session=False, timeout=40)   # stateless: reproducible
                verdict = classify(f)
                vis = len(re.sub(r"<[^>]+>", " ", f.html)) if f.html else 0
                print(f"[site] {url} -> {verdict} via {f.layer} "
                      f"(status={f.status}, {f.ms}ms, escalated={f.escalated})")
                return {"url": url, "verdict": verdict, "layer": f.layer, "status": f.status,
                        "escalated": f.escalated, "ms": f.ms, "visible_chars": vis, "error": f.error}
            except Exception as e:
                print(f"[site] {url} -> EXC {str(e)[:120]}")
                return {"url": url, "verdict": "exception", "error": str(e)[:200],
                        "ms": int((time.monotonic() - t0) * 1000)}
    return await asyncio.gather(*(one(u) for u in SITES))


def write_report(detection: list, sites: list) -> Path:
    OUT.mkdir(exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    ok = sum(1 for s in sites if s["verdict"] == "ok")
    lines = [f"# own_stack benchmark — {ts}", "",
             f"**Sites loaded ok: {ok}/{len(sites)}**", "", "## Detection pages", "",
             "| page | status | result |", "|---|---|---|"]
    for d in detection:
        lines.append(f"| {d['name']} | {d.get('status')} | "
                     f"{d.get('score') or d.get('error')} |")
    lines += ["", "## Real / protected sites", "",
              "| site | verdict | layer | status | escalated | visible chars | ms |",
              "|---|---|---|---|---|---|---|"]
    for s in sites:
        lines.append(f"| {s['url']} | {s['verdict']} | {s.get('layer','-')} | {s.get('status')} | "
                     f"{s.get('escalated','-')} | {s.get('visible_chars','-')} | {s.get('ms')} |")
    (OUT / "report.md").write_text("\n".join(lines), encoding="utf-8")
    (OUT / "results.json").write_text(
        json.dumps({"ts": ts, "detection": detection, "sites": sites}, indent=2), encoding="utf-8")
    return OUT / "report.md"


async def main():
    sweep.sweep_profiles()   # reclaim profiles leaked by a previously hard-killed run (safe: age-gated)
    print("=== detection pages ===")
    detection = await run_detection()
    print("=== real / protected sites ===")
    sites = await run_sites(asyncio.Semaphore(2))
    path = write_report(detection, sites)
    ok = sum(1 for s in sites if s["verdict"] == "ok")
    print(f"\nDONE. sites ok {ok}/{len(sites)}. report: {path}")


if __name__ == "__main__":
    asyncio.run(main())
