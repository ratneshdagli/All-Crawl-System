"""The operation log records tool calls (including failures) and never writes secrets."""
import asyncio
import json

from acs.utils import failure_log as fl


def _lines():
    return [json.loads(l) for l in fl.OPS_FILE.read_text(encoding="utf-8").splitlines()]


def test_tool_call_logged_and_secrets_redacted():
    async def boom():
        raise ValueError("kaput-7731")

    try:
        asyncio.run(fl.logged_call("crawl", {"url": "https://x.test", "proxy": "http://u:pw@host", "h": "a" * 5000}, boom))
    except ValueError:
        pass
    start, end = _lines()[-2:]
    assert start["args"]["proxy"] == "<redacted>" and len(start["args"]["h"]) < 700
    assert end["success"] is False and "kaput-7731" in end["error"] and "ValueError" in end["traceback"]


def test_visible_text_ignores_gt_inside_attributes():
    from acs.utils.detect import visible_lines, visible_text

    html = """<p data-mw='{"wt":"<code>x</code>"}'>Hello</p><div title="a > b">World</div><a href=x>it's</a>"""
    assert visible_lines(html).split("\n") == ["Hello", "World", "it's"]
    assert visible_text(html) == "Hello World it's"
