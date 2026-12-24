import asyncio

from acs import lookup, research


def test_only_explicit_questions_trigger_a_lookup():
    assert lookup.plan("typer pypi latest stable version install") == ("package", ("pypi", "typer"))
    assert lookup.plan("latest version of requests on pypi") == ("package", ("pypi", "requests"))
    assert lookup.plan("go.uber.org/zap go latest stable version") == ("package", ("go", "go.uber.org/zap"))
    assert lookup.plan("git homebrew latest stable version") == ("package", ("homebrew", "git"))
    assert lookup.plan("vitejs/vite latest stable GitHub release tag")[0] == "github"
    assert lookup.plan("Oracle Corporation Q19900 founded inception year")[0] == "founded"
    assert lookup.plan("https://uvicorn.dev/contributing/ first heading") == ("page", "https://uvicorn.dev/contributing/")
    assert lookup.plan("how to install the newest zod from npm") == ("package", ("npm", "zod"))
    for plain in ("how to install a go kart engine", "best pub near me", "npm vs yarn which is better",
                  "rust borrow checker explained", "who founded the Red Cross", "release the kraken meaning",
                  "latest news on the go compiler team", "python packaging tutorial"):
        assert lookup.plan(plain) is None, plain


def test_the_official_hit_comes_first_and_web_hits_stay(monkeypatch):
    async def official(q):
        return [{"url": "https://pypi.org/project/x/", "title": "x", "content": "x 1.0", "source": "lookup:pypi"}]

    async def engines(*a, **k):
        return [{"url": f"https://e.example/{i}", "title": "zzz9 pypi", "content": "zzz9"} for i in range(3)]

    monkeypatch.setattr(research.official, "lookup", official)
    monkeypatch.setattr(research.searxng, "search", engines)
    out = asyncio.run(research.search("zzz9 pypi version"))
    assert [h["url"] for h in out["results"]][:2] == ["https://pypi.org/project/x/", "https://e.example/0"]
    assert out["total"] == 4 and "lookup:pypi" in out["source"]
