"""Browser benchmark: the same 24 task scripts driven through each tool's own actions, judged by the test site.

    python benchmarks/browser/run.py --tools acs,playwright,devtools --node-modules <dir with the two npm packages>

No model is involved: a script finds each element in the tool's own snapshot by its visible name and acts on it. So the
numbers say what a tool can show and do, not how clever an agent using it is. acs drives the owner's Chrome through the
ACS extension (ACS must be running; allow_private=true because the site is on this PC). The others start headless.
"""
import argparse
import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(ROOT), str(HERE)]
import acs  # noqa: E402,F401  (packages and .env)
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("testsite", HERE / "site.py")
testsite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(testsite)

UPLOAD = ROOT / "data" / "saved" / "report.txt"      # a folder both ACS and the MCP servers may upload from


class Tool:
    """One tool under test. `read` counts the characters the tool sent back: what an agent would have to read."""
    read = 0
    calls = 0
    last = ""

    def ref(self, name: str, roles: tuple = ()) -> str:
        """The ref of the element called `name` in the latest snapshot; exact quoted name and wanted role first."""
        lines = self.last.splitlines()
        for pool in ([x for x in lines if f'"{name}"' in x], [x for x in lines if name in x]):
            for line in sorted(pool, key=lambda x: not any(re.search(rf"\b{r}\b", x) for r in roles)):
                m = self.REF.search(line)
                if m:
                    return m.group(1)
        raise LookupError(f"snapshot does not show '{name}'")

    async def find(self, name: str, *roles: str, wait: float = 6) -> str:
        end = time.monotonic() + wait
        while True:
            await self.snapshot()
            try:
                return self.ref(name, roles)
            except LookupError:
                if time.monotonic() > end:
                    raise
                await asyncio.sleep(0.5)


class ACS(Tool):
    REF = re.compile(r"\[((?:f\d+)?e\d+)\]")     # elements inside frames are f<frame>e<n>
    tab = None

    async def start(self):
        from acs import browser
        self.browser = browser

    async def do(self, action: str, **p) -> dict:
        r = await asyncio.wait_for(self.browser.run(action, {"tab": self.tab, "allow_private": True, **p}
                                                    if self.tab else {"allow_private": True, **p}), 60)
        self.calls += 1
        self.read += len(json.dumps(r))
        if r.get("ok") is False:
            raise RuntimeError(str(r.get("error"))[:200])
        return r

    async def open(self, url):
        if self.tab is None:
            self.tab = (await self.do("open", url=url))["tab"]
        else:
            await self.do("navigate", url=url)

    async def snapshot(self):
        self.last = (await self.do("snapshot")).get("tree", "")

    async def click(self, ref):
        try:
            await self.do("click", target=ref)
        except RuntimeError as e:
            if 'kind="submit"' not in str(e):     # the guard says what to do instead; an agent would do it
                raise
            await self.do("submit", target=ref)

    async def type(self, ref, text): await self.do("type", target=ref, text=text, clear=True)
    async def select(self, ref, value): await self.do("select", target=ref, value=value)
    async def press(self, key): await self.do("key", key=key)
    async def hover(self, ref): await self.do("hover", target=ref)
    async def drag(self, a, b): await self.do("drag", target=a, to=b)
    async def upload(self, ref, path): await self.do("upload", target=ref, files=[path])
    async def dialog(self, text=None): await self.do("dialog", accept=True, text=text)

    async def switch_to_new_tab(self):
        await asyncio.sleep(1)
        tabs = (await self.do("tabs", scope="all")).get("tabs", [])
        new = [t for t in tabs if "new_tab2" in str(t.get("url"))]
        if not new:
            raise LookupError("the new tab is not listed")
        self.first, self.tab = self.tab, new[-1].get("tab") or new[-1].get("id")
        await self.do("use")

    async def back_from_new_tab(self):
        if getattr(self, "first", None):
            try:
                await self.do("close")
            finally:
                self.tab, self.first = self.first, None

    async def stop(self):
        if self.tab:
            await self.do("close")


class MCP(Tool):
    """A tool reached over MCP stdio."""

    def __init__(self, script: Path, args: list):
        self.cmd = [str(script), *args]

    async def start(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        self.ctx = stdio_client(StdioServerParameters(command="node", args=self.cmd, cwd=str(UPLOAD.parent)))
        r, w = await self.ctx.__aenter__()
        self.session = ClientSession(r, w)
        await self.session.__aenter__()
        await self.session.initialize()

    async def call(self, name: str, **args) -> str:
        res = await asyncio.wait_for(self.session.call_tool(name, {k: v for k, v in args.items() if v is not None}), 60)
        text = "\n".join(c.text for c in res.content if getattr(c, "text", None))
        self.calls += 1
        self.read += len(text)
        if res.isError:
            raise RuntimeError(text[:200])
        return text

    async def stop(self):
        await self.session.__aexit__(None, None, None)
        await self.ctx.__aexit__(None, None, None)

    async def back_from_new_tab(self):
        pass


class Playwright(MCP):
    REF = re.compile(r"\[ref=([\w]+)\]")

    async def open(self, url): await self.call("browser_navigate", url=url)
    async def snapshot(self): self.last = await self.call("browser_snapshot")
    async def click(self, ref): await self.call("browser_click", target=ref)
    async def type(self, ref, text): await self.call("browser_type", target=ref, text=text)
    async def select(self, ref, value): await self.call("browser_select_option", target=ref, values=[value])
    async def press(self, key): await self.call("browser_press_key", key=key)
    async def hover(self, ref): await self.call("browser_hover", target=ref)
    async def drag(self, a, b): await self.call("browser_drag", startTarget=a, endTarget=b)
    async def dialog(self, text=None): await self.call("browser_handle_dialog", accept=True, promptText=text)

    async def upload(self, ref, path):
        await self.click(ref)
        await self.call("browser_file_upload", paths=[path])

    async def switch_to_new_tab(self):
        await asyncio.sleep(1)
        await self.call("browser_tabs", action="select", index=1)

    async def back_from_new_tab(self):
        await self.call("browser_tabs", action="close", index=1)
        await self.call("browser_tabs", action="select", index=0)


class DevTools(MCP):
    REF = re.compile(r"\buid=([\w]+)")
    page = None

    async def open(self, url):
        if self.page is None:
            out = await self.call("new_page", url=url)
            m = re.search(r"^\s*(\d+):.*\[selected\]", out, re.M)
            self.page = int(m.group(1))
        else:
            await self.call("navigate_page", pageId=self.page, type="url", url=url)

    async def snapshot(self): self.last = await self.call("take_snapshot", pageId=self.page)
    async def click(self, ref): await self.call("click", pageId=self.page, uid=ref)
    async def type(self, ref, text): await self.call("fill", pageId=self.page, uid=ref, value=text)
    async def select(self, ref, value): await self.call("fill", pageId=self.page, uid=ref, value=value)
    async def press(self, key): await self.call("press_key", pageId=self.page, key=key)
    async def hover(self, ref): await self.call("hover", pageId=self.page, uid=ref)
    async def drag(self, a, b): await self.call("drag", pageId=self.page, from_uid=a, to_uid=b)
    async def upload(self, ref, path): await self.call("upload_file", pageId=self.page, uid=ref, filePaths=[path])

    async def dialog(self, text=None):
        await self.call("handle_dialog", pageId=self.page, action="accept", promptText=text)

    async def switch_to_new_tab(self):
        await asyncio.sleep(1)
        out = await self.call("list_pages")
        m = re.search(r"^\s*(\d+):.*new_tab2", out, re.M)
        if not m:
            raise LookupError("the new tab is not listed")
        self.first, self.page = self.page, int(m.group(1))
        await self.call("select_page", pageId=self.page)

    async def back_from_new_tab(self):
        if getattr(self, "first", None):
            await self.call("close_page", pageId=self.page)
            self.page, self.first = self.first, None


# ---------------------------------------------------------------- the task scripts
async def click_on(t, name, *roles):
    await t.click(await t.find(name, *roles))


async def type_in(t, name, text):
    await t.type(await t.find(name, "textbox", "searchbox", "combobox", "spinbutton"), text)


async def run_task(t: Tool, name: str):
    if name in ("click", "shadow", "trusted", "below_fold", "xorigin"):
        label = {"click": "Confirm order", "shadow": "Activate", "trusted": "Verify me", "below_fold": "Unsubscribe",
                 "xorigin": "Pay now"}[name]
        await click_on(t, label, "button")
    elif name == "form":
        await type_in(t, "Full name", "Ada Lovelace")
        await type_in(t, "Email", "ada@example.org")
        await click_on(t, "Send", "button")
    elif name == "select":
        await t.select(await t.find("Country", "combobox"), "Norway")
        await click_on(t, "Save", "button")
    elif name == "custom_select":
        await click_on(t, "Plan", "button")
        await click_on(t, "Business", "option")
    elif name == "checks":
        await click_on(t, "I accept the terms", "checkbox")
        await click_on(t, "Express shipping", "radio")
        await click_on(t, "Continue", "button")
    elif name == "iframe":
        await type_in(t, "Code", "BLUE")
        await click_on(t, "Apply", "button")
    elif name == "overlay":
        await click_on(t, "Reject all", "button")
        await click_on(t, "Download report", "button")
    elif name == "lazy":
        for _ in range(8):
            await t.snapshot()
            if "Buy item 60" in t.last:
                break
            await t.press("End")
            await asyncio.sleep(0.8)
            await t.snapshot()
            items = [n for n in re.findall(r"Item (\d+)", t.last) if int(n) < 60]
            if "Buy item 60" not in t.last and items:    # second way to scroll, for tools whose End key does not:
                try:                                     # hovering the last item brings it into view
                    await t.hover(t.ref(f"Item {max(items, key=int)}"))
                except (LookupError, RuntimeError):
                    pass
                await asyncio.sleep(0.8)
        await click_on(t, "Buy item 60", "button")
    elif name == "delayed":
        await click_on(t, "Open invoices", "button")
        await click_on(t, "Pay invoice", "button")
    elif name == "enabled_later":
        await type_in(t, "Confirm", "yes")
        await click_on(t, "Delete project", "button")
    elif name in ("confirm", "prompt"):
        ref = await t.find("Remove card" if name == "confirm" else "Rename", "button")
        try:
            await t.click(ref)
        except (RuntimeError, asyncio.TimeoutError):
            pass                  # some tools report the open dialog as an error of the click
        await t.dialog("Zephyr" if name == "prompt" else None)
    elif name == "editable":
        await type_in(t, "Message", "Hello team")
        await click_on(t, "Post", "button")
    elif name == "controlled":
        await type_in(t, "Quantity", "42")
        await click_on(t, "Update", "button")
    elif name == "autocomplete":
        await type_in(t, "City", "Ber")
        await click_on(t, "Berlin", "button")
    elif name == "enter_key":
        ref = await t.find("Search", "textbox", "searchbox")
        await t.type(ref, "invoices")
        await t.press("Enter")
    elif name == "hover":
        await t.hover(await t.find("Account", "button"))
        await click_on(t, "Sign out everywhere", "button")
    elif name == "drag":
        card = await t.find("Ticket 7", "button")
        await t.drag(card, t.ref("Done column", ("button",)))
    elif name == "upload":
        await t.upload(await t.find("Choose file", "button"), str(UPLOAD))
        await click_on(t, "Submit", "button")
    elif name == "new_tab":
        await click_on(t, "Open receipt", "link")
        await t.switch_to_new_tab()
        await click_on(t, "Acknowledge", "button")


async def bench(tool: Tool, names: list) -> list:
    rows = []
    await tool.start()
    try:
        for name in names:
            testsite.DONE.pop(name, None)
            tool.read = tool.calls = 0
            t0, error = time.monotonic(), ""
            try:
                await tool.open(f"http://127.0.0.1:{testsite.PORT}/t/{name}")
                await run_task(tool, name)
            except Exception as e:
                error = f"{type(e).__name__}: {e}"[:200]
            for _ in range(15):
                if testsite.DONE.get(name):
                    break
                await asyncio.sleep(0.2)
            ok = bool(testsite.DONE.get(name))
            rows.append({"task": name, "passed": ok, "seconds": round(time.monotonic() - t0, 2), "calls": tool.calls,
                         "chars_read": tool.read, "error": "" if ok else error or "the page never reached the end state"})
            print(f"  {name:14} {'pass' if ok else 'FAIL'} {rows[-1]['seconds']:6.1f}s {rows[-1]['error'][:110]}", flush=True)
            try:
                await tool.back_from_new_tab()
            except Exception:
                pass
    finally:
        try:
            await tool.stop()
        except Exception:
            pass
    return rows


def report(results: dict) -> str:
    head = ("# Browser benchmark\n\n24 scripted tasks on a local test site; the site decides pass or fail. No model is "
            "involved.\n\n| Tool | Passed | Median s per task | Characters read per task (median) |\n|---|---|---|---|\n")
    med = lambda xs: sorted(xs)[len(xs) // 2]
    table = "".join(f"| {name} | {sum(r['passed'] for r in rows)}/{len(rows)} | {med([r['seconds'] for r in rows]):.1f} "
                    f"| {med([r['chars_read'] for r in rows]):,} |\n" for name, rows in results.items())
    grid = "\n| Task | " + " | ".join(results) + " |\n|---|" + "---|" * len(results) + "\n"
    for i, task in enumerate(r["task"] for r in next(iter(results.values()))):
        grid += f"| {testsite.TASKS[task][0]} | " + " | ".join("pass" if rows[i]["passed"] else "**fail**"
                                                             for rows in results.values()) + " |\n"
    return head + table + grid


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tools", default="acs,playwright,devtools")
    ap.add_argument("--tasks", default=",".join(testsite.TASKS))
    ap.add_argument("--node-modules", default=os.environ.get("BENCH_NODE_MODULES", "node_modules"))
    ap.add_argument("--out", default=str(ROOT / "benchmarks" / "results" / f"browser-{time.strftime('%Y-%m-%d')}"))
    args = ap.parse_args()
    nm = Path(args.node_modules).resolve()

    def script(package: str) -> Path:
        binary = json.loads((nm / package / "package.json").read_text())["bin"]
        return nm / package / (binary if isinstance(binary, str) else list(binary.values())[0])

    makers = {"acs": ACS,
              "playwright": lambda: Playwright(script("@playwright/mcp"), ["--headless", "--isolated"]),
              "devtools": lambda: DevTools(script("chrome-devtools-mcp"),
                                   ["--headless", "--isolated", "--allow-unrestricted-paths", "--no-usage-statistics",
                                    "--no-performance-crux"])}
    UPLOAD.parent.mkdir(parents=True, exist_ok=True)
    UPLOAD.write_text("benchmark upload file\n")
    testsite.serve()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stored = out / "results.json"
    results = json.loads(stored.read_text()) if stored.exists() else {}
    for name in args.tools.split(","):
        print(name, flush=True)
        results[name] = await bench(makers[name](), args.tasks.split(","))
        stored.write_text(json.dumps(results, indent=1))
    if len({len(r) for r in results.values()}) == 1:
        (out / "report.md").write_text(report(results), encoding="utf-8")
        print(report(results))


if __name__ == "__main__":
    asyncio.run(main())
