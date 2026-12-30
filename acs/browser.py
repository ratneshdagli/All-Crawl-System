"""browser(): a persistent, interactive session in the user's own Chrome, through the ACS Chrome extension.

What Claude in Chrome does (tabs that stay open, a page tree with element refs, real clicks and typing, file upload,
console and network logs, screenshots, JavaScript, dialogs), but for ANY agent that speaks MCP, with these extras:
one call can do an action AND return what changed (`see`), many steps in one call (`steps`), several ways to name an
element (ref, css=, text=, role=, x/y), and guards that refuse risky things in plain words.

Local only. It acts as the owner (their logins), so it is refused on the public endpoint, and the REST route
(/ext/browser) needs the extension token. All guards live here; the extension only executes.
"""
import asyncio
import base64
import io
import ipaddress
import os
import re
import socket
import time
import urllib.parse
from pathlib import Path
from typing import Optional

import httpx

from acs.layers import chrome_layer as _chrome
from acs.utils import netguard

from acs import HOME as ROOT
MAX_UPLOAD_BYTES = 50 * 1024 * 1024

READS = {"tabs", "open", "use", "close", "navigate", "snapshot", "find", "text", "screenshot", "eval", "console",
         "network", "status", "wait", "resize", "dialog", "record_start", "record_stop"}
ACTS = {"click", "dblclick", "rightclick", "hover", "drag", "scroll", "scroll_to", "type", "fill", "key", "select",
        "check", "clear", "focus", "upload", "submit"}
CHANGING = {"click", "dblclick", "rightclick", "drag", "type", "fill", "key", "select", "check", "clear",
            "upload", "submit", "dialog"}
ACTIONS = sorted(READS | ACTS)


class Refused(Exception):
    """A guard said no. The message says what happened and what to do next."""


def is_public() -> bool:
    return os.environ.get("ACS_PUBLIC") == "1"


def _env_on(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


# ---------------------------------------------------------------- guards
async def _resolves(host: str) -> bool:
    try:
        await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
        return True
    except OSError:
        return False


async def private_reason(url: str) -> Optional[str]:
    """Stricter than netguard for a real browser: Chrome reads 127.1, 0x7f000001, 2130706433 and *.localhost as
    loopback, and a name that does not resolve here may still resolve there, so those are refused too."""
    host = (urllib.parse.urlparse(url).hostname or "").rstrip(".").lower()
    if not host:
        return "Blocked private/local address: the URL has no host"
    if host == "localhost" or host.endswith(".localhost"):
        return f"Blocked private/local address {host}"
    if re.fullmatch(r"[0-9a-fx.]+", host):   # numeric forms inet_aton understands (and Chrome too)
        try:
            ip = ipaddress.IPv4Address(socket.inet_aton(host))
            if not ip.is_global or ip.is_multicast:
                return f"Blocked private/local address {host} -> {ip}"
        except OSError:
            pass
    why = await netguard.private_host_reason(url)
    if why:
        return why
    if not await _resolves(host):
        return f"Blocked: the name {host} does not resolve from this PC, so it cannot be checked"
    return None


async def check_url(url: Optional[str], allow_private: bool = False) -> str:
    url = (url or "").strip()
    if not re.match(r"https?://", url, re.I):
        raise Refused("Only http(s) addresses can be opened. Give a full URL such as https://example.com.")
    if not allow_private:
        why = await private_reason(url)
        if why:
            raise Refused(f"{why}. This is the owner's own Chrome; pass allow_private=true only if you really "
                          f"mean to open a local or private-network page.")
    return url


_DENY_DIRS = {".ssh", ".aws", ".gnupg", ".kube", ".docker", "user data", ".azure", ".config", ".claude", ".git",
              "appdata", ".mozilla", ".gemini", ".codex"}
_DENY_NAME = re.compile(
    r"(^\.env|\.mcp_secret|acs_token|^config\.yaml$|^id_(rsa|dsa|ecdsa|ed25519)|\.(pem|key|kdbx|pfx|p12|ppk|db|sqlite3?|ldb)$"
    r"|credential|secret|token|passw|login data|logins\.json|cookies|local state|web data|(^|_)history\.txt$|^history$"
    r"|\.netrc|^_netrc|\.npmrc|\.pypirc|\.pgpass|hosts\.yml)", re.I)


def upload_dirs() -> list:
    """Folders a file may be uploaded from: ACS_UPLOAD_DIRS if set, otherwise the owner's normal document folders."""
    env = [d for d in os.environ.get("ACS_UPLOAD_DIRS", "").split(os.pathsep) if d.strip()]
    if env:
        return [Path(d).resolve() for d in env]
    home = Path.home()
    bases = [home, *home.glob("OneDrive*")]
    dirs = [b / n for b in bases for n in ("Documents", "Downloads", "Desktop", "Pictures", "Videos", "Music")]
    dirs += [ROOT / "data" / "downloads", ROOT / "data" / "saved"]
    return [d.resolve() for d in dirs if d.exists()]


def check_upload_file(path: str) -> str:
    """A file the page will receive. Only files from the allowed folders, never secrets or ACS's own files."""
    if path.startswith(("\\\\", "//")) and not path.startswith("\\\\?\\"):
        raise Refused("Network-share paths (\\\\server\\...) are not uploaded: copy the file to this PC first.")
    try:
        p = Path(path)
        if not p.is_absolute():
            raise Refused(f"'{path}' is not an absolute path. Give the full path, e.g. C:\\Users\\you\\Documents\\resume.pdf.")
        p = p.resolve(strict=True)
    except FileNotFoundError:
        raise Refused(f"File not found: {path}. Check the path and try again.")
    except OSError as e:
        raise Refused(f"Cannot read {path}: {e}")
    if not p.is_file():
        raise Refused(f"{path} is not a file. Give the path of the file itself, not a folder.")
    inside_root = ROOT in p.parents
    safe_in_root = any(d in p.parents for d in (ROOT / "data" / "downloads", ROOT / "data" / "saved"))
    if (_DENY_DIRS & {x.lower() for x in p.parts} and not os.environ.get("ACS_UPLOAD_DIRS")) \
            or _DENY_NAME.search(p.name) or (inside_root and not safe_in_root):
        raise Refused(f"Refused to send {p.name}: it looks like a secret, a login or browser-profile file, or part of "
                      f"ACS itself. Copy the file you mean to upload into your Documents or Downloads folder and use that path.")
    dirs = upload_dirs()
    if not any(d == p or d in p.parents for d in dirs):
        raise Refused(f"{p.name} is outside the folders uploads may come from ({', '.join(map(str, dirs)) or 'none found'}). "
                      f"Copy it into Documents or Downloads, or set ACS_UPLOAD_DIRS to the folder you want.")
    if p.stat().st_size > MAX_UPLOAD_BYTES:
        raise Refused(f"{p.name} is larger than {MAX_UPLOAD_BYTES // 1024 // 1024} MB. Upload a smaller file.")
    return str(p)


# ---------------------------------------------------------------- bridge
async def bridge(cmd: str, args: dict, wait: float = 40) -> dict:
    """Send one command to the extension through the local REST server."""
    try:
        async with httpx.AsyncClient(timeout=wait + 15) as c:
            r = await c.post(f"{_chrome.REST}/ext/browser", headers={"x-acs-token": _chrome.token()},
                             json={"cmd": cmd, "args": args, "wait": wait})
        d = r.json()
    except httpx.ConnectError:
        return {"ok": False, "error": "The ACS server is not running on 127.0.0.1:8900. Start ACS, then try again."}
    except httpx.TimeoutException:
        return {"ok": False, "error": "The ACS server did not answer in time (the PC is probably very busy). The action "
                                      "may still have happened: take a snapshot before repeating it."}
    except Exception as e:
        return {"ok": False, "error": f"browser bridge: {type(e).__name__}: {e}"}
    if r.status_code != 200:
        return {"ok": False, "error": d.get("detail") or d.get("error") or f"HTTP {r.status_code}"}
    if not d.get("ok") and "not connected" in str(d.get("error", "")):
        d["error"] += (". Open Chrome with the ACS Bridge extension enabled (chrome://extensions), "
                       "then try again.")
    return d


def _wait_for(cmd: str, args: dict) -> float:
    t = float(args.get("timeout") or 30)
    if cmd == "batch":
        return 20 + sum(_wait_for(s["cmd"], s.get("args", {})) for s in args.get("steps", []))
    if cmd in ("open", "navigate", "wait"):
        return min(t, 120) + 20
    return max(min(t, 120), 30) + 25   # longer than the extension's own 45 s limit, so its plain error arrives


# ---------------------------------------------------------------- build one step
def _cap(value, default: int, top: int = 50000) -> int:
    """A size the caller asked for, kept inside what an agent's context can hold."""
    try:
        return max(1, min(int(value), top)) if value else default
    except (TypeError, ValueError):
        return default


def _target(p: dict):
    if p.get("x") is not None and p.get("y") is not None:
        return {"x": p["x"], "y": p["y"]}
    return p.get("target")


async def build(action: str, p: dict) -> tuple:
    """Turn one tool-level step into an extension (cmd, args). Raises Refused."""
    if action not in READS | ACTS:
        raise Refused(f"Unknown action '{action}'. Use one of: {', '.join(ACTIONS)}.")
    tab = p.get("tab")
    base = {} if tab is None else {"tab": tab}
    allow_private = bool(p.get("allow_private"))

    if action in ACTS:
        a = {**base, "kind": action, "target": _target(p)}
        if p.get("fast"):
            a["fast"] = True
        if action in ("type", "fill"):
            if p.get("text") is None:
                raise Refused(f"{action} needs text.")
            a.update(text=str(p["text"]), allow_sensitive=_env_on("ACS_BROWSER_ALLOW_SENSITIVE", False))
            if action == "type":
                a.update(clear=bool(p.get("clear")), submit=bool(p.get("submit_after")))
        elif action == "key":
            if not p.get("key"):
                raise Refused("key needs key, e.g. 'Enter', 'Tab', 'ctrl+a'.")
            a.update(key=str(p["key"]), repeat=int(p.get("repeat") or 1),
                     allow_sensitive=_env_on("ACS_BROWSER_ALLOW_SENSITIVE", False))
        elif action == "select":
            if p.get("value") is None:
                raise Refused("select needs value (the option's value or visible text).")
            a["value"] = str(p["value"])
        elif action == "check":
            a["checked"] = bool(p.get("checked", True))
        elif action == "upload":
            files = p.get("files") or []
            if isinstance(files, str):
                files = [files]
            if not files:
                raise Refused("upload needs files: a list of absolute file paths.")
            a["files"] = [check_upload_file(f) for f in files]
        elif action == "drag":
            if not p.get("to"):
                raise Refused("drag needs to (the target to drop on: a ref, css=, text= or role=).")
            a["to"] = p["to"]
        elif action in ("scroll", "scroll_to"):
            a.update(dx=int(p.get("dx") or 0), dy=int(p.get("dy") or 0), to=p.get("to"))
        elif action == "click":
            a.update(modifiers=p.get("modifiers"))
        if action not in ("scroll", "key") and a["target"] is None and action not in ("type",):
            raise Refused(f"{action} needs a target: a ref from snapshot (e12), css=<selector>, text=<visible text>, "
                          f"role=button[name=Save] or x and y.")
        return "act", a

    if action in ("open", "navigate"):
        go = p.get("url") if str(p.get("url")) in ("back", "forward", "reload") else p.get("to")
        if action == "navigate" and go in ("back", "forward", "reload"):
            return "navigate", {**base, "go": go, "timeout": p.get("timeout", 30)}
        return action, {**base, "url": await check_url(p.get("url"), allow_private), "timeout": p.get("timeout", 30)}
    if action == "tabs":
        return "tabs", {"scope": "all" if p.get("scope") == "all" else "acs"}
    if action == "use":
        if p.get("tab") is None:
            raise Refused("use needs tab (an id from tabs).")
        return "use", {"tab": p["tab"]}
    if action == "close":
        return "close", {**base, "all": bool(p.get("all")), "force": bool(p.get("force"))}
    if action == "snapshot":
        return "snapshot", {**base, "mode": p.get("mode") or "interactive", "ref": p.get("target"),
                            "max_chars": _cap(p.get("max_chars"), 12000), "diff": bool(p.get("diff"))}
    if action == "find":
        if not p.get("query"):
            raise Refused("find needs query, e.g. query='sign in button'.")
        return "find", {**base, "query": p["query"], "limit": _cap(p.get("limit"), 20, 100)}
    if action == "text":
        return "text", {**base, "ref": p.get("target"), "max_chars": _cap(p.get("max_chars"), 30000)}
    if action == "screenshot":
        return "screenshot", {**base, "full": bool(p.get("full")), "ref": p.get("target"), "region": p.get("region"),
                              "scale": p.get("scale") or 1}
    if action == "eval":
        if not _env_on("ACS_BROWSER_EVAL", False):
            raise Refused("Running JavaScript in the owner's logged-in pages is switched off, because it can read their "
                          "cookies and data. Use snapshot, find, text and the act actions instead, or ask the owner to "
                          "set ACS_BROWSER_EVAL=1 in .env and restart ACS.")
        if not p.get("js"):
            raise Refused("eval needs js, e.g. js='document.title'.")
        return "eval", {**base, "js": str(p["js"])}
    if action == "console":
        return "console", {**base, "limit": _cap(p.get("limit"), 50, 200), "level": p.get("level") or "all",
                           "clear": bool(p.get("clear"))}
    if action == "network":
        return "network", {**base, "limit": _cap(p.get("limit"), 50, 200), "filter": p.get("filter"),
                           "only": p.get("only"), "clear": bool(p.get("clear"))}
    if action == "status":
        return "status", {}
    if action == "wait":
        until = p.get("until") or "idle"
        if until not in ("load", "idle", "text", "gone", "selector", "time"):
            raise Refused("wait until must be one of load, idle, text, gone, selector, time.")
        return "wait", {**base, "for": until, "value": p.get("value"), "timeout": min(int(p.get("timeout") or 10), 60)}
    if action == "resize":
        if not (p.get("width") and p.get("height")):
            raise Refused("resize needs width and height in pixels.")
        return "resize", {**base, "width": int(p["width"]), "height": int(p["height"]), "mobile": bool(p.get("mobile"))}
    if action == "dialog":
        return "dialog", {**base, "accept": bool(p.get("accept", True)), "text": p.get("text")}
    if action == "record_start":
        return "record", {**base, "action": "start"}
    if action == "record_stop":
        return "record", {**base, "action": "stop"}
    raise Refused(f"Unhandled action {action}.")


# ---------------------------------------------------------------- shape the answer
def _clean(d: dict) -> dict:
    return {k: v for k, v in d.items() if k != "id" and v not in (None, [], {}, "")}


async def _see(res: dict, p: dict, navigated: bool) -> None:
    """Attach what the page looks like now: the full tree after a navigation, otherwise only what changed."""
    r = await bridge("snapshot", {"tab": res.get("tab"), "mode": "interactive", "max_chars": 6000,
                                  "diff": not navigated}, 55)
    if r.get("ok"):
        await _after_url(r, bool(p.get("allow_private")), "snapshot")   # it may have moved on since the action
        if r.get("ok") is False:
            res.clear()
            res.update(r)
            return
        for k in ("tree", "diff", "unchanged", "refs", "truncated"):
            if r.get(k) not in (None, False):
                res[k] = r[k]


def _gif(frames: list) -> dict:
    from PIL import Image
    imgs = []
    for b in frames:
        im = Image.open(io.BytesIO(base64.b64decode(b))).convert("RGB")
        if im.width > 800:
            im = im.resize((800, int(im.height * 800 / im.width)))
        imgs.append(im.convert("P", palette=Image.ADAPTIVE))
    out = ROOT / "data" / "recordings"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"browser-{int(time.time())}.gif"
    imgs[0].save(path, save_all=True, append_images=imgs[1:], duration=700, loop=0, optimize=True)
    return {"gif": str(path), "frames": len(imgs), "bytes": path.stat().st_size}


_PRIVATE_OK: set = set()   # tabs opened or adopted on purpose with allow_private=true (this process only)
_NO_URL_CHECK = {"tabs", "status", "close", "record_start", "record_stop"}


async def _after_url(res: dict, allow_private: bool, action: str) -> None:
    """After every action: a page may have redirected itself (or opened a new tab) onto a private address, and the
    owner may have handed over a localhost tab. Such a tab is closed (adopted ones are only detached) and the
    caller is told, so it never reads that page."""
    if action == "close":
        _PRIVATE_OK.difference_update(list(res.get("closed") or []) + list(res.get("detached") or []))
        return
    if action in _NO_URL_CHECK:
        return
    tab = res.get("tab")
    if allow_private:
        if action in ("open", "navigate", "use"):
            _PRIVATE_OK.add(tab)
        return
    checks = [(tab, res.get("url"))]
    if res.get("opened_tab") is not None:            # a click opened another tab: look at that one too
        t = await bridge("tabs", {"scope": "acs"}, 10)
        checks += [(x.get("tab"), x.get("url")) for x in t.get("tabs", []) if x.get("tab") == res["opened_tab"]]
    for tb, url in checks:
        if tb in _PRIVATE_OK or not (url or "").startswith(("http://", "https://")):
            continue
        why = await private_reason(url)
        if why:
            await bridge("close", {"tab": tb}, 10)
            res.clear()
            res.update(ok=False, error=(f"That tab is on a private/local address ({why}); it was not taken over. "
                                        f"Pass allow_private=true to use it on purpose." if action == "use" else
                                        f"The page went to a private/local address and was closed. {why}"))
            return


async def step(action: str, p: dict) -> dict:
    """One action: guard, send, shape. Never raises: errors come back as {ok: False, error}."""
    try:
        cmd, args = await build(action, p)
    except Refused as e:
        return {"ok": False, "error": str(e)}
    res = await bridge(cmd, args, _wait_for(cmd, args))
    if not res.get("ok"):
        return _clean({"ok": False, "error": res.get("error") or "the extension returned no detail",
                       "tab": res.get("tab"), "dialog": res.get("dialog")})
    if action == "record_stop" and res.get("frames"):
        res = {**{k: v for k, v in res.items() if k != "frames"}, **await asyncio.to_thread(_gif, res["frames"])}
    await _after_url(res, bool(p.get("allow_private")), action)
    if res.get("ok") is False:
        return res
    if action in CHANGING and p.get("see", True):
        await _see(res, p, bool(res.get("navigated")))
    elif action in ("open", "navigate") and p.get("see", True):
        await _see(res, p, True)
    return _clean(_brief(action, res))


_SHOWN: dict = {}   # tab -> (url, title) last put in a reply


def _brief(action: str, res: dict) -> dict:
    """Drop what the caller already knows, so a reply costs an agent less to read: the address and title of an
    unchanged page, the target it named itself (`did` says it), and the values that only mean "as usual"."""
    out = {k: v for k, v in res.items() if not ((k, v) in (("navigated", False), ("loaded", True), ("status", 200),
                                                        ("input", "real")) or k in ("target", "waited_ms"))}
    tab, shown = out.get("tab"), (out.get("url"), out.get("title"))
    if (action in ACTS or action == "wait") and not out.get("navigated") and _SHOWN.get(tab) == shown:
        out.pop("url", None)
        out.pop("title", None)
    if tab is not None:
        _SHOWN[tab] = shown
    return out


async def run(action: str, p: dict) -> dict:
    """Entry point for the MCP tool. `steps` runs a list of {action, ...params} and stops at the first error."""
    if is_public():
        return {"ok": False, "error": "browser() drives the owner's own Chrome with their logins, so it is not "
                                      "available on the public endpoint. Use crawl(url) or search(query) here."}
    if action == "steps":
        out, steps = [], p.get("steps") or []
        if not steps:
            return {"ok": False, "error": "steps needs a list like [{'action': 'click', 'target': 'e3'}, ...]."}
        for i, s in enumerate(steps[:30]):
            if not isinstance(s, dict) or not s.get("action"):
                return {"ok": False, "failed_step": i + 1, "results": out,
                        "error": f"Step {i + 1} must be an object with an 'action', like {{'action': 'click', 'target': 'e3'}}."}
            sub = {**{k: v for k, v in p.items() if k in ("tab", "allow_private", "fast")}, **s,
                   "see": False if i < len(steps) - 1 else s.get("see", p.get("see", True))}
            r = await step(str(s.get("action", "")), sub)
            if r.pop("b64", None):   # pictures do not travel inside steps: they would flood the caller's context
                r["note"] = "screenshot taken but not returned inside steps; call screenshot on its own"
            out.append(_clean({"step": i + 1, "action": s.get("action"), **r}))
            if r.get("ok") is False:
                return {"ok": False, "failed_step": i + 1, "results": out,
                        "error": f"Step {i + 1} ({s.get('action')}) failed: {r.get('error')}"}
            if r.get("tab") is not None and "tab" not in p:
                p = {**p, "tab": r["tab"]}   # later steps keep working in the tab the first one opened
        return {"ok": True, "results": out}
    return await step(action, p)
