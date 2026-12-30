"""ACS in cloro's web search benchmark (MIT): one search per question, their reader and grader (Haiku, `claude -p`).

    git clone https://github.com/cloro-dev/web-search-api-benchmark <dir>
    python benchmarks/searchqa/run.py <dir> --providers acs --dataset simpleqa --n 100 --workers 1 --out <run folder>

Providers added here: `acs` (the `search` tool: engine snippets), `acs-research` (the `research` tool: page text) and
`acs-google` (the `ask_google` tool: Google AI Mode in your own Chrome, with your login; the ACS server must be running).
Uses model calls on whatever account `claude` is logged in to: two per question. BENCH_PAUSE_S (default 8) spaces
the searches so the search engines are not hammered. huggingface.co and kaggle.com hits are dropped: they host copies
of the questions with their answers (the benchmark does the same for some providers)."""
import asyncio
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import acs  # noqa: E402,F401  first: loads .env and the socket fix
from acs import research  # noqa: E402
from acs.layers import chrome_layer  # noqa: E402

# Never the owner's own Chrome (a run must not open tabs on their screen or score with their logins), except for
# `acs-google`, which is the ask_google tool itself and is only run when asked for by name.
REST, chrome_layer.REST = chrome_layer.REST, "http://127.0.0.1:9"

LEAKS = ("huggingface.co", "kaggle.com")
PAUSE = float(os.environ.get("BENCH_PAUSE_S", "8"))
_lock, _loop = threading.Lock(), asyncio.new_event_loop()     # one loop: ACS keeps browsers and locks on it


def _ask(coroutine, timer):
    with _lock:
        time.sleep(PAUSE)
        started = time.perf_counter()
        timer.calls += 1
        out = _loop.run_until_complete(coroutine)
        timer.ok_s += time.perf_counter() - started
    return out


def _blocks(hits, bench, field):
    kept = [h for h in hits if not any(host in (h.get("url") or "") for host in LEAKS)][:bench.NUM_RESULTS]
    return [bench.block(h.get("title"), h.get("url"), h.get(field)) for h in kept]


def main() -> None:
    sys.path.insert(0, os.path.abspath(sys.argv.pop(1)))
    import benchmark as bench

    def search(timer, question):
        raw = _ask(research.search(question, max_results=15), timer)
        if not raw.get("results"):
            raise RuntimeError(f"no results: {raw.get('error') or raw.get('errors')}")   # an ERROR row runs again
        return raw, _blocks(raw["results"], bench, "content"), False

    def pages(timer, question):
        raw = _ask(research.research(question, max_results=5), timer)
        return raw, _blocks(raw.get("results") or [], bench, "content"), False

    def google(timer, question):
        chrome_layer.REST = REST
        started = time.perf_counter()
        timer.calls += 1
        raw = asyncio.run(research.google_answer(question, timeout=150))    # ACS paces the starts itself
        timer.ok_s += time.perf_counter() - started
        if not raw.get("success"):
            raise RuntimeError(f"no answer: {raw.get('error')}")
        kept = [h for h in raw.get("sources") or [] if not any(x in (h.get("url") or "") for x in LEAKS)]
        blocks = ["[AI Mode answer]\n" + (raw.get("answer") or "")]
        blocks += [bench.block(h.get("title"), h.get("url"), "") for h in kept[:bench.NUM_RESULTS]]
        return raw, blocks, True

    bench.PROVIDERS["acs"], bench.PROVIDERS["acs-research"] = search, pages
    bench.PROVIDERS["acs-google"] = google
    if "acs-google" in sys.argv and any("," in a and "acs-google" in a for a in sys.argv):
        sys.exit("run acs-google on its own: the other providers must not reach your Chrome")
    bench.main()


if __name__ == "__main__":
    main()
