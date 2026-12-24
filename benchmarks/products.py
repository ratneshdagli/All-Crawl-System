"""Product fields without a model, on Zyte's product-extraction-benchmark (MIT, 140 saved product pages).

    git clone https://github.com/scrapinghub/product-extraction-benchmark <dir>
    python benchmarks/products.py <dir> [--split dev|test|all]

Scored with the benchmark's own matching and F1 functions. The split is by a hash of the page id: rules are written
looking at dev only, test is for confirmation. Other systems' rows are the outputs that repository publishes."""
import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import acs  # noqa: E402,F401
from acs import structured  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("repo", type=Path)
    ap.add_argument("--split", default="all", choices=["dev", "test", "all"])
    ap.add_argument("--errors", help="show pages where this field is wrong")
    a = ap.parse_args()
    sys.path.insert(0, str(a.repo.resolve()))
    import evaluate as ev      # theirs
    data = a.repo / "dataset"
    truth = ev.load_json(data / "ground-truth.json")
    half = lambda k: "dev" if hashlib.sha1(k.encode()).digest()[0] % 2 else "test"
    keys = sorted(k for k in truth if a.split in ("all", half(k)))
    ours = {}
    for k in keys:
        with gzip.open(data / "html" / f"{k}.html.gz", "rt", encoding="utf-8", errors="replace") as f:
            item = structured.product(f.read())
        item.pop("sources", None)
        if item.get("availability"):
            item[item["availability"]] = item["availability"]
        ours[k] = item
    rows = {p.stem: ev.load_json(p) for p in sorted((data / "output").glob("*.json"))}
    rows["ACS (no model)"] = ours
    attributes = {"price": ev.decimal_matching, "sku": ev.hard_matching, "availability": ev.hard_matching}
    print(f"{len(keys)} pages ({a.split})\n\n| Field | System | F1 | Precision | Recall |\n|---|---|---|---|---|")
    for field, match in attributes.items():
        for name, pred in rows.items():
            m = ev.evaluate({k: truth[k] for k in keys}, {k: pred[k] for k in keys}, field, match, n_bootstrap=2,
                            show_errors=False)
            print(f"| {field} | {name} | {m['f1']:.3f} | {m['precision']:.3f} | {m['recall']:.3f} |")
    if a.errors:
        for k in keys:
            want, got = truth[k].get(a.errors), ours[k].get(a.errors)
            if (got or want) and got not in (want or []):
                print(k[:8], truth[k].get("url", "")[:70], "want", want, "got", got)


if __name__ == "__main__":
    main()
