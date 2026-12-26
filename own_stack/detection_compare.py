"""Run the 5 recognized bot-detection benchmarks in BOTH modes (headless vs hidden/off-screen headful)
and lay the key signal from each side by side. The point: confirm hidden mode drops CreepJS "headless"
toward 0 (the one metric new-headless can't clear) WITHOUT regressing sannysoft / rebrowser / dabi.

    python own_stack/detection_compare.py
Writes own_stack/bench_results/detection-compare.md + .json."""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from own_stack import bench

OUT = bench.OUT


def key_signal(d: dict) -> str:
    """One-line headline per page from its scorer output."""
    if d.get("error"):
        return f"ERROR {d['error'][:40]}"
    s = d.get("score") or {}
    name = d["name"]
    if name == "sannysoft":
        return f"{s.get('passed')} pass / {s.get('failed')} fail"
    if name == "deviceandbrowserinfo":
        return s.get("verdict", "?")
    if name == "rebrowser":
        t = s.get("tally", {})
        return f"{t.get('green',0)}🟢 {t.get('yellow',0)}🟡 {t.get('red',0)}🔴 | clean={s.get('clean')}"
    if name == "creepjs":
        return (f"headless={s.get('headless-rating','?')} "
                f"like-headless={s.get('like-headless-rating','?')} stealth={s.get('stealth-rating','?')}")
    if name == "incolumitas":
        return f"behavioral={s.get('behavioralScore','?')} gated={s.get('gated')}"
    return str(s)


async def main() -> None:
    with __import__("contextlib").suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Windows console is cp1252; emoji
    results = {}
    for mode, hidden in [("headless", False), ("hidden", True)]:
        print(f"=== {mode} ===")
        results[mode] = await bench.run_detection(hidden=hidden)

    by = {m: {d["name"]: d for d in results[m]} for m in results}
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [f"# own_stack detection benchmarks — headless vs hidden ({ts})", "",
             "Hidden = real (non-headless) Chrome parked off-screen. Same fingerprint/behavior otherwise.",
             "", "| benchmark | headless | hidden |", "|---|---|---|"]
    for name, *_ in bench.DETECTION:
        lines.append(f"| {name} | {key_signal(by['headless'][name])} | {key_signal(by['hidden'][name])} |")
    (OUT).mkdir(exist_ok=True)
    (OUT / "detection-compare.md").write_text("\n".join(lines), encoding="utf-8")
    (OUT / "detection-compare.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("\n" + "\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main())
