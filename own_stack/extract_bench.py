"""Score own_stack's extraction layer on the Scrapinghub article-extraction benchmark (181 pages,
36 published extractors), using the benchmark's OWN loader and scorer -- so own_stack's number sits
directly next to trafilatura, ACS and the rest. Standalone: reads benchmarks/ read-only, never edits
it, and does not import acs (the ACS rows are read from the benchmark's saved summary.json).

    python own_stack/extract_bench.py
Writes own_stack/bench_results/extraction/report.md + summary.json.
"""
from __future__ import annotations

import gzip
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "benchmarks"
sys.path[:0] = [str(ROOT), str(BENCH), str(BENCH / "third_party")]

import extraction            # benchmarks/extraction.py (stdlib-only at import; no acs loaded)  # noqa: E402
import article_evaluate as ev  # benchmarks/third_party  # noqa: E402
from own_stack.extract import extract as own_extract  # noqa: E402

OUT = Path(__file__).resolve().parent / "bench_results" / "extraction"
N_BOOT = 1000


def own_predictions(truth: dict, data: Path):
    pred, spent = {}, 0.0
    for key, item in truth.items():
        with gzip.open(data / "html" / f"{key}.html.gz", "rb") as f:   # raw bytes: let trafilatura detect encoding
            html = f.read()
        url = item.get("url") or "http://example.com/"
        t0 = time.perf_counter()
        body = extraction.unlinked(own_extract(html, url, fmt="text"))   # defaults: ensemble (dev-selected), clean
        spent += time.perf_counter() - t0
        pred[key] = {"articleBody": body}
    return pred, spent / max(len(truth), 1) * 1000.0


def main() -> None:
    data = extraction.fetch_data()
    truth = ev.load_json(data / "ground-truth.json")

    # own_stack's dev-selected config (ensemble), scored by the benchmark's own evaluate()
    random.seed(extraction.random_seed)
    pred, ms = own_predictions(truth, data)
    sc = ev.evaluate(truth, pred, N_BOOT)
    own = {"own_stack text (ensemble, dev-selected)":
           {"f1": sc["f1"], "precision": sc["precision"], "recall": sc["recall"],
            "f1_std": sc.get("f1_std", 0.0), "ms_per_page": round(ms, 1)}}

    # published + ACS rows, read-only from the benchmark's saved summary
    published = json.loads((BENCH / "results" / "extraction" / "summary.json").read_text(encoding="utf-8"))

    merged = {**published, **own}
    order = sorted(merged, key=lambda n: -merged[n]["f1"])

    lines = ["# own_stack extraction vs the field -- Scrapinghub article-extraction benchmark",
             "",
             f"181 saved pages, the benchmark's own scorer (4-word shingles, F1). Published rows are the "
             f"repository's; **own_stack** and the ACS rows were produced on this machine.",
             "",
             "| Rank | Extractor | F1 | Precision | Recall |",
             "|---|---|---|---|---|"]
    rank = 0
    for n in order:
        r = merged[n]
        mark = "**" if ("own_stack" in n or "ACS" in n) else ""
        bare = "without the headline" in n
        rank += 0 if bare else 1
        label = f"{mark}{n}{mark}"
        std = r.get("f1_std", 0.0)
        lines.append(f"| {'-' if bare else rank} | {label} | {r['f1']:.3f} ± {std:.3f} | "
                     f"{r['precision']:.3f} | {r['recall']:.3f} |")
    best = max(own, key=lambda n: own[n]["f1"])
    lines += ["", f"own_stack best: **{best}** at F1 {own[best]['f1']:.3f} "
                  f"({own[best]['ms_per_page']} ms/page). trafilatura (open SOTA) = "
                  f"{published.get('trafilatura', {}).get('f1', 0):.3f}; "
                  f"ACS text = {published.get('ACS text', {}).get('f1', 0):.3f}."]

    OUT.mkdir(parents=True, exist_ok=True)
    body = "\n".join(lines) + "\n"
    (OUT / "report.md").write_text(body, encoding="utf-8")
    (OUT / "summary.json").write_text(json.dumps(merged, indent=2), encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(body)


if __name__ == "__main__":
    main()
