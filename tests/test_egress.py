"""The DNS-pinning proxy, against a local server only (no network)."""
import asyncio

import httpx

from acs import router
from acs.models import CrawlResult
from acs.utils import egress


async def _origin(reader, writer):
    await reader.readuntil(b"\r\n\r\n")
    writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\nConnection: close\r\n\r\nsecret")
    await writer.drain()
    writer.close()


async def _get(url):
    async with httpx.AsyncClient(proxy=await egress.proxy_url(), trust_env=False, timeout=10) as c:
        return await c.get(url)


def test_local_and_rebound_hosts_are_refused(monkeypatch):
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ACS_PIN_DNS"):
        monkeypatch.delenv(key, raising=False)

    async def main():
        origin = await asyncio.start_server(_origin, "127.0.0.1", 0)
        port = origin.sockets[0].getsockname()[1]
        loop, real = asyncio.get_running_loop(), asyncio.get_running_loop().getaddrinfo

        async def fake(host, p, **kw):      # a name that now points at this machine
            if host == "rebind.example":
                return await real("127.0.0.1", p, **kw)
            return await real(host, p, **kw)
        monkeypatch.setattr(loop, "getaddrinfo", fake)

        assert (await _get(f"http://127.0.0.1:{port}/")).status_code == 403
        assert (await _get(f"http://rebind.example:{port}/")).status_code == 403
        origin.close()

    asyncio.run(main())


def test_it_connects_to_the_address_it_checked(monkeypatch):
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ACS_PIN_DNS"):
        monkeypatch.delenv(key, raising=False)

    async def main():
        origin = await asyncio.start_server(_origin, "127.0.0.1", 0)
        port = origin.sockets[0].getsockname()[1]

        async def checked(host, p):         # stands in for a public address, so the forwarding itself can be tested
            return ["127.0.0.1"] if host == "public.example" else []
        monkeypatch.setattr(egress, "public_addresses", checked)

        r = await _get(f"http://public.example:{port}/page?q=1")
        assert (r.status_code, r.text) == (200, "secret")
        origin.close()

    asyncio.run(main())


def test_off_switches(monkeypatch):
    monkeypatch.setenv("ACS_PIN_DNS", "0")
    assert asyncio.run(egress.proxy_url()) is None


def test_text_output_keeps_link_urls():
    """An agent needs the URLs to follow links; the benchmark strips them on its own side."""
    from acs import router
    from acs.models import CrawlResult
    html = "<html><body><article><h1>Title</h1><p>" + 'Read <a href="https://example.org/very/long/path">this part</a> of it. ' * 30 + "</p></article></body></html>"
    page = CrawlResult(url="https://example.com/", task="text", success=True, layer="httpx", html=html)
    assert "example.org" in router._postprocess_text(page).html
    assert "example.org" in router._postprocess_markdown(page).html


def test_markdown_and_text_keep_the_title_and_headings():
    """LexBench: documentation pages lost their title and every section heading."""
    body = "words here and there, enough to count. " * 30
    html = (f"<html><body><div class='doc'><h1>Run a Deployment</h1><p>{body}</p>"
            f"<h2>Objectives<a class='td-heading-self-link' href='#objectives' aria-label='Heading self-link'></a></h2><ul><li>create one deployment here</li></ul><p>{body}</p></div></body></html>")
    page = CrawlResult(url="https://docs.example/", task="markdown", success=True, layer="httpx", html=html)
    md = router._postprocess_markdown(page).html
    assert md.startswith("# Run a Deployment") and "## Objectives" in md and "\\#" not in md
    assert md.count("Run a Deployment") == 1
    assert "Run a Deployment" in router._postprocess_text(page).html
