"""own_stack/run.py -- fetch ONE url with the plain Engine: retry-on-block and Tor OFF.

A single `engine.fetch()` with no proxy (Tor off) and WITHOUT crawl.py's fresh-fingerprint
retry-on-block. This exercises only the base Engine -- the two block-bypass parts ACS is not
wiring in are deliberately left out -- so it reflects the own_engine layer ACS would evaluate.

    python -m own_stack.run https://example.com
    python -m own_stack.run https://example.com --out page.html [--hidden] [--no-behavior] [--json]

Run from the repo root (D:/All in one website). Exit code 0 if the page was fetched ok, else 1.

Note: own_stack is decoupled from acs/ and does NOT apply acs.utils.netguard, so this runner will
load whatever URL you give it (including file:// and private hosts). The netguard check is an
ACS-integration concern, applied when own_engine is wrapped as an ACS layer -- not done here.
"""
from __future__ import annotations

import argparse
import asyncio
import json as _json

from . import engine


def main() -> int:
    ap = argparse.ArgumentParser(description="Run the own_stack Engine on one URL (retry + Tor off).")
    ap.add_argument("url")
    ap.add_argument("--out", help="write the rendered HTML to this file (only when a page was fetched)")
    ap.add_argument("--hidden", action="store_true", help="real off-screen Chrome instead of headless")
    ap.add_argument("--no-behavior", action="store_true", help="skip the Bezier mouse/scroll pass")
    ap.add_argument("--timeout", type=float, default=30.0,
                    help="per-phase timeout (navigate, load); NOT a total wall-clock cap -- launch, "
                         "settle and the challenge wait are extra")
    ap.add_argument("--json", action="store_true", help="print the result as one JSON line")
    args = ap.parse_args()

    # engine.fetch() takes no proxy => Tor off, and is a single load => no crawl.py retry-on-block.
    try:
        r = asyncio.run(engine.fetch(args.url, behavior=not args.no_behavior, hidden=args.hidden,
                                     screenshot=False, timeout=args.timeout))
    except Exception as e:
        # Chrome-not-found / CDP-port timeout / websocket failure raise in Engine.__aenter__, outside
        # goto()'s own try/except. Still emit one machine-readable line, never a bare traceback.
        msg = str(e)[:300]
        if args.json:
            print(_json.dumps({"url": args.url, "final_url": args.url, "status": None, "ok": False,
                               "layer": "own_engine", "ms": 0, "html_chars": 0, "error": msg}))
        else:
            print(f"FAIL status=None ms=0 html=0ch layer=own_engine err={msg}")
        return 1

    chars = len(r.html or "")
    if args.json:
        print(_json.dumps({"url": r.url, "final_url": r.final_url, "status": r.status, "ok": r.ok,
                           "layer": r.layer, "ms": r.ms, "html_chars": chars, "error": r.error}))
    else:
        print(f"{'OK  ' if r.ok else 'FAIL'} status={r.status} ms={r.ms} html={chars}ch "
              f"layer={r.layer} final={r.final_url}" + (f" err={r.error}" if r.error else ""))

    # Write --out only when we actually got HTML, so a failed/empty fetch never truncates a good file
    # from an earlier run; and a write error must not lose the result we just printed.
    if args.out and r.html:
        try:
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write(r.html)
        except OSError as e:
            print(f"(--out write failed: {str(e)[:150]})")

    return 0 if r.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
