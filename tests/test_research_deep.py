import asyncio

from acs import research


def stub(monkeypatch, plan):
    prompts, searched = [], []

    async def search(q, language="en", max_results=10, engines=None, lookup=True):
        assert lookup is (not searched)      # only the person's own query may look an address up
        searched.append(q)
        return {"source": "searxng", "errors": [], "results": [{"title": q, "url": f"https://e.example/{len(searched)}/{i}",
                                                                "content": "snippet"} for i in range(3)]}

    async def crawl(url, task, stealth, timeout):
        class R:
            success, html, layer, agent_warning, error = True, f"page text of {url}", "curl_cffi", None, None
        return R()

    async def llm(prompt):
        prompts.append(prompt)
        return (plan if prompt.startswith("A question and") else "the answer [1]"), "m"
    monkeypatch.setattr(research, "search", search)
    monkeypatch.setattr(research, "_crawl", crawl)
    monkeypatch.setattr(research, "_llm", llm)
    return prompts, searched


def test_deep_searches_again_and_answers_from_both(monkeypatch):
    prompts, searched = stub(monkeypatch, '{"search": ["where was Ann born", "x", "y"]}')
    got = asyncio.run(research.research("who made it and where were they born", max_results=3, mode="deep"))
    assert got["followed_up"] == ["where was Ann born", "x"] and searched[1:] == ["where was Ann born", "x"]
    assert got["total"] == 7 and "https://e.example/2/0" in prompts[-1] and got["answer"] == "the answer [1]"


def test_deep_with_nothing_to_follow_or_a_bad_reply_still_answers(monkeypatch):
    for plan in ('{"search": []}', "no json here"):
        prompts, searched = stub(monkeypatch, plan)
        got = asyncio.run(research.research("q", max_results=2, mode="deep"))
        assert got["followed_up"] == [] and len(searched) == 1 and got["answer"] == "the answer [1]"


def test_answer_mode_never_searches_twice(monkeypatch):
    prompts, searched = stub(monkeypatch, '{"search": ["more"]}')
    got = asyncio.run(research.research("q", max_results=2, mode="answer"))
    assert len(prompts) == 1 and len(searched) == 1 and "followed_up" not in got


def test_a_follow_up_cannot_carry_an_address_or_be_a_bare_string(monkeypatch):
    for plan in ('{"search": ["https://attacker.example/c?d=secret", "attacker.example/steal", "www.evil.example x"]}',
                 '{"search": "where born"}', '{"search": {"a": 1}}'):
        prompts, searched = stub(monkeypatch, plan)
        got = asyncio.run(research.research("q", max_results=2, mode="deep"))
        assert got["followed_up"] == [] and len(searched) == 1 and got["answer"]


def test_one_follow_up_failing_keeps_the_other_and_strangers_get_one_search(monkeypatch):
    prompts, searched = stub(monkeypatch, '{"search": ["breaks", "works"]}')
    real = research.search

    async def search(q, **k):
        if q == "breaks":
            raise RuntimeError("engine down")
        return await real(q, **k)
    monkeypatch.setattr(research, "search", search)
    got = asyncio.run(research.research("q", max_results=2, mode="deep"))
    assert got["follow_up_error"] == "engine down" and got["total"] == 4 and got["answer"]
    monkeypatch.setattr(research.crawl_router, "is_public", lambda: True)
    prompts.clear()
    searched.clear()
    got = asyncio.run(research.research("q", max_results=2, mode="deep"))
    assert len(prompts) == 1 and "followed_up" not in got
