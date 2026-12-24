"""Turn a run folder into report.md, results.csv, summary.json and report.html.   python benchmarks/report.py <folder>"""
import csv
import gzip
import json
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run      # noqa: E402
import score    # noqa: E402


def records(out: Path, engine: str) -> list:
    f = out / f"{engine.replace(':', '-')}.jsonl"
    seen = {}
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                seen[(r["i"], r["pass"])] = r       # a resumed run: the last attempt counts
    return list(seen.values())


def grade(out: Path, meta: dict, rows: list, rec: dict) -> dict:
    path = out / "raw" / rec["engine"].replace(":", "-") / f"{rec['i']}.json.gz"
    page = {"html": "", "markdown": None}
    if path.exists() and rec["pass"] == 1:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            page = json.load(f)
    row = rows[rec["i"]]
    if meta["suite"] == "india":
        return score.protected(row["expected"], rec["status"], score.html_to_text(page["html"]))
    if meta["suite"] == "protected":
        return score.protected(row["expected"], rec["status"], page["html"])
    g = score.quality(row, rec["status"], rec["error"], page["html"], score.html_to_text(page["html"]))
    if page["markdown"] is not None:
        md = score.quality(row, rec["status"], rec["error"], page["markdown"], score.strip_markdown(page["markdown"]))
        g.update({"md_recall": md["recall"], "md_f1": md["f1"], "md_noise": md["noise"],
                  "md_words": len(score.tokenize(page["markdown"]))})
    return g


def lexbench_verdicts(out: Path) -> dict:
    """Webstone's own scorer, run in a throwaway environment so it never touches the one ACS runs in."""
    target = out / "lexbench_verdicts.json"
    newest = max(p.stat().st_mtime for p in out.glob("*.jsonl"))
    if not target.exists() or target.stat().st_mtime < newest:      # scoring is slow: only when records changed
        uv = shutil.which("uv")
        if not uv:
            sys.exit("Scoring LexBench needs uv (https://docs.astral.sh/uv/): pip install uv")
        subprocess.run([uv, "run", "-q", "--no-project", "--with", "webstone==0.12.0", "--with", "lxml", "python",
                        str(HERE / "lexbench_score.py"), str(out), str(HERE / "data" / "lexbench-v5.json")], check=True)
    return json.loads(target.read_text(encoding="utf-8"))


def pct(x, n):
    return f"{100 * x / n:.1f}%" if n else "-"


def summarize(out: Path) -> tuple:
    meta = json.loads((out / "meta.json").read_text())
    rows = run.load_rows(meta["suite"], meta["n"], meta["seed"])
    summary, flat = {}, []
    verdicts = lexbench_verdicts(out) if meta["suite"] == "lexbench" else {}
    for engine, info in meta["engines"].items():
        recs = records(out, engine)
        first = [r for r in recs if r["pass"] == 1]
        for r in first:
            if meta["suite"] == "lexbench":
                v = verdicts.get(engine, {}).get(str(r["id"]), {})
                r.update({"category": v.get("category"), "request_ok": bool(v.get("request_ok")),
                          "passed": bool(v.get("result", {}).get("content_pass"))})
            else:
                r.update(grade(out, meta, rows, r))
        n = len(first)
        lat = [r["latency_ms"] / 1000 for r in first]
        s = {"n": n, "expected_n": len(rows), "p50_s": score.percentile(lat, .5), "p95_s": score.percentile(lat, .95),
             "mean_s": round(sum(lat) / n, 2) if n else None, "peak_mb": info.get("peak_mb")}
        if meta["suite"] == "quality":
            for key in ("success", "cov10", "cov50", "noise"):
                s[key] = sum(bool(r[key]) for r in first)
            for key in ("recall", "precision", "f1"):
                s[key] = round(sum(r[key] for r in first) / n, 3) if n else 0
            md = [r for r in first if "md_f1" in r]
            if md:      # pages with no output count as zero, like every other metric
                s["md_recall"] = round(sum(r["md_recall"] for r in md) / n, 3)
                s["md_f1"] = round(sum(r["md_f1"] for r in md) / n, 3)
                s["md_noise"] = sum(r["md_noise"] for r in md)
                s["md_words"] = score.percentile([r["md_words"] for r in md if r["md_words"]], .5)
        elif meta["suite"] == "lexbench":
            s["pass"] = sum(r["passed"] for r in first)
            s["request_ok"] = sum(r["request_ok"] for r in first)
            cats = Counter(r["category"] for r in first)
            s["by_category"] = {c: [sum(r["passed"] for r in first if r["category"] == c), k] for c, k in cats.items()}
        else:
            s["pass"] = sum(r["passed"] for r in first)
        winners = Counter(r["final_layer"].split("+")[0] for r in first if r.get("final_layer"))
        if winners:
            tried = [r for r in first if len(r.get("layers_tried") or []) > 1]
            s["layers"] = dict(winners.most_common())
            s["first_layer_failed"] = len(tried)
            s["recovered"] = sum(1 for r in tried if r.get("final_layer"))
        warm = [r["latency_ms"] / 1000 for r in recs if r["pass"] == 2]
        if warm:
            s["warm_p50_s"], s["warm_p95_s"] = score.percentile(warm, .5), score.percentile(warm, .95)
        summary[engine] = s
        flat += first
    return meta, summary, flat


def table(meta: dict, summary: dict) -> str:
    def cell(v):
        return "-" if v is None else v

    if meta["suite"] == "quality":
        order = sorted(summary, key=lambda e: (-summary[e]["cov50"], summary[e]["p50_s"] or 0))
        lines = ["| Engine | Coverage (≥10 %) | Coverage (≥50 %) | Recall | F1 | p50 | p95 | Peak RAM |",
                 "|---|---|---|---|---|---|---|---|"]
        for e in order:
            s = summary[e]
            lines.append(f"| {e} | {pct(s['cov10'], s['n'])} | {pct(s['cov50'], s['n'])} | {s['recall']:.3f} | "
                         f"{s['f1']:.3f} | {cell(s['p50_s'])} s | {cell(s['p95_s'])} s | {cell(s['peak_mb'])} MB |")
        md = [e for e in order if "md_f1" in summary[e]]
        if md:
            lines += ["", "**The clean markdown each tool hands an agent** (only tools that produce it):", "",
                      "| Engine | Recall | F1 | Pages where the nav/footer snippet leaked in | Median words |",
                      "|---|---|---|---|---|"]
            for e in md:
                s = summary[e]
                lines.append(f"| {e} | {s['md_recall']:.3f} | {s['md_f1']:.3f} | {pct(s['md_noise'], s['n'])} | "
                             f"{cell(s['md_words'])} |")
    elif meta["suite"] == "lexbench":
        order = sorted(summary, key=lambda e: -summary[e]["pass"])
        lines = ["| Engine | Task success | Request success | p50 | p95 | Peak RAM |", "|---|---|---|---|---|---|"]
        for e in order:
            s = summary[e]
            lines.append(f"| {e} | {pct(s['pass'], s['n'])} ({s['pass']}/{s['n']}) | {pct(s['request_ok'], s['n'])} | "
                         f"{cell(s['p50_s'])} s | {cell(s['p95_s'])} s | {cell(s['peak_mb'])} MB |")
        cats = sorted({c for s in summary.values() for c in s["by_category"]}, key=str)
        lines += ["", "**Task success by category**", "", "| Category | " + " | ".join(order) + " |",
                  "|---" * (len(order) + 1) + "|"]
        for c in cats:
            lines.append(f"| {c} | " + " | ".join("{}/{}".format(*summary[e]["by_category"].get(c, [0, 0]))
                                                   for e in order) + " |")
    else:
        order = sorted(summary, key=lambda e: (-summary[e]["pass"], summary[e]["p50_s"] or 0))
        lines = ["| Engine | Passed | Success | p50 | p95 | Peak RAM |", "|---|---|---|---|---|---|"]
        for e in order:
            s = summary[e]
            lines.append(f"| {e} | {s['pass']}/{s['n']} | {pct(s['pass'], s['n'])} | {cell(s['p50_s'])} s | "
                         f"{cell(s['p95_s'])} s | {cell(s['peak_mb'])} MB |")
    for e, s in summary.items():
        if s.get("layers"):
            lines += ["", f"**{e} routing:** pages won by layer: " +
                      ", ".join(f"{k} {v}" for k, v in s["layers"].items()) +
                      f". The first layer was not enough on {s['first_layer_failed']} pages; a later layer "
                      f"recovered {s['recovered']} of them."]
        if s.get("warm_p50_s") is not None:
            lines.append(f"Second pass with domain memory: p50 {s['warm_p50_s']} s, p95 {s['warm_p95_s']} s.")
        if s["n"] < s["expected_n"]:
            lines.append(f"**{e} is incomplete: {s['n']} of {s['expected_n']} URLs.**")
    lines += ["", "Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that "
              "run separately (Firecrawl in Docker, a Camoufox server) are not counted."]
    return "\n".join(lines) + "\n"


def main(folder: str) -> None:
    out = Path(folder)
    meta, summary, flat = summarize(out)
    body = table(meta, summary)
    head = (f"# ACS benchmark: {meta['suite']} suite\n\n{meta['date']} · {len(run.load_rows(meta['suite'], meta['n'], meta['seed']))} "
            f"URLs (seed {meta['seed']}) · {meta['platform']} · {meta['cpus']} threads, {meta['ram_gb']} GB RAM · "
            f"concurrency {meta['concurrency']}, {meta['cap_s']} s limit per URL\n\n")
    (out / "report.md").write_text(head + body, encoding="utf-8")
    (out / "summary.json").write_text(json.dumps({"meta": meta, "engines": summary}, indent=2), encoding="utf-8")
    keys = sorted({k for r in flat for k in r} - {"layers_tried"})
    with (out / "results.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(flat)
    rows = "".join("<tr>" + "".join(f"<td>{c.strip()}</td>" for c in line.strip("|").split("|")) + "</tr>"
                   if line.startswith("|") and not line.startswith("|---") else
                   ("</table><p>" + line + "</p><table>" if line and not line.startswith("|") else "")
                   for line in body.splitlines())
    (out / "report.html").write_text(
        "<!doctype html><meta charset=utf-8><title>ACS benchmark</title><style>body{font:15px system-ui;margin:2rem}"
        "table{border-collapse:collapse;margin:1rem 0}td{border:1px solid #ccc;padding:.35rem .7rem}</style>"
        f"<h1>ACS benchmark: {meta['suite']}</h1><p>{head.splitlines()[2]}</p><table>{rows}</table>",
        encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(head + body)


if __name__ == "__main__":
    main(sys.argv[1])
