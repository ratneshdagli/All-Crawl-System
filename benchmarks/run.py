"""Run the ACS benchmark: the same URLs, one engine at a time, each in its own process so its memory can be measured.

    python benchmarks/run.py --suite quality --n 100 --engines httpx,playwright,acs
    python benchmarks/run.py --suite protected --engines httpx,playwright,acs
    python benchmarks/report.py benchmarks/results/<run folder>

Datasets are downloaded once, at a fixed revision, into benchmarks/data/ (not committed).
Re-running with the same --out folder continues where it stopped."""
import argparse
import asyncio
import csv
import gzip
import json
import os
import platform
import random
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

QUALITY_URL = ("https://huggingface.co/datasets/firecrawl/scrape-content-dataset-v1/resolve/"
               "aad2b002cd74147236ee6fb4fd7e2bcf28955c3c/1-0-0.csv")
PROTECTED_URL = ("https://raw.githubusercontent.com/usestring/web-data-frontier-benchmark/"
                 "{rev}/src/tests.const.ts")
PROTECTED_REV = "main"
# LexBench-Web-Fetch v5 (Apache-2.0): 532 live tasks, each with its own acceptance contract, judged by Webstone's scorer
LEXBENCH_URL = ("https://huggingface.co/datasets/Lexmount/LexBench-Web-Fetch/resolve/"
                "01a9cb9a4328d63b078b743762a8486b12599776/definitions/evaluation/category-balanced/dataset.json")
CAP_S = 90          # wall-clock limit for one URL, the same for every engine


def _download(url: str, to: Path) -> Path:
    if not to.exists():
        to.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "acs-benchmark"}), timeout=600) as r:
            to.write_bytes(r.read())
    return to


def parse_fixtures(ts: str) -> list:
    """name / url / containsText out of the frontier benchmark's TypeScript fixture list."""
    out = []
    for block in re.split(r"\n\s*\{\s*\n", ts):
        url = re.search(r'\burl:\s*\n?\s*("(?:[^"\\]|\\.)*")', block)
        name = re.search(r'\bname:\s*("(?:[^"\\]|\\.)*")', block)
        if not (url and name):
            continue
        text = re.search(r'\bcontainsText:\s*\n?\s*("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')', block)
        expected = ""
        if text:
            raw = text.group(1)
            expected = json.loads(raw) if raw[0] == '"' else raw[1:-1].replace("\\'", "'")
        out.append({"id": json.loads(name.group(1)), "url": json.loads(url.group(1)), "expected": expected})
    return out


def load_rows(suite: str, n: int, seed: int) -> list:
    if suite == "quality":
        path = _download(QUALITY_URL, HERE / "data" / "scrape-content-v1.csv")
        csv.field_size_limit(10 ** 8)
        with path.open(encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f) if (r.get("truth_text") or "").strip()]   # pages with ground truth
    elif suite == "public":   # the rows other tools publish numbers for: the first 1,000, in order (see public_score.mjs)
        path = _download(QUALITY_URL, HERE / "data" / "scrape-content-v1.csv")
        csv.field_size_limit(10 ** 8)
        with path.open(encoding="utf-8") as f:
            return [r for r in list(csv.DictReader(f))[:n or 1000] if not (r.get("error") or "").strip()]
    elif suite == "india":   # our own list of public Indian sites (india.csv), scored like "protected" on visible text
        with (HERE / "india.csv").open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    elif suite == "lexbench":
        cases = json.loads(_download(LEXBENCH_URL, HERE / "data" / "lexbench-v5.json").read_text(encoding="utf-8"))["cases"]
        rows = [{"id": c["id"], "url": c["url"]} for c in cases]
        if seed in (0, 1):  # only tasks no earlier run of ours used (the first 100 of seeds 7, 11, 23; 1 also skips 0's)
            used = {r["id"] for s in (7, 11, 23, 0)[:3 + seed] for r in load_rows(suite, 100, s)}
            rows = [r for r in rows if r["id"] not in used]
    else:
        rows = parse_fixtures(_download(PROTECTED_URL.format(rev=PROTECTED_REV), HERE / "data" / "frontier.ts")
                              .read_text(encoding="utf-8"))
    random.Random(seed).shuffle(rows)
    return rows[:n] if n else rows


async def worker(args) -> None:
    """Child process: one engine over all rows, one line of JSON per URL, pages kept gzipped for re-scoring."""
    import acs  # noqa: F401  (same .env and packages as the live server, for every engine)
    import engines
    from acs.layers import chrome_layer
    if args.engine not in ("acs_chrome", "acs:chrome"):   # the owner's Chrome only when asked for by name: it opens tabs and has their logins
        chrome_layer.REST = "http://127.0.0.1:9"
    rows = load_rows(args.suite, args.n, args.seed)
    out = Path(args.out)
    log = out / f"{args.engine.replace(':', '-')}.jsonl"
    raw = out / "raw" / args.engine.replace(":", "-")
    raw.mkdir(parents=True, exist_ok=True)
    done = set()
    if log.exists():
        done = {(json.loads(l)["id"], json.loads(l)["pass"]) for l in log.read_text(encoding="utf-8").splitlines() if l}
    fetch, close = await engines.opener(args.engine)()
    sem = asyncio.Semaphore(args.concurrency)

    async def one(i, row, n_pass):
        if (row["id"], n_pass) in done:
            return
        async with sem:
            t0 = time.monotonic()
            try:
                res = await asyncio.wait_for(fetch(row["url"]), CAP_S)
            except asyncio.TimeoutError:
                res = {"error": f"timeout after {CAP_S}s"}
            except Exception as e:
                res = {"error": f"{type(e).__name__}: {e}"[:300]}
            ms = int((time.monotonic() - t0) * 1000)
            page = {"html": res.pop("html", ""), "markdown": res.pop("markdown", None)}
            with gzip.open(raw / f"{i}.json.gz", "wt", encoding="utf-8", errors="replace") as f:
                json.dump(page, f)
            rec = {"i": i, "id": row["id"], "url": row["url"], "engine": args.engine, "pass": n_pass,
                   "latency_ms": ms, "status": res.get("status"), "error": res.get("error"),
                   "final_layer": res.get("final_layer"), "layers_tried": res.get("layers_tried", []),
                   "content_length": len(page["html"])}
            with log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
            print(f"[{args.engine}] {i + 1}/{len(rows)} {ms / 1000:5.1f}s status={rec['status']} "
                  f"{(rec['error'] or '')[:60]}", flush=True)

    try:
        passes = args.passes if args.engine.startswith("acs") else 1     # only ACS remembers sites
        for n_pass in range(1, passes + 1):
            await asyncio.gather(*(one(i, r, n_pass) for i, r in enumerate(rows)))
            if hasattr(fetch, "forget"):
                fetch.forget()
    finally:
        await close()


def tree_mb(proc) -> float:
    """Resident memory of a process and everything it started (browsers included)."""
    import psutil
    total = 0
    for p in [proc, *proc.children(recursive=True)]:
        try:
            total += p.memory_info().rss
        except psutil.Error:
            pass
    return total / 2 ** 20


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--suite", choices=["quality", "protected", "lexbench", "public", "india"], default="quality")
    ap.add_argument("--engines", default="httpx,curl_cffi,playwright,acs")
    ap.add_argument("--n", type=int, default=100, help="URLs to sample (0 = all; public: first rows)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--passes", type=int, default=1, help="2 = run again with ACS's domain memory warm")
    ap.add_argument("--out")
    ap.add_argument("--engine", help=argparse.SUPPRESS)      # set in the child process
    args = ap.parse_args()
    if args.engine:
        asyncio.run(worker(args))
        return

    import psutil
    out = Path(args.out or HERE / "results" / f"{args.suite}-{time.strftime('%Y%m%d-%H%M')}")
    out.mkdir(parents=True, exist_ok=True)
    load_rows(args.suite, args.n, args.seed)     # download before any engine is timed
    meta_file = out / "meta.json"
    meta = json.loads(meta_file.read_text()) if meta_file.exists() else {
        "suite": args.suite, "n": args.n, "seed": args.seed, "concurrency": args.concurrency, "cap_s": CAP_S,
        "date": time.strftime("%Y-%m-%d"), "platform": platform.platform(), "python": platform.python_version(),
        "cpus": psutil.cpu_count(), "ram_gb": round(psutil.virtual_memory().total / 2 ** 30, 1), "engines": {}}
    for name in [e.strip() for e in args.engines.split(",") if e.strip()]:
        cmd = [sys.executable, str(Path(__file__).resolve()), "--engine", name, "--out", str(out),
               "--suite", args.suite, "--n", str(args.n), "--seed", str(args.seed),
               "--concurrency", str(args.concurrency), "--passes", str(args.passes)]
        t0, peak = time.monotonic(), 0.0
        with (out / f"{name.replace(':', '-')}.log").open("a", encoding="utf-8") as lf:
            child = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, cwd=ROOT,
                                     env={**os.environ, "PYTHONUTF8": "1",
                                          # a throwaway database and log folder: the live ACS is not touched
                                          "ACS_DB": str(out / "state" / f"{name.replace(':', '-')}.db"),
                                          "ACS_LOG_DIR": str(out / "state" / "logs")})
            proc = psutil.Process(child.pid)
            while child.poll() is None:
                try:
                    peak = max(peak, tree_mb(proc))
                except psutil.Error:
                    pass
                time.sleep(0.5)
        meta["engines"][name] = {"peak_mb": round(peak), "wall_s": round(time.monotonic() - t0),
                                 "exit": child.returncode}
        meta_file.write_text(json.dumps(meta, indent=2))
        print(f"{name}: exit {child.returncode}, peak {peak:.0f} MB, {time.monotonic() - t0:.0f}s", flush=True)
    print(f"\nResults in {out}\nNext: python benchmarks/report.py \"{out}\"")


if __name__ == "__main__":
    main()
