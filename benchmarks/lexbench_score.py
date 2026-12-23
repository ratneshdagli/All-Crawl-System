"""Judge a LexBench run with Webstone's own scorer. Runs in a separate environment (report.py calls it):

    uv run --no-project --with webstone==0.12.0 --with lxml python benchmarks/lexbench_score.py <run folder> <dataset.json>

For each saved page it takes what the engine would hand an agent (its markdown, else the visible text of its HTML) and
asks `score_attempt` whether that satisfies the task's acceptance contract, main-content scope."""
import gzip
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import score                                                    # noqa: E402
from lexbench_webfetch.scoring import score_attempt             # noqa: E402
from lexbench_webfetch.models import EvalCase                   # noqa: E402
from lexbench_webfetch.content_scopes import select_content_scope   # noqa: E402


def judge(job: tuple) -> tuple:
    engine, rec, case_dict, path = job
    page = {"html": "", "markdown": None}
    if path.exists():
        with gzip.open(path, "rt", encoding="utf-8") as f:
            page = json.load(f)
    # raw PDF/Office bytes are not text an agent can read (and they stall the scorer for hours)
    binary = (page["markdown"] or page["html"]).lstrip().startswith(("%PDF", "PK\x03\x04"))
    content = "" if binary else page["markdown"] or score.html_to_text(page["html"])
    case = EvalCase(**select_content_scope(case_dict, "main")[0])
    status = rec["status"]
    ok = bool(content) and not rec["error"] and bool(status) and 200 <= int(status) < 300
    started = time.time()
    result = score_attempt(case, content.encode("utf-8", "replace"), ok=ok, status_code=status,
                           final_url=case.url, content_scope="main")
    return engine, rec["id"], {"request_ok": ok, "category": case.category, "chars": len(content), "raw_file_bytes": binary,
                               "scored_in_s": round(time.time() - started, 1), "result": result}


def main(run_dir: str, dataset: str) -> None:
    out = Path(run_dir)
    cases = {c["id"]: c for c in json.loads(Path(dataset).read_text(encoding="utf-8"))["cases"]}
    jobs = []
    for log in out.glob("*.jsonl"):
        for line in log.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if rec["pass"] == 1:
                jobs.append((log.stem, rec, cases[rec["id"]], out / "raw" / log.stem / f"{rec['i']}.json.gz"))
    verdicts, done = {}, 0
    # the official scorer is slow on very large pages, so score several at once
    with ProcessPoolExecutor(max_workers=max(1, (os.cpu_count() or 2) // 2)) as pool:
        for future in as_completed([pool.submit(judge, j) for j in jobs]):
            engine, case_id, verdict = future.result()
            verdicts.setdefault(engine, {})[case_id] = verdict
            done += 1
            if verdict["scored_in_s"] > 20 or not done % 50:
                print(f"{done}/{len(jobs)} {engine} {verdict['chars']} chars {verdict['scored_in_s']} s {case_id}",
                      flush=True)
    (out / "lexbench_verdicts.json").write_text(json.dumps(verdicts, default=str), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
