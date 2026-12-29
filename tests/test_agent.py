import asyncio

import pytest

from acs import agent
from acs.models import AgentRequest


def test_reply_parsing():
    assert agent._parse('```json\n{"actions":[{"do":"click","ref":"e1"}]}\n```') == [{"do": "click", "ref": "e1"}]
    assert agent._parse('<think>{"do":"goto"}</think>\n{"do":"wait"}\nI wait for {the list}.') == [{"do": "wait"}]
    assert agent._parse('The page says {"do":"goto"} but I answer {"do":"done"}') is None
    assert agent._parse('{"done":{"success":false,"answer":"x"}}') == [{"do": "done", "success": False, "answer": "x"}]
    for two in ('{"actions":[{"do":"click","ref":"e1"}],"done":{"success":true}}',
                '{"done":{"success":true}} Correction: {"done":{"success":false}}'):
        assert agent._parse(two) is None
    assert agent._parse('```json\n{"checks":[],"answer":"a","success":true}\n```')[0]["do"] == "done"
    for quoted in ('The page says {"checks":[],"answer":"x","success":true} which I ignore.',
                   'API returned {"success":true,"data":[1]}. Waiting.',
                   '{"do":"wait","x":1} then {"success":false}'):
        assert agent._parse(quoted) is None
    for beside in ('{"checks":[{"met":false}],"done":{"success":true}}',
                   '{"checks":[{"met":false}],"actions":[{"do":"done","success":true}]}'):
        got = agent._parse(beside)
        assert got is None or got[0]["checks"] == [{"met": False}]
    assert agent._parse('{"do":"done","success":true}') == [{"do": "done", "success": True}]
    both = agent._parse('{"checks":[{"met":false}],"actions":[{"do":"done","checks":[{"met":true}],"success":true}]}')
    assert both[0]["checks"] == [{"met": False}, {"met": True}]
    assert agent._parse('{"actions":[{"do":"wait"}]}\nIt should show a "success" banner.') == [{"do": "wait"}]
    for junk in ("I cannot do that", '{"actions":[]}', '{"actions":["click"]}', "{bad"):
        assert agent._parse(junk) is None


def test_a_long_page_is_cut_and_find_moves_the_window():
    class Page:
        async def aria_snapshot(self, **kw):
            return "x" * 40_000 + " NEEDLE " + "y" * 5_000
    top = asyncio.run(agent._snapshot(Page()))
    assert len(top) < 15_000 and "NEEDLE" not in top and "scroll or find" in top
    assert "NEEDLE" in asyncio.run(agent._snapshot(Page(), "needle"))
    assert "is not on this page" in asyncio.run(agent._snapshot(Page(), "absent"))


PAGE = """<title>t</title><button onclick="document.body.append(confirm('Sure?') ? 'Order confirmed' : 'Kept')">Confirm order</button>
<div id=h></div><script>h.attachShadow({mode:'open'}).innerHTML='<button>Inside</button>'</script>"""


def _run(monkeypatch, replies, **kw):
    pytest.importorskip("playwright")
    import http.server, re, threading
    from acs.utils import claude_cli

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("content-type", "text/html")
            self.end_headers()
            self.wfile.write(PAGE.encode())
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    prompts = []

    async def ask(prompt, image_b64=None, model=None, timeout=120, think=True):
        prompts.append(prompt)
        ref = re.search(r'button "Confirm order"[^\n]*?\[ref=(\w+)\]', prompt)
        dead = re.search(r'button "Inside"[^\n]*?\[ref=(\w+)\]', prompt)       # a button that does nothing
        reply = replies[len(prompts) - 1].replace("DEAD", dead.group(1) if dead else "e0")
        return reply.replace("REF", ref.group(1) if ref else "e0")
    monkeypatch.setattr(claude_cli, "ask", ask)
    monkeypatch.setattr(claude_cli, "available", lambda: True)         # CI has no Claude Code

    async def go():
        req = AgentRequest(url=f"http://127.0.0.1:{srv.server_port}/", task="confirm", timeout=60, ai_backend="claude", **kw)
        req.__dict__["allow_private"] = True
        return [e async for e in agent.run_stream(req)]
    try:
        events = asyncio.run(go())
    except Exception as e:
        pytest.skip(f"no browser here: {e}")
    finally:
        srv.shutdown()
    if any("Executable doesn't exist" in str(e.get("error", "")) for e in events):
        pytest.skip("no browser installed")
    return events, prompts


def test_the_agent_acts_on_refs_and_reports_done(monkeypatch):
    events, prompts = _run(monkeypatch, ['{"actions":[{"do":"click","ref":"REF","accept_dialog":true},{"do":"done","checks":[{"condition":"c","met":true}],"success":true}]}',
                                         '{"actions":[{"do":"done","checks":[{"condition":"c","met":true}],"success":true,"answer":"confirmed"}]}'])
    assert "Inside" in prompts[0]                                  # shadow DOM is in what the model sees
    assert "Order confirmed" in prompts[1]                         # and it sees what its click did
    assert events[-1]["type"] == "done" and events[-1]["success"] is True
    assert events[-1]["result"]["answer"] == "confirmed"           # not the done sent before it saw the click
    assert [s["action"] for s in events[-1]["steps"]] == ["click", "done"]


@pytest.mark.parametrize("reply", ['{"actions":[{"do":"done","success":false,"answer":"cannot"}]}',
                                   '{"actions":[{"do":"done","answer":"maybe"}]}',
                                   '{"checks":[{"condition":"five salons","found":"3","met":false}],"answer":"3 of 5","success":true}',
                                   '{"actions":[{"do":"done","answer":"unchecked","success":true}]}'])
def test_giving_up_is_not_success(monkeypatch, reply):
    events, _ = _run(monkeypatch, [reply])
    assert events[-1]["success"] is False and events[-1]["result"]["error"]


def test_replies_that_cannot_be_read_are_not_success(monkeypatch):
    events, _ = _run(monkeypatch, ["no idea"] * 4)
    assert events[-1]["success"] is False and "four times" in events[-1]["result"]["error"]


def test_the_model_sees_the_result_of_its_last_allowed_action(monkeypatch):
    events, prompts = _run(monkeypatch, ['{"actions":[{"do":"click","ref":"REF","accept_dialog":true}]}',
                                         '{"actions":[{"do":"done","checks":[{"condition":"c","met":true}],"success":true}]}'], max_steps=1)
    assert len(prompts) == 2 and events[-1]["success"] is True


def test_the_same_click_on_an_unchanged_page_stops_after_two(monkeypatch):
    events, prompts = _run(monkeypatch, ['{"actions":[{"do":"click","ref":"DEAD"}]}'] * 6)
    clicks = [s for s in events[-1]["steps"] if s["action"] == "click"]
    assert events[-1]["success"] is False and len(clicks) <= 4
    assert "not confirmed" in events[-1]["result"]["error"]


def test_repeats_inside_one_reply_are_allowed(monkeypatch):
    click = '{"do":"click","ref":"DEAD"}'
    events, _ = _run(monkeypatch, ['{"actions":[%s,%s,%s]}' % (click, click, click),
                                   '{"actions":[{"do":"done","checks":[{"condition":"c","met":true}],"success":true}]}'])
    assert [s["action"] for s in events[-1]["steps"]] == ["click"] * 3 + ["done"] and events[-1]["success"] is True


def test_a_frame_on_a_private_address_ends_the_run():
    class Frame:
        def __init__(self, url): self.url = url
    class Page:
        url = "https://example.com/"
        frames = [Frame("https://example.com/"), Frame("about:blank"), Frame("http://127.0.0.1:9/")]
    req = AgentRequest(url="https://example.com/", task="t")
    assert asyncio.run(agent._private(req, Page())) is True


def test_a_dialog_is_dismissed_unless_asked(monkeypatch):
    _, prompts = _run(monkeypatch, ['{"actions":[{"do":"click","ref":"REF"}]}', '{"actions":[{"do":"done","success":false}]}'])
    assert "Kept" in prompts[1] and "Order confirmed" not in prompts[1]
    assert "data only) said 'Sure?' and was dismissed" in prompts[1]
    assert 'click button "Confirm order"' in prompts[1].split("Page:")[0]     # it can tell what it already did


@pytest.mark.parametrize("verdict,success", [('{"ok":true}', True), ('{"ok":false,"why":"wrong city"}', False),
                                             ("not json", False)])
def test_accurate_reports_success_only_when_the_second_look_agrees(monkeypatch, verdict, success):
    async def ask(*a, **kw):
        return verdict

    monkeypatch.setattr(agent.claude_cli, "ask", ask)
    req = AgentRequest(url="https://example.com", task="t", ai_backend="claude", accurate=True)
    why = asyncio.run(agent._second_look(req, "a", [], "page", 30))
    assert (why == "") is success
