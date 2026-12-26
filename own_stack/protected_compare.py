"""Run own_stack over the EXACT protected set ACS uses (same fixtures, same seed, same scorer),
so the numbers sit next to ACS's canonical run. Lives in own_stack/ and imports the benchmark's
load_rows + score read-only; it never changes ACS code and never touches the live server.

    python own_stack/protected_compare.py --mode hidden   --out <folder>
    python own_stack/protected_compare.py --mode headless --out <folder>

A page PASSES iff score.protected is satisfied: HTTP 2xx AND the fixture's containsText is present
in the returned HTML (normalized) -- i.e. the expected text really came back. Writes <mode>.jsonl
(one line per URL) and prints a summary line with pass count, p50/p95 latency and peak RAM (this
process + every Chrome it spawned)."""
from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import os
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "benchmarks"
import sys
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(BENCH))

import run as bench_run        # noqa: E402  (load_rows + parse_fixtures; does NOT import acs)
import score as bench_score    # noqa: E402
from own_stack import crawl    # noqa: E402

CAP_S = 90          # same per-URL wall-clock limit as the ACS harness


def peak_rss_mb() -> float:
    import psutil
    me = psutil.Process()
    total = 0
    for p in [me, *me.children(recursive=True)]:
        try:
            total += p.memory_info().rss
        except psutil.Error:
            pass
    return total / 2 ** 20


class PeakSampler(threading.Thread):
    """Sample the process-tree RSS every 0.5 s on a daemon thread; keep the max."""
    daemon = True

    def __init__(self):
        super().__init__()
        self.peak = 0.0
        self._stop = threading.Event()

    def run(self):
        while not self._stop.wait(0.5):
            self.peak = max(self.peak, peak_rss_mb())

    def stop(self):
        self._stop.set()


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["headless", "hidden"], default="hidden")
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--ids", help="comma-separated fixture ids to run only (fast targeted re-run)")
    ap.add_argument("--proxy", help="proxy for every fetch, e.g. socks5h://127.0.0.1:9050 for Tor")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    from own_stack import sweep
    sweep.sweep_profiles()   # reclaim profiles leaked by a previously hard-killed run (safe: age-gated)
    rows = bench_run.load_rows("protected", args.n, args.seed)
    only = {s.strip() for s in args.ids.split(",")} if args.ids else None
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    raw = out / "raw" / args.mode
    raw.mkdir(parents=True, exist_ok=True)
    log = out / f"{args.mode}.jsonl"
    done = set()
    if log.exists():
        done = {json.loads(l)["i"] for l in log.read_text(encoding="utf-8").splitlines() if l.strip()}

    sampler = PeakSampler()
    sampler.start()
    sem = asyncio.Semaphore(args.concurrency)
    hidden = args.mode == "hidden"

    async def one(i: int, row: dict):
        if only is not None:
            if row["id"] not in only:   # targeted run: only the named rows, and ALWAYS re-run them
                return                  # (a "targeted re-run" that silently skipped logged rows was
        elif i in done:                 # the integrity bug; proxy/seed changes must not reuse old rows)
            return
        async with sem:
            t0 = time.monotonic()
            try:
                res = await asyncio.wait_for(
                    crawl.fetch(row["url"], hidden=hidden, proxy=args.proxy, reuse_session=False,
                                timeout=min(CAP_S, 45)), CAP_S)   # stateless: each run is reproducible
                status, html, layer, esc, err = res.status, res.html, res.layer, res.escalated, res.error
            except asyncio.TimeoutError:
                status, html, layer, esc, err = None, "", "timeout", False, f"timeout after {CAP_S}s"
            except Exception as e:
                status, html, layer, esc, err = None, "", "error", False, f"{type(e).__name__}: {e}"[:300]
            ms = int((time.monotonic() - t0) * 1000)
            passed = bench_score.protected(row["expected"], status, html)["passed"]
            with gzip.open(raw / f"{i}.html.gz", "wt", encoding="utf-8", errors="replace") as f:
                f.write(html or "")      # kept for offline re-scoring / diagnosis, no re-fetch
            rec = {"i": i, "id": row["id"], "url": row["url"], "mode": args.mode, "pass": passed,
                   "status": status, "latency_ms": ms, "layer": layer, "escalated": esc,
                   "error": err, "content_length": len(html or ""), "proxy": args.proxy or None}
            with log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
            print(f"[{args.mode}] {i + 1}/{len(rows)} {ms/1000:5.1f}s "
                  f"status={status} pass={passed} layer={layer} {(err or '')[:50]}", flush=True)

    await asyncio.gather(*(one(i, r) for i, r in enumerate(rows)))
    sampler.stop()

    # Dedup by row index, last line wins: a re-run (e.g. --ids, or a new --proxy) appends fresh lines,
    # and only the latest result for each row should be counted -- never both.
    by_i = {}
    for l in log.read_text(encoding="utf-8").splitlines():
        if l.strip():
            r = json.loads(l); by_i[r["i"]] = r
    recs = sorted(by_i.values(), key=lambda r: r["i"])
    npass = sum(r["pass"] for r in recs)
    lat = sorted(r["latency_ms"] / 1000 for r in recs)
    p50 = bench_score.percentile(lat, .5)
    p95 = bench_score.percentile(lat, .95)
    summary = {"mode": args.mode, "n": len(recs), "of_rows": len(rows), "passed": npass,
               "proxy": args.proxy or None, "p50_s": p50, "p95_s": p95,
               "peak_mb": round(sampler.peak), "passed_ids": sorted(r["id"] for r in recs if r["pass"])}
    (out / f"{args.mode}.summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\n{args.mode}: {npass}/{len(recs)} passed, p50 {p50}s, p95 {p95}s, peak {sampler.peak:.0f} MB")


if __name__ == "__main__":
    asyncio.run(main())
