"""ACS's browser tool on browser-benchmark (https://github.com/BeLazy167/browser-benchmark, MIT, independent): its
seven-task flow (adapters/common.py) and its checker (check.py, judged by the test site's request record), unchanged.
Their runner needs Linux, so this one only starts their site and repeats the flow. No model is involved.

    git clone https://github.com/BeLazy167/browser-benchmark <dir>
    python benchmarks/browser/bbench.py <dir> [runs]        # ACS and its extension must be running
    BENCH_FAST=1 makes every call with fast=True.

Compare passes and bytes read with their README; times from a different machine and OS are not comparable.
"""
import asyncio
import base64
import io
import json
import os
import re
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import acs  # noqa: E402,F401
from acs import browser  # noqa: E402

BENCH = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(BENCH), str(BENCH / "adapters")]
import check  # noqa: E402
import common  # noqa: E402

_REF = re.compile(r"\[((?:f\d+)?e\d+)\]")


class ACS:
    """The actions the flow asks for, each one call of browser() as an agent would make it."""
    tab = None

    def __init__(self):
        self.loop = asyncio.new_event_loop()

    def do(self, action, **p):
        if self.tab:
            p["tab"] = self.tab
        if os.environ.get("BENCH_FAST"):    # browser()'s fast=True: no human-like pauses, as the headless tools have none
            p["fast"] = True
        r = self.loop.run_until_complete(asyncio.wait_for(browser.run(action, {"allow_private": True, **p}), 60))
        if r.get("ok") is False:
            raise RuntimeError(str(r.get("error"))[:300])
        return r

    def _out(self, r):      # what the agent has to read
        return r.get("tree") or r.get("diff") or json.dumps(r)

    def open(self, url):
        r = self.do("open" if not self.tab else "navigate", url=url, see=False)
        self.tab = self.tab or r["tab"]
        return json.dumps(r)

    def snapshot(self):
        return self._out(self.do("snapshot", mode="all", max_chars=50000))     # ACS's guide: the default lists controls only

    def _ref(self, name, *roles):
        end = time.monotonic() + 8
        while True:
            lines = self.do("snapshot").get("tree", "").splitlines()
            for pool in ([x for x in lines if f'"{name}"' in x], [x for x in lines if name in x]):
                for line in sorted(pool, key=lambda x: not any(re.search(rf"\b{r}\b", x) for r in roles)):
                    m = _REF.search(line)
                    if m:
                        return m.group(1)
            if time.monotonic() > end:
                raise LookupError(f"snapshot does not show '{name}'")
            time.sleep(0.3)

    # role= targets are how an agent names an element without first reading a whole snapshot again
    def click(self, role, name):
        try:
            return json.dumps(self.do("click", target=f"role={role}[name={name}]", see=False))
        except RuntimeError as e:
            if "submit" not in str(e):      # the guard says what to do instead; an agent would do it
                raise
            return json.dumps(self.do("submit", target=f"role={role}[name={name}]", see=False))

    def fill(self, role, name, text):
        return json.dumps(self.do("fill", target=f"role={role}[name={name}]", text=text, see=False))

    def select(self, name, option):
        return json.dumps(self.do("select", target=f"role=combobox[name={name}]", value=option, see=False))

    def check(self, role, name):
        return json.dumps(self.do("check", target=f"role={role}[name={name}]", see=False))

    def wait_text(self, text):
        return json.dumps(self.do("wait", until="text", value=text, timeout=15))

    def wait_loaded(self):
        return json.dumps(self.do("wait", until="load", timeout=15))

    def screenshot(self, path):     # ACS returns JPEG; their checker decodes PNG only
        from PIL import Image
        Image.open(io.BytesIO(base64.b64decode(self.do("screenshot")["b64"]))).convert("RGB").save(path, "PNG")
        return "saved"

    def stop(self):
        if self.tab:
            self.do("close")
            self.tab = None


def http(url, post=False):
    with urllib.request.urlopen(urllib.request.Request(url, data=b"" if post else None,
                                                       method="POST" if post else "GET"), timeout=30) as r:
        return json.loads(r.read())


def main(runs):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen([sys.executable, str(BENCH / "server.py"), "--port", str(port)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base, out = f"http://127.0.0.1:{port}", Path(tempfile.mkdtemp())
    for _ in range(50):
        try:
            http(base + "/__run/new", post=True)
            break
        except OSError:
            time.sleep(0.1)
    driver, passes, sizes, seconds, errors = ACS(), {t: 0 for t in check.TASKS}, [], [], {}
    try:
        for _ in range(runs):
            expected = http(base + "/__run/new", post=True)
            began = time.perf_counter()
            answers = common.flow(driver, base, out)
            print("answers", {k: v for k, v in answers.items() if k != "screenshot_file"}, "expected", expected, file=sys.stderr)
            seconds.append(time.perf_counter() - began)
            verdict = check.check(expected, http(base + "/__run/log"), answers)
            for t in check.TASKS:
                passes[t] += bool(verdict[t])
                if not verdict[t]:
                    errors[t] = answers["errors"].get(t) or verdict.get("_notes", {}).get(t) or "wrong or missing answer"
            steps = json.loads((out / "steps.json").read_text())
            sizes.append(sum(x["bytes"] for x in steps))
            print("slowest", sorted(((x["ms"], x["task"], x["action"]) for x in steps), reverse=True)[:14], file=sys.stderr)
    finally:
        driver.stop()
        server.kill()
    print(json.dumps({"runs": runs, "passes": passes, "errors": errors, "bytes_per_flow_median": int(statistics.median(sizes)),
                      "seconds_median": round(statistics.median(seconds), 2)}, indent=1))


if __name__ == "__main__":
    main(int(sys.argv[2]) if len(sys.argv) > 2 else 5)
