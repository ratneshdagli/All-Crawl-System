import asyncio

from acs import router
from acs.models import CrawlRequest, CrawlResult

WALL = "<html><title>Just a moment...</title><body>Checking your browser. cf-chl-bypass</body></html>"


def test_plain_playwright_goes_last_after_a_bot_wall(monkeypatch):
    seen = []

    def layer(name):
        async def fetch(req):
            seen.append(name)
            return CrawlResult(url=req.url, task=req.task, success=True, layer=name, html=WALL, status_code=403)
        return type("L", (), {"fetch": staticmethod(fetch), "_AVAILABLE": True})

    names = ["curl_cffi", "playwright", "patchright", "scrapling"]
    for name in names:
        monkeypatch.setitem(router.LAYER_MODULES, name, layer(name))
    monkeypatch.setattr(router, "STEALTH_CHAINS", {"auto": names})
    monkeypatch.setattr(router.offload, "OFFLOADABLE", set())
    monkeypatch.setattr(router.limits, "browser_slot", lambda wait=0: router.contextlib.nullcontext())
    router._domain_memory.clear()
    router._layer_failures.clear()
    asyncio.run(router._layer_chain(CrawlRequest(url="https://wall.example/", task="text")))
    assert seen == ["curl_cffi", "scrapling", "patchright", "playwright"]
