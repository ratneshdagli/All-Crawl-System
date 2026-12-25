from acs.research import _best_passages


def test_keeps_the_opening_and_the_passage_that_answers():
    page = "\n".join(["Ada Lovelace"] + [f"Filler line {i} about gardens." for i in range(400)]
                     + ["She was born on 10 December 1815 in London."])
    out = _best_passages(page, "When was Ada Lovelace born?", 1000)
    assert out.startswith("Ada Lovelace") and "10 December 1815" in out and "[...]" in out and len(out) <= 1000


def test_short_or_unrelated_pages_are_left_as_they_start():
    assert _best_passages("short", "anything", 1000) == "short"
    assert _best_passages("abc " * 1000, "zebra", 100) == ("abc " * 1000)[:100]
    assert _best_passages("abc " * 10, "zebra", 0) == "abc " * 10


def test_extract_reads_the_matching_passage_of_a_long_page(monkeypatch):
    from fastapi.testclient import TestClient
    from acs import server
    from acs.utils import claude_cli
    seen = {}

    async def ask(prompt, **kwargs):
        seen["prompt"] = prompt
        return "{}"

    monkeypatch.delenv("ACS_ROLE", raising=False)
    monkeypatch.setattr(claude_cli, "ask", ask)      # no model in tests
    page = "<body>" + "<p>Nothing to see in this ordinary line of filler text.</p>" * 600 + "<p>The warranty lasts 27 months.</p></body>"
    TestClient(server.app, base_url="http://127.0.0.1:8900", raise_server_exceptions=False).post(
        "/extract", json={"html": page, "instruction": "how long is the warranty?", "ai_backend": "claude"})
    assert "27 months" in seen.get("prompt", "")


def test_values_that_are_not_on_the_page_are_named():
    from acs.utils.quoted import unquoted
    html = "<p>Red Kettle costs 1.299,50 € and ships in 2 days</p><a href='/kettle'>buy</a>"
    right = {"name": "Red Kettle", "price": 1299.5, "shown": "$1299.50", "url": "/kettle", "stock": True}
    assert unquoted(right, html) == []
    assert unquoted({"items": [{"name": "Blue Kettle", "price": 999}]}, html) == ["items[0].name", "items[0].price"]
