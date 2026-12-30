"""Main-content extraction on saved pages, scored by each benchmark's own code (copied unchanged into third_party/).
Offline and reproducible: no site can block, change or slow anything, so this measures only what ACS keeps of a page it
already has.

    python benchmarks/extraction.py                    # Scrapinghub's 181 articles (MIT)
    python benchmarks/extraction.py wcxb               # WCXB held-out test split: 511 pages, 7 page types (CC-BY-4.0)
    python benchmarks/extraction.py wcxb --split dev   # its 1,497 development pages

The first adds ACS's `text` and `markdown` output next to what that benchmark already publishes for other extractors."""
import argparse
import gzip
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE), str(HERE / "third_party")]
os.environ.setdefault("ACS_LOG_DIR", tempfile.mkdtemp(prefix="acs-bench-logs-"))

REV = "4a3bc979f76c0df73cb95fe272e2fc1b96f9f010"
DATA = HERE / "data" / f"article-extraction-benchmark-{REV[:12]}"
random_seed = 7
WCXB_REV = "c039d5ee9f5a3a984a0e167e63aacd04e76e78a9"
WCXB_DATA = HERE / "data" / f"wcxb-{WCXB_REV[:12]}"
TYPES = ["article", "forum", "product", "collection", "listing", "documentation", "service"]



# trafilatura writes links as [anchor](url) or [anchor](<url (with brackets)>), with [ ] in the anchor escaped
LINK = re.compile(r"\[((?:\\.|[^\]\\])*)\]\((?:<[^>]*>|(?:[^()]|\([^()]*\))*)\)")


def unlinked(text):
    """task=text keeps link URLs for agents; the ground truth is words only."""
    return re.sub(r"\\([\[\]])", r"\1", LINK.sub(r"\1", text))


def fetch_data() -> Path:
    if not (DATA / "ground-truth.json").exists():
        url = f"https://codeload.github.com/scrapinghub/article-extraction-benchmark/zip/{REV}"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "acs-benchmark"}), timeout=120) as r:
            archive = zipfile.ZipFile(io.BytesIO(r.read()))
        for name in archive.namelist():
            rel = name.split("/", 1)[1]
            if rel == "ground-truth.json" or (rel.startswith(("html/", "output/")) and not name.endswith("/")):
                to = DATA / rel
                if ".." in Path(rel).parts:
                    continue
                to.parent.mkdir(parents=True, exist_ok=True)
                to.write_bytes(archive.read(name))
    return DATA


def acs_extractors():
    import acs  # noqa: F401
    import score
    from acs import router
    from acs.models import CrawlResult

    def run(process, html, url, *article):
        page = CrawlResult(url=url, task="text", success=True, layer="httpx", html=html)
        return process(page, *article).html or ""

    def unmarked(md):   # markdown to words. score.strip_markdown alone would delete code blocks, which are content here
        return score.strip_markdown(re.sub(r"^```.*$", "", md, flags=re.M).replace("`", ""))

    return {"ACS text": lambda h, u: unlinked(run(router._postprocess_text, h, u)),
            "ACS markdown": lambda h, u: unmarked(run(router._postprocess_markdown, h, u)),
            "ACS text, article=true": lambda h, u: unlinked(run(router._postprocess_text, h, u, True)),
            "ACS markdown, article=true": lambda h, u: unmarked(run(router._postprocess_markdown, h, u, True))}


def fetch_wcxb() -> Path:
    if not (WCXB_DATA / "test" / "ground-truth").exists():
        url = f"https://codeload.github.com/Murrough-Foley/web-content-extraction-benchmark/zip/{WCXB_REV}"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "acs-benchmark"}), timeout=900) as r:
            archive = zipfile.ZipFile(io.BytesIO(r.read()))
        for name in archive.namelist():
            rel = name.split("/", 1)[1]
            parts = Path(rel).parts
            if len(parts) == 3 and parts[0] in ("dev", "test") and parts[1] in ("html", "ground-truth") and ".." not in parts:
                to = WCXB_DATA / rel
                to.parent.mkdir(parents=True, exist_ok=True)
                to.write_bytes(archive.read(name))
    return WCXB_DATA


def wcxb(split: str) -> None:
    import acs  # noqa: F401  first: it decides which trafilatura is loaded, the one ACS really runs with
    import trafilatura
    import wcxb_evaluate as ev

    data = fetch_wcxb()
    ev.WCEB_DIR = data
    gt_dir = data / split / "ground-truth"
    truth = {}
    for path in sorted(gt_dir.glob("*.json")):           # ev.load_ground_truth, but reading UTF-8 on every OS
        d = json.loads(path.read_text(encoding="utf-8"))
        g = d.get("ground_truth") or {}
        truth[path.stem] = (g.get("main_content") or "", g.get("with") or [], g.get("without") or [],
                            ev.get_page_type(d), d.get("url") or "http://example.com/")
    engines = {"trafilatura %s (defaults)" % trafilatura.__version__:
               lambda h, u: trafilatura.extract(h) or "", **acs_extractors()}
    results = {name: [] for name in engines}
    for key, (main_content, with_, without, kind, url) in truth.items():
        with gzip.open(data / split / "html" / f"{key}.html.gz", "rt", encoding="utf-8", errors="replace") as f:
            html = f.read()
        for name, extract in engines.items():
            t0 = time.perf_counter()
            out = extract(html, url)
            took = time.perf_counter() - t0
            precision, recall, f1 = ev.word_f1(out, main_content)
            results[name].append({"type": kind, "precision": precision, "recall": recall, "f1": f1, "s": took,
                                  "with": ev.snippet_check(out, with_), "without": ev.snippet_check(out, without)})

    def mean(rows, key):
        return sum(r[key] for r in rows) / len(rows) if rows else 0.0

    order = sorted(results, key=lambda n: -mean(results[n], "f1"))
    lines = [f"# WCXB, {split} split ({len(truth)} pages) @ {WCXB_REV[:12]}", "",
             "Scored with the benchmark's own word-level functions. Produced here; nothing is copied from its paper.", "",
             "| Extractor | F1 | Precision | Recall | Wanted snippets kept | Unwanted snippets kept | ms/page |",
             "|---|---|---|---|---|---|---|"]
    for n in order:
        r = results[n]
        lines.append(f"| {n} | {mean(r, 'f1'):.3f} | {mean(r, 'precision'):.3f} | {mean(r, 'recall'):.3f} | "
                     f"{mean(r, 'with'):.1%} | {mean(r, 'without'):.1%} | {1000 * mean(r, 's'):.0f} |")
    lines += ["", "**F1 by page type**", "", "| Extractor | " + " | ".join(TYPES) + " |", "|---" * 8 + "|"]
    for n in order:
        lines.append(f"| {n} | " + " | ".join(f"{mean([x for x in results[n] if x['type'] == t], 'f1'):.3f}"
                                              for t in TYPES) + " |")
    save(f"wcxb-{split}", "\n".join(lines) + "\n",
         {n: {k: round(mean(r, k), 4) for k in ("f1", "precision", "recall", "with", "without")}
          for n, r in results.items()})


def save(name: str, body: str, summary: dict) -> None:
    out = HERE / "results" / name
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.md").write_text(body, encoding="utf-8")
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(body)


def scrapinghub() -> None:
    import random

    import acs  # noqa: F401
    import article_evaluate as ev
    import score
    from acs import router
    from acs.models import CrawlResult

    data = fetch_data()
    truth = ev.load_json(data / "ground-truth.json")
    # ACS puts the page's headline on top and this benchmark's answers are the body alone. A second row, not ranked,
    # leaves out the one ACS adds
    bare = "ACS text, without the headline it adds"
    body_only = "ACS text, article=true"      # the option for this job: the article's body alone
    ours = {"ACS text": {}, "ACS markdown": {}, body_only: {}, bare: {}}
    spent = {name: 0.0 for name in ("ACS text", "ACS markdown")}
    for key, item in truth.items():
        with gzip.open(data / "html" / f"{key}.html.gz", "rt", encoding="utf-8", errors="replace") as f:
            page = CrawlResult(url=item.get("url") or "http://example.com/", task="text", success=True,
                               layer="httpx", html=f.read())
        for name, process in (("ACS text", router._postprocess_text), ("ACS markdown", router._postprocess_markdown)):
            t0 = time.perf_counter()
            body = process(page).html or ""
            spent[name] += time.perf_counter() - t0
            if name == "ACS text":
                body = unlinked(body)
            if name == "ACS markdown":
                body = score.strip_markdown(re.sub(r"^```.*$", "", body, flags=re.M).replace("`", ""))
            ours[name][key] = {"articleBody": body}
        ours[body_only][key] = {"articleBody": unlinked(router._postprocess_text(page, True).html or "")}
        keep, router._with_title = router._with_title, lambda text, html: text
        try:
            ours[bare][key] = {"articleBody": unlinked(router._postprocess_text(page).html or "")}
        finally:
            router._with_title = keep

    random.seed(random_seed)
    rows = []
    for path in sorted((data / "output").glob("*.json")):
        prediction, version = ev.load_prediction(path)
        if prediction.keys() == truth.keys():
            rows.append((path.stem, version, ev.evaluate(truth, prediction, 1000)))
    for name, prediction in ours.items():
        rows.append((name, "this checkout", ev.evaluate(truth, prediction, 1000)))
    rows.sort(key=lambda r: -r[2]["f1"])

    lines = ["| Rank | Extractor | F1 | Precision | Recall |", "|---|---|---|---|---|"]
    rank = 0
    for name, _, m in rows:
        rank += name != bare
        mark = "**" if name.startswith("ACS") else ""
        lines.append(f"| {rank if name != bare else '-'} | {mark}{name}{mark} | {m['f1']:.3f} ± {m['f1_std']:.3f} | {m['precision']:.3f} | "
                     f"{m['recall']:.3f} |")
    body = (f"# Article extraction (scrapinghub/article-extraction-benchmark @ {REV[:12]})\n\n"
            f"{len(truth)} saved pages, its own scoring script (4-word shingles, ± = bootstrap standard deviation). "
            "Other rows are the outputs that repository publishes; only the ACS rows were produced here.\n\n"
            + "\n".join(lines)
            + "\n\nACS time per page: " + ", ".join(f"{n} {1000 * s / len(truth):.0f} ms" for n, s in spent.items())
            + ".\n")
    save("extraction", body, {n: {k: v for k, v in m.items() if k != "tp_fp_fns"} for n, _, m in rows})


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("suite", nargs="?", default="scrapinghub", choices=["scrapinghub", "wcxb"])
    ap.add_argument("--split", default="test", choices=["test", "dev"])
    a = ap.parse_args()
    wcxb(a.split) if a.suite == "wcxb" else scrapinghub()
