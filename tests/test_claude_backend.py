"""The claude backend: locked down, never on the public endpoint, and it reads the CLI's answer (no CLI is run)."""
import asyncio
import json

import pytest

from acs.utils import claude_cli


def test_it_has_nothing_to_act_with():
    cmd = claude_cli._command()
    assert cmd[cmd.index("--tools") + 1] == ""
    assert {"--strict-mcp-config", "--safe-mode", "--no-session-persistence"} <= set(cmd)


def test_the_public_endpoint_cannot_spend_the_owners_plan(monkeypatch):
    monkeypatch.setenv("ACS_PUBLIC", "1")
    assert not claude_cli.available()
    with pytest.raises(RuntimeError, match="public"):
        asyncio.run(claude_cli.ask("hi"))


def test_reads_the_answer_and_says_why_there_is_none():
    ok = json.dumps({"type": "system"}) + "\n" + json.dumps({"type": "result", "result": " {} ", "is_error": False})
    assert claude_cli._result(ok, "") == "{}"
    with pytest.raises(RuntimeError, match="logged in"):
        claude_cli._result("", "please run /login")
    with pytest.raises(RuntimeError, match="limit"):
        claude_cli._result(json.dumps({"type": "result", "result": "usage limit reached", "is_error": True}), "")


def test_the_agents_request_can_launch_a_browser():
    """run_agent crashed on every call: the browser guard read req.proxy, which AgentRequest does not have."""
    from acs.models import AgentRequest
    from acs.utils import egress
    req = AgentRequest(url="https://example.com")
    asyncio.run(egress.for_browser(req))
    asyncio.run(egress.for_request(req))
