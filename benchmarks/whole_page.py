"""Add the main_content=false result to a finished ACS run, from the same fetched pages (no second round of requests).

    python benchmarks/whole_page.py benchmarks/results/<run>      # writes acs_full.jsonl and raw/acs_full/
"""
import gzip
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import acs  # noqa: E402,F401
from acs import router  # noqa: E402
from acs.models import CrawlResult  # noqa: E402


def main(run: Path) -> None:
    src, dst = run / "raw" / "acs", run / "raw" / "acs_full"
    dst.mkdir(parents=True, exist_ok=True)
    records = [json.loads(line) for line in (run / "acs.jsonl").read_text(encoding="utf-8").splitlines() if line]
    for r in records:
        if not (src / f"{r['i']}.json.gz").exists():
            continue
        with gzip.open(src / f"{r['i']}.json.gz", "rt", encoding="utf-8") as f:
            page = json.load(f)
        if page["html"] and r.get("final_layer") not in (None, "pdf", "pdfplumber"):     # PDFs are text already
            page["markdown"] = router._whole_page(
                CrawlResult(url=r["url"], task="markdown", success=True, layer="x", html=page["html"]), True).html
        with gzip.open(dst / f"{r['i']}.json.gz", "wt", encoding="utf-8", errors="replace") as f:
            json.dump(page, f)
    (run / "acs_full.jsonl").write_text(
        "".join(json.dumps({**r, "engine": "acs_full"}) + "\n" for r in records), encoding="utf-8")
    meta = run / "meta.json"
    if meta.exists():     # same processes, so the same memory and time
        m = json.loads(meta.read_text())
        if "acs" in m.get("engines", {}):
            m["engines"]["acs_full"] = m["engines"]["acs"]
            meta.write_text(json.dumps(m, indent=2))
    (run / "lexbench_verdicts.json").unlink(missing_ok=True)     # judge again, with the new engine
    print(f"{len(records)} records -> acs_full")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
