"""Which 4,000 characters of a page should research() return? Both cuts, on identical saved pages.

    python benchmarks/searchqa/paired.py <cloro clone> fetch pages.jsonl          # 200 questions, pages kept whole
    python benchmarks/searchqa/paired.py <cloro clone> grade pages.jsonl <run folder>   # reader + grader, 100 of them

Live runs cannot show this: search and crawl differ run to run by more than the change does. The questions are
SimpleQA with seed 7, leaving out the 100 of seed 42 that the method was tried on. BENCH_PAUSE_S spaces searches."""
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import acs  # noqa: E402,F401
from acs import research  # noqa: E402
from acs.layers import chrome_layer  # noqa: E402

chrome_layer.REST = "http://127.0.0.1:9"   # never the owner's own Chrome: a run must not open tabs on their screen or score with their logins


def main() -> None:
    clone, step, pages = sys.argv[1], sys.argv[2], sys.argv[3]
    sys.path.insert(0, os.path.abspath(clone))
    import benchmark as bench
    bench.OUT = str(Path(pages).resolve().parent)          # where the benchmark keeps its downloaded questions
    load = bench.load_questions
    tune = {r["problem"] for r in load("simpleqa", 100, 42)}
    questions = [r for r in load("simpleqa", 210, 7) if r["problem"] not in tune][:200]
    saved = {}
    if os.path.exists(pages):
        saved = {r["q"]: r["results"] for r in map(json.loads, open(pages, encoding="utf-8"))}

    if step == "fetch":
        async def fetch():
            for row in questions:
                if row["problem"] in saved:
                    continue
                await asyncio.sleep(float(os.environ.get("BENCH_PAUSE_S", "3")))
                out = await research.research(row["problem"], max_results=5, per_page_chars=0)
                if out["results"]:
                    with open(pages, "a", encoding="utf-8") as f:
                        f.write(json.dumps({"q": row["problem"], "results": out["results"]}) + "\n")
        asyncio.run(fetch())
        return

    def provider(cut):
        def search(timer, question):
            hits = [h for h in saved[question]
                    if not any(x in h.get("url", "") for x in ("huggingface.co", "kaggle.com"))]
            return {}, [bench.block(h.get("title"), h.get("url"), cut(h.get("content") or "", question))
                        for h in hits], False
        return search

    bench.PROVIDERS["head"] = provider(lambda text, q: text[:4000])
    bench.PROVIDERS["passages"] = provider(lambda text, q: research._best_passages(text, q, 4000))
    bench.load_questions = lambda *_: [r for r in questions if r["problem"] in saved][:100]
    sys.argv = [sys.argv[0], "--providers", "head,passages", "--dataset", "simpleqa", "--workers", "3",
                "--out", sys.argv[4]]
    bench.main()


if __name__ == "__main__":
    main()
