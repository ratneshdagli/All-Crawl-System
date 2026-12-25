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


def test_company_names_in_tables_and_lists_survive_extraction():
    from acs.utils.extract import extract
    prose = "<p>" + "This survey looks at how adults use online platforms in daily life. " * 8 + "</p>"
    table = ("<table><tr><th>Name</th><th>Share</th></tr><tr><td>Facebook</td><td>69</td></tr>"
             "<tr><td>\n              &nbsp;Reddit\n            </td><td>40</td></tr></table>")
    listing = "<ul><li><a href='/g'>Google</a></li><li>Apple</li></ul>"
    share = "<ul><li><a href='/s'>Twitter</a></li><li><a href='/e'>Email</a></li></ul>"
    md = extract(f"<html><body><article>{prose}{table}{listing}{share}{prose}</article></body></html>",
                 output_format="markdown", include_tables=True, include_links=True, favor_recall=True)
    assert "| Facebook | 69" in md and "Reddit | 40" in md and "Google" in md and "Twitter" not in md and "\u2063" not in md


def test_a_site_crawl_fetches_several_pages_at_once_and_each_page_once(monkeypatch):
    import asyncio
    from acs import router, spider
    from acs.models import CrawlResult
    live, peak, fetched = 0, 0, []

    async def run(req):
        nonlocal live, peak
        live, peak = live + 1, max(peak, live + 1)
        await asyncio.sleep(0.01)
        live -= 1
        fetched.append(req.url)
        links = "".join(f"<a href='/p{i}'>x</a>" for i in range(8)) + "<a href='/'>home</a>"
        return CrawlResult(url=req.url, task="html", success=True, layer="curl_cffi", html=links)

    monkeypatch.setattr(router, "run", run)

    async def go():
        return [e async for e in spider.run_spider("https://site.test/", depth=2, max_pages=7)]

    events = asyncio.run(go())
    assert len(fetched) == len(set(fetched)) == 7 and peak == spider.AT_ONCE == 3
    assert [e["page"] for e in events if e["type"] == "crawled"] == list(range(1, 8))


def test_review_findings_share_bars_every_item_and_whole_words():
    from acs.research import extract_window
    from acs.utils.extract import extract
    from acs.utils.quoted import unquoted
    prose = "<p>" + "This survey looks at how adults use online platforms in daily life. " * 8 + "</p>"
    share = "<ul><li>Share</li><li>Facebook</li><li>Twitter</li></ul><ul class='social'><li>Intro</li><li>Reddit</li></ul>"
    md = extract(f"<html><body><article>{prose}{share}{prose}</article></body></html>",
                 output_format="markdown", include_links=True, favor_recall=True)
    assert "Facebook" not in md and "Reddit" not in md
    text = "item price\n" * 1000 + "the warranty lasts two years\n" + "filler words\n" * 1000
    window = extract_window(text, "what is the warranty? mention all conditions", 4000)
    assert window.startswith(text[:2400]) and "warranty lasts" in window and len(window) <= 4000
    assert unquoted({"name": "art", "change": -5}, "<p>Start of the sale: -5%</p>") == ["name"]
    page = "<p>Rated 4.5 stars, up 20, costs 4,500 or 1.299,50</p>"
    assert unquoted({"a": "$4,500", "b": 1299.5, "c": 4500}, page) == []
    assert unquoted({"d": -20, "e": "$45", "f": "$4,500"}, "<p>Rated 4.5 stars, up 20</p>") == ["d", "e", "f"]
