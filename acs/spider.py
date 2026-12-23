"""Recursive depth-limited site spider with pagination detection. Streams SSE-ready dicts."""
import asyncio
import re
import time
import urllib.parse
from typing import AsyncIterator, List, Optional

from acs.models import CrawlRequest

# Pagination link detection patterns
_PAGINATION_RELS = re.compile(r'rel=["\']next["\']', re.IGNORECASE)
_PAGINATION_TEXT = re.compile(r'>\s*(next|next\s*page|›|»|→|&rsaquo;|&raquo;|&#8250;|&#187;)\s*<', re.IGNORECASE)
_PAGINATION_URL = re.compile(r'[?&](page|p|pg|paged|offset|start|from)=(\d+)', re.IGNORECASE)
_PAGINATION_PATH = re.compile(r'/(page|p)/(\d+)/?$', re.IGNORECASE)


async def run_spider(
    url: str,
    depth: int = 2,
    max_pages: int = 50,
    stealth: str = "auto",
    include: Optional[List[str]] = None,
    exclude: Optional[List[str]] = None,
    follow_pagination: bool = True,
) -> AsyncIterator[dict]:
    from acs import router

    seed = url                # keep a trailing slash: relative links are resolved against it
    domain = urllib.parse.urlparse(seed).netloc
    seen: set = set()
    # Queue entries: (url, depth_level, is_pagination)
    queue: List[tuple] = [(seed, 0, False)]
    crawled = 0
    t0 = time.monotonic()

    yield {"type": "start", "url": seed, "depth": depth, "max_pages": max_pages}

    while queue and crawled < max_pages:
        current_url, current_depth, is_pagination = queue.pop(0)
        norm = current_url.rstrip("/")
        if norm in seen:
            continue
        seen.add(norm)

        req = CrawlRequest(url=current_url, task="html", stealth=stealth)
        try:
            result = await router.run(req)
        except Exception as e:
            crawled += 1
            yield {"type": "crawled", "url": current_url, "success": False,
                   "error": str(e)[:120], "depth": current_depth, "page": crawled,
                   "total_queued": len(queue), "pagination": is_pagination}
            continue

        crawled += 1
        yield {
            "type": "crawled", "url": current_url,
            "success": result.success, "layer": result.layer,
            "depth": current_depth, "page": crawled,
            "total_queued": len(queue),
            "latency_ms": result.latency_ms,
            "error": result.error,
            "pagination": is_pagination,
        }

        if result.success and result.html:
            # Pagination links: always follow at same depth (don't consume depth budget)
            if follow_pagination:
                pag_links = _extract_pagination_links(result.html, current_url, domain)
                for link in _scoped(pag_links, include, exclude):      # "Next" must not leave the scope either
                    if link.rstrip("/") not in seen:
                        queue.insert(0, (link, current_depth, True))  # priority

            # Regular child links: only if not at max depth
            if current_depth < depth:
                new_links = _extract_links(result.html, current_url, domain)
                for link in _scoped(new_links, include, exclude):
                    if link.rstrip("/") not in seen:
                        queue.append((link, current_depth + 1, False))

    yield {
        "type": "done", "pages_crawled": crawled,
        "elapsed": round(time.monotonic() - t0, 1),
    }


_ASSET = re.compile(r"\.(css|js|png|jpe?g|gif|svg|ico|webp|woff2?|ttf|zip|gz|mp4|mp3|xml|json)$", re.I)


# minified docs sites drop the quotes: href=../page/
_A_HREF = re.compile(r"""<a\b[^>]*?\shref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>"']+))""", re.I)


def _scoped(links: list, include, exclude) -> list:
    return [l for l in links if (not include or any(re.search(p, l) for p in include))
            and not (exclude and any(re.search(p, l) for p in exclude))]


def _extract_links(html: str, base_url: str, domain: str) -> List[str]:
    seen: set = set()
    links: List[str] = []
    for m in _A_HREF.finditer(html):   # <a> only: no CSS or icons
        href = (m.group(1) or m.group(2) or m.group(3) or "").split("#")[0].split("?")[0]
        if not href or href.startswith(("javascript:", "mailto:", "tel:", "data:")) or _ASSET.search(href):
            continue
        full = urllib.parse.urljoin(base_url, href)
        key = full.rstrip("/")
        if not full.startswith("http") or urllib.parse.urlparse(full).netloc != domain or key in seen:
            continue
        seen.add(key)
        links.append(full)
        if len(links) >= 2000:  # ponytail: memory guard only; max_pages limits the crawl, and scope filters run after this
            break
    return links


def _extract_pagination_links(html: str, base_url: str, domain: str) -> List[str]:
    """Extract 'next page' links via rel=next, pagination URL patterns, or Next button text."""
    seen: set = set()
    links: List[str] = []

    # Strategy 1: rel="next" is the most reliable
    for m in re.finditer(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*rel=["\'][^"\']*next[^"\']*["\']|<a[^>]+rel=["\'][^"\']*next[^"\']*["\'][^>]+href=["\']([^"\']+)["\']',
                          html, re.IGNORECASE):
        href = m.group(1) or m.group(2) or ""
        _add_link(href, base_url, domain, seen, links)

    # Strategy 2: Link text contains "Next" / ">" etc.
    for m in re.finditer(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>([^<]{0,40})<', html, re.IGNORECASE):
        href, text = m.group(1), m.group(2).strip()
        if re.search(r'^(next|next\s*page|›|»|→|\>|\>\>|next\s*›)$', text, re.IGNORECASE):
            _add_link(href, base_url, domain, seen, links)

    # Strategy 3: URL has page=N — find page=N+1 if already on page=N
    pag_m = _PAGINATION_URL.search(base_url)
    if pag_m:
        param_name = pag_m.group(1)
        current_page = int(pag_m.group(2))
        next_url = _PAGINATION_URL.sub(
            lambda x: f"{x.group(0).split('=')[0]}={current_page + 1}" if x.group(1) == param_name else x.group(0),
            base_url
        )
        if next_url != base_url:
            _add_link(next_url, base_url, domain, seen, links)

    return links[:3]  # At most 3 pagination links per page


def _add_link(href: str, base_url: str, domain: str, seen: set, links: list) -> None:
    if not href or href.startswith(("javascript:", "mailto:", "#")):
        return
    full = urllib.parse.urljoin(base_url, href).split("#")[0]
    if not full.startswith("http"):
        return
    if urllib.parse.urlparse(full).netloc != domain:
        return
    if full not in seen:
        seen.add(full)
        links.append(full)
