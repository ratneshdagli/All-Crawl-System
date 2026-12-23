"""Endpoint discovery: combines sitemap parsing, Katana (Go), gau/waybackurls, and Playwright link extraction."""
import asyncio
import re
import time
import urllib.parse
from html import unescape as html_unescape
from typing import List, Optional, Set

import httpx

from acs.utils.limits import run_proc
from acs.models import CrawlRequest, CrawlResult
from acs.utils.netguard import httpx_guard
from acs.utils import egress

# Go binaries — install with: go install github.com/projectdiscovery/katana/cmd/katana@latest
# and: go install github.com/lc/gau/v2/cmd/gau@latest
# and: go install github.com/tomnomnom/waybackurls@latest
_KATANA = "katana"
_GAU = "gau"
_WAYBACKURLS = "waybackurls"


async def _run_tool(cmd: List[str], timeout: int = 60) -> List[str]:
    """Run a CLI tool and return stdout lines."""
    try:
        _, out, _ = await run_proc(*cmd, timeout=timeout)
        return [l.strip() for l in out.decode("utf-8", errors="replace").splitlines() if l.strip()]
    except (FileNotFoundError, asyncio.TimeoutError, Exception):
        return []


async def _sitemap_urls(base_url: str, timeout: int = 15) -> Set[str]:
    """sitemap.xml plus any Sitemap: lines in robots.txt; follows a sitemap index one level down."""
    parsed = urllib.parse.urlparse(base_url)
    root = f"{parsed.scheme}://{parsed.netloc}"
    urls: Set[str] = set()
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, proxy=await egress.proxy_url(),
                                     event_hooks={"request": [httpx_guard]}) as client:
            maps = {f"{root}/sitemap.xml"}
            try:
                robots = await client.get(f"{root}/robots.txt")
                if robots.status_code == 200:
                    maps |= set(re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots.text)[:10])
            except Exception:
                pass
            nested: Set[str] = set()
            for sm in maps:
                try:
                    r = await client.get(sm)
                except Exception:
                    continue
                if r.status_code == 200:
                    locs = [html_unescape(m.strip()) for m in re.findall(r"<loc>([^<]+)</loc>", r.text)]
                    (nested if "<sitemapindex" in r.text else urls).update(locs)
            for sm in list(nested)[:10]:   # ponytail: first 10 child sitemaps only
                try:
                    r = await client.get(sm)
                    if r.status_code == 200:
                        urls.update(html_unescape(m.strip()) for m in re.findall(r"<loc>([^<]+)</loc>", r.text))
                except Exception:
                    continue
    except Exception:
        pass
    return urls


async def _wayback(domain: str, limit: int = 1000) -> Set[str]:
    """URLs the Internet Archive has seen on this site (what waybackurls/gau do, without installing them)."""
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            r = await client.get("https://web.archive.org/cdx/search/cdx",
                                 params={"url": f"{domain}/*", "output": "txt", "fl": "original",
                                         "collapse": "urlkey", "limit": str(limit), "filter": "statuscode:200"})
            if r.status_code == 200:
                return {l.strip() for l in r.text.splitlines() if l.startswith("http")}
    except Exception:
        pass
    return set()


def _render_sync(url: str, timeout: int, via=None) -> dict:
    """Open the page in a real browser: the API calls it makes (XHR/fetch) and the links it renders."""
    from playwright.sync_api import sync_playwright
    apis, links, resps = {}, [], []
    apis_info = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, proxy=via)
        try:
            page = browser.new_page()
            page.on("request", lambda r: r.resource_type in ("xhr", "fetch")
                    and apis.setdefault(r.url.split("#")[0], r.method))
            page.on("response", lambda r: r.request.resource_type in ("xhr", "fetch") and resps.append(r))
            page.goto(url, wait_until="load", timeout=timeout * 1000)
            for _ in range(5):              # lazy/infinite-scroll pages fetch more on scroll
                page.mouse.wheel(0, 2500)
                page.wait_for_timeout(600)
            page.wait_for_timeout(1000)
            links = page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)")
            for r in resps[:40]:    # what each call returned: status, type and the JSON's field names
                info = {"status": r.status, "content_type": (r.headers.get("content-type") or "").split(";")[0]}
                try:
                    if "json" in info["content_type"]:
                        data = r.json()
                        item = data[0] if isinstance(data, list) and data else data
                        if isinstance(data, dict):     # unwrap {"quotes": [ {...} ]} style envelopes
                            lst = next((v for v in data.values() if isinstance(v, list) and v and isinstance(v[0], dict)), None)
                            item = lst[0] if lst else data
                        info["json_fields"] = list(item)[:25] if isinstance(item, dict) else type(item).__name__
                        info["sample"] = str(item)[:300]
                except Exception:
                    pass
                apis_info[r.url.split("#")[0]] = info
        finally:
            browser.close()
    return {"apis": apis, "links": links, "info": apis_info}


async def _rendered(url: str, timeout: int) -> dict:
    from acs.utils.limits import Busy, browser_slot
    try:
        async with browser_slot(wait=30):
            return await asyncio.wait_for(asyncio.to_thread(_render_sync, url, min(timeout, 45), await egress.for_browser()), min(timeout, 45) + 15)
    except (Busy, Exception) as e:
        return {"apis": {}, "links": [], "error": f"{type(e).__name__}: {str(e)[:150]}"}


def _site(netloc: str) -> str:
    """Strip www. for same-site comparison (example.com == www.example.com)."""
    h = netloc.lower()
    return h[4:] if h.startswith("www.") else h


def _old_copies(urls: set, live: set) -> set:
    """"/page.html" or "/page/index.html" that only the archive remembers, where the site now lists "/page"."""
    listed = {u.rstrip("/") for u in live}
    return {u for u in urls - live
            if (base := re.sub(r"(/index)?\.html?$", "", u)) != u and base in listed}


async def discover(req: CrawlRequest) -> Optional[CrawlResult]:
    """Discover all endpoints for a URL using multiple sources in parallel."""
    t0 = time.monotonic()
    parsed = urllib.parse.urlparse(req.url)
    domain = parsed.netloc or req.url

    # Run all discovery methods in parallel
    sitemap_task = asyncio.create_task(_sitemap_urls(req.url, timeout=15))
    katana_task = asyncio.create_task(_run_tool(
        [_KATANA, "-u", req.url, "-jc", "-silent", "-d", "3", "-c", "10",
         "-timeout", str(min(req.timeout, 60))],
        timeout=min(req.timeout + 10, 90),
    ))
    gau_task = asyncio.create_task(_run_tool(
        [_GAU, "--threads", "5", "--timeout", "15", domain],
        timeout=30,
    ))
    wayback_task = asyncio.create_task(_wayback(_site(domain)))
    render_task = asyncio.create_task(_rendered(req.url, req.timeout))

    sitemap_urls, katana_lines, gau_lines, wayback_urls, rendered = await asyncio.gather(
        sitemap_task, katana_task, gau_task, wayback_task, render_task
    )

    katana_urls = {l for l in katana_lines if l.startswith("http")}
    gau_urls = {l for l in gau_lines if l.startswith("http")}
    page_links = {l.split("#")[0] for l in rendered["links"] if l.startswith("http")}

    all_urls: Set[str] = set()
    all_urls.update(sitemap_urls)
    all_urls.update(katana_urls)
    all_urls.update(gau_urls)
    all_urls.update(wayback_urls)
    all_urls.update(page_links)

    # Filter to same site (www.example.com and example.com are the same site)
    base_site = _site(parsed.netloc)
    same_origin = {u for u in all_urls if _site(urllib.parse.urlparse(u).netloc) == base_site}

    # Fallback: if nothing else worked (browser busy, no sitemap), extract <a href> from a plain HTTP fetch
    crawl_link_count = 0
    if not same_origin:
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=True, proxy=await egress.proxy_url(),
                                         event_hooks={"request": [httpx_guard]}) as client:
                r = await client.get(req.url, headers={"User-Agent": "Mozilla/5.0"})
                if r.status_code == 200:
                    base = f"{parsed.scheme}://{parsed.netloc}"
                    for m in re.finditer(r'href=["\']([^"\']*)["\']', r.text, re.IGNORECASE):
                        href = html_unescape(m.group(1).strip())
                        if not href or href.startswith("#") or href.startswith("javascript:"):
                            continue
                        if href.startswith("//"):
                            href = parsed.scheme + ":" + href
                        elif href.startswith("/"):
                            href = base + href
                        elif not href.startswith("http"):
                            href = base + "/" + href.lstrip("./")
                        if _site(urllib.parse.urlparse(href).netloc) == base_site:
                            same_origin.add(href)
                    crawl_link_count = len(same_origin)
        except Exception:
            pass

    same_origin -= _old_copies(same_origin, sitemap_urls | page_links | katana_urls)

    source_counts = {
        "sitemap": len({u for u in sitemap_urls if _site(urllib.parse.urlparse(u).netloc) == base_site}),
        "katana": len({u for u in katana_urls if _site(urllib.parse.urlparse(u).netloc) == base_site}),
        "gau": len({u for u in gau_urls if _site(urllib.parse.urlparse(u).netloc) == base_site}),
        "wayback": len({u for u in wayback_urls if _site(urllib.parse.urlparse(u).netloc) == base_site}),
        "rendered_page": len({u for u in page_links if _site(urllib.parse.urlparse(u).netloc) == base_site}),
        "crawl_links": crawl_link_count,
    }
    info = rendered.get("info", {})
    apis = [{"url": u, "method": m, **info.get(u, {})} for u, m in rendered["apis"].items()]

    return CrawlResult(
        url=req.url, task="endpoints", success=True, layer="endpoint_discovery",
        links=sorted(same_origin), status_code=200,
        latency_ms=int((time.monotonic() - t0) * 1000),
        dom_metrics={"source_counts": source_counts, "api_endpoints": apis,
                     "render_error": rendered.get("error")},
    )
