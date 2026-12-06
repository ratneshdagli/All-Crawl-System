"""
Agent-Reach layer — reads social platform URLs via the agent-reach CLI.
Requires: `uv tool install agent-reach` and `agent-reach add <channel>` per platform.
Falls back gracefully with success=False if agent-reach is not set up or the channel is missing.
"""
import asyncio
import json
import os
import re
import shutil
import urllib.parse

from acs.utils.limits import run_proc
from acs.models import CrawlRequest, CrawlResult

_SOCIAL_HOSTS = {
    "linkedin.com": "linkedin",
    "www.linkedin.com": "linkedin",
    "reddit.com": "reddit",
    "www.reddit.com": "reddit",
    "old.reddit.com": "reddit",
    "twitter.com": "twitter",
    "x.com": "twitter",
    "www.twitter.com": "twitter",
    "youtube.com": "youtube",
    "www.youtube.com": "youtube",
    "m.youtube.com": "youtube",
    "youtu.be": "youtube",
    "github.com": "github",
    "www.github.com": "github",
}
CHANNELS = set(_SOCIAL_HOSTS.values())
PUBLIC_CHANNELS = {"github", "youtube"}   # need no login, so safe on the public endpoint
_TRANSCRIPT_LANGS = ("en", "hi")


def detect_channel(url: str) -> str | None:
    try:
        host = urllib.parse.urlparse(url).hostname or ""
    except ValueError:
        return None
    host = host.lower()
    # country and mobile hosts are the same site: in.linkedin.com, m.youtube.com, old.reddit.com
    return _SOCIAL_HOSTS.get(host) or _SOCIAL_HOSTS.get(re.sub(r"^(?:www|m|mobile|old|new|[a-z]{2})\.", "", host))


def is_video(url: str) -> bool:
    if detect_channel(url) != "youtube":
        return False
    parsed = urllib.parse.urlparse(url)
    return parsed.hostname == "youtu.be" or parsed.path.startswith(("/watch", "/shorts", "/live"))


def _ar_bin() -> str | None:
    return shutil.which("agent-reach")


async def run_cli(args: list, timeout: int):
    """Run agent-reach. Returns (parsed JSON or None, raw stdout, stderr)."""
    try:   # stdin is DEVNULL: inheriting the MCP stdio pipe hangs the child
        _, stdout, stderr = await run_proc(_ar_bin(), *args, timeout=timeout,
                                           env={**os.environ, "PYTHONUTF8": "1"})
    except asyncio.TimeoutError:
        raise TimeoutError(f"agent-reach timed out after {timeout}s")
    raw = stdout.decode("utf-8", errors="replace").strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = None
    return data, raw, stderr.decode("utf-8", errors="replace").strip()


def items_text(data: dict) -> str:
    """Flatten agent-reach's {"items": [{title, url, author, text}]} reply. Empty reply -> ""."""
    blocks = []
    for item in data.get("items") or []:
        head = " | ".join(str(item[k]) for k in ("title", "author", "url") if item.get(k))
        blocks.append("\n".join(x for x in (head, item.get("text") or "") if x))
    return "\n\n".join(blocks).strip()


async def _transcript(url: str, timeout: int) -> str:
    note = "no subtitles found"
    for lang in _TRANSCRIPT_LANGS:
        try:
            data, _, _ = await run_cli(["youtube", "subtitle", url, "--lang", lang], timeout)
        except Exception as e:
            return f"Transcript unavailable: {e}"
        if data and data.get("ok"):
            items = data.get("items") or []
            text = "\n".join(i.get("text") or "" for i in items).strip()
            if text:
                return f"Transcript ({lang}):\n{text}"
        err = (data or {}).get("error") or {}
        note = err.get("message") or note
        if err.get("code") == "RATE_LIMITED":
            break
    return f"Transcript unavailable: {note[:200]}"


async def fetch(req: CrawlRequest) -> CrawlResult:
    def fail(msg: str) -> CrawlResult:
        return CrawlResult(url=req.url, task=req.task, success=False, layer="agent_reach", error=msg)

    if not _ar_bin():
        return fail("agent-reach not installed (run: uv tool install agent-reach)")
    channel = detect_channel(req.url)
    if not channel:
        return fail(f"no agent-reach channel for {req.url}")
    if urllib.parse.urlparse(req.url).scheme not in ("http", "https"):
        return fail("only http(s) URLs are supported")

    timeout = max(req.timeout or 60, 60)
    try:
        data, raw, err = await run_cli(["read", req.url], timeout)
        if data is None:
            return fail(err or raw or "agent-reach returned empty output")

        if not data.get("ok", False):
            err_obj = data.get("error") or {}
            msg = err_obj.get("message", str(err_obj))
            # Channel not set up → surface clearly
            if err_obj.get("code") in ("NEED_SETUP", "CHANNEL_NOT_FOUND"):
                msg = (f"Channel '{channel}' not configured. "
                       f"Open Chrome, log in to {channel}, then run: agent-reach add {channel}")
            return fail(msg)

        content = items_text(data)
        if not content:
            return fail("agent-reach returned no content")
        if is_video(req.url):
            content += "\n\n" + await _transcript(req.url, timeout)

        return CrawlResult(url=req.url, task=req.task, success=True, layer="agent_reach", html=content)
    except Exception as e:
        return fail(str(e))
