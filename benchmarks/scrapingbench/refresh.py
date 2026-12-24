"""The answer key was frozen on 2026-10-19 and releases move on. Re-read every version and release answer from
the source URL the task itself names, and write a copy of run.py's output that grade.mjs grades against today's key.

    python benchmarks/scrapingbench/refresh.py <out.json> <refreshed.json>

Run it right after run.py. It does not use ACS's code, so ACS cannot agree with its own mistakes.
ponytail: other families (headings, founding years, SEC revenue) keep the frozen answer; add them if they drift.
"""
import json
import sys
import urllib.request
from pathlib import Path

FIELDS = {"hex.pm": lambda d: d["latest_stable_version"], "pypi.org": lambda d: d["info"]["version"],
          "pub.dev": lambda d: d["latest"]["version"], "crates.io": lambda d: d["crate"]["max_stable_version"],
          "formulae.brew.sh": lambda d: d["versions"]["stable"], "proxy.golang.org": lambda d: d["Version"].lstrip("v"),
          "rubygems.org": lambda d: d["version"], "fastapi.metacpan.org": lambda d: str(d["version"])}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "acs-benchmark-key-refresh"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def refresh(task):
    """True when the expected answer changed. A source that cannot be read keeps the frozen answer."""
    url = task.get("source", {}).get("source", "").split(" ")[0]
    host, first = url.split("/")[2] if "//" in url else "", task["expected"][0]
    if host != "api.github.com" and host not in FIELDS:
        return False
    data = get(url)
    before = json.dumps(task["expected"])
    if host == "api.github.com":
        first["accept"] = [data["tag_name"]]
        for field in task["expected"]:
            if field["kind"] == "date":
                field["value"] = data["published_at"][:10]
    else:
        first["value"] = FIELDS[host](data)
    return json.dumps(task["expected"]) != before


def main(src, out):
    rows = json.loads(src.read_text(encoding="utf-8"))
    seen = {}
    for row in rows:
        task = row["task"]
        if task["id"] not in seen:
            try:
                changed = refresh(task)
                if changed:
                    print("changed", task["id"], json.dumps([f.get("value") or f.get("accept") for f in task["expected"]]))
            except Exception as e:
                print("kept the frozen answer for", task["id"], "-", str(e)[:100])
            seen[task["id"]] = task
        row["task"] = seen[task["id"]]
    out.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
