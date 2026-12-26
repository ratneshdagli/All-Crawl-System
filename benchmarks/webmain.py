"""Main-content extraction on WebMainBench's 545 pages (opendataloader-lab's data and scorer, offline).

    pip install webmainbench resiliparse     # in a throwaway environment: it pins its own versions
    curl -L -o wmb545.jsonl https://huggingface.co/datasets/opendatalab/WebMainBench/resolve/main/WebMainBench_545.jsonl
    python benchmarks/webmain.py wmb545.jsonl trafilatura acs_text acs acs_text_article acs_article
"""
import json
import os
import sys
import types
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import acs  # noqa: E402,F401
from acs import router  # noqa: E402
from acs.models import CrawlResult  # noqa: E402
from extraction import unlinked  # noqa: E402

_stub = types.ModuleType("webmainbench.extractors")     # the package imports every rival extractor; only metrics are needed
_stub.BaseExtractor = _stub.ExtractorFactory = _stub.ExtractionResult = _stub.extractor = object
sys.modules["webmainbench.extractors"] = _stub
from webmainbench.metrics.calculator import MetricCalculator  # noqa: E402

KEYS = ["overall", "text_edit", "code_edit", "formula_edit", "table_edit", "table_TEDS"]


def predict(engine: str, html: str, url: str) -> str:
    # ACS keeps [words](address); the answers are (bar 6 pages) words only. Every row gets the same clean-up
    return unlinked(extracted(engine, html, url))


def extracted(engine: str, html: str, url: str) -> str:
    if engine == "trafilatura":          # configured as the benchmark's own trafilatura extractor is
        from trafilatura import extract
        return extract(html, url=url, favor_precision=True, favor_recall=True, include_comments=False,
                       include_tables=True, include_images=False, include_links=False, with_metadata=False,
                       output_format="markdown") or ""
    task = "text" if engine.startswith("acs_text") else "markdown"
    r = CrawlResult(url=url or "https://example.com/", task=task, success=True, layer="curl_cffi", html=html)
    post = router._postprocess_text if task == "text" else router._postprocess_markdown
    return post(r, engine.endswith("_article")).html or ""


def one(args):
    line, engine = args
    d = json.loads(line)
    try:
        out = predict(engine, d["html"], d.get("url"))
    except Exception:
        out = ""
    res = MetricCalculator({}).calculate_all(predicted_content=out, groundtruth_content=d["groundtruth_content"])
    return {k: v.score for k, v in res.items() if v.success}


if __name__ == "__main__":
    lines = open(sys.argv[1], encoding="utf-8").readlines()
    for engine in sys.argv[2:]:
        with ProcessPoolExecutor(int(os.environ.get("WMB_WORKERS", "6"))) as ex:
            rows = list(ex.map(one, [(line, engine) for line in lines]))
        print(engine, len(rows), {k: round(sum(r.get(k, 0) for r in rows) / sum(k in r for r in rows), 4)
                                  for k in KEYS if any(k in r for r in rows)}, flush=True)
