"""The ACS tools that no public benchmark covers: download, screenshot, page_metrics, discover_endpoints, social.
Each case calls the real MCP tool and checks the answer against a source that is not ACS: PyPI's published checksums,
the GitHub API, YouTube's oEmbed, or a second parse of the raw HTML. Refusals (private addresses, missing files) are
cases too. We wrote it, so read the cases before trusting the score.

    python benchmarks/services.py [out.json]        # needs the internet; no API keys
"""
import asyncio
import base64
import hashlib
import io
import json
import os
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ.update(ACS_OFFLOAD="off", ACS_DB=str(Path(_tmp) / "bench.db"), ACS_LOG_DIR=str(Path(_tmp) / "logs"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import acs  # noqa: E402,F401
from acs.mcp_server import mcp  # noqa: E402


def _get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "acs-benchmark"}), timeout=60) as r:
        return r.read()


def _soup(url: str):
    from bs4 import BeautifulSoup
    return BeautifulSoup(_get(url), "lxml")


async def _tool(name: str, **args):
    return await mcp._tool_manager.get_tool(name).fn(**args)


# ---------------------------------------------------------------- download
async def _fetched_file(url: str, test) -> bool:
    r = await _tool("download", url=url, kind="file")
    if not r.get("success"):
        return False
    path = Path(r["path"])
    try:
        return test(path.read_bytes())
    finally:
        path.unlink(missing_ok=True)       # leave nothing behind


async def wheel(package: str, version: str) -> bool:
    meta = json.loads(_get(f"https://pypi.org/pypi/{package}/{version}/json"))
    f = next(x for x in meta["urls"] if x["filename"].endswith(".whl"))
    return await _fetched_file(f["url"], lambda b: hashlib.sha256(b).hexdigest() == f["digests"]["sha256"])


async def refused(name: str, **args) -> bool:
    """The tool must say no, with a reason, and not crash."""
    r = await _tool(name, **args)
    return isinstance(r, dict) and not r.get("success") and bool(r.get("error"))


async def transcript(url: str, word: str) -> bool:
    r = await _tool("download", url=url, kind="transcript")
    return bool(r.get("success")) and word in r.get("transcript", "").lower()


# ---------------------------------------------------------------- screenshot
async def _shot(url: str, **args):
    from PIL import Image
    r = await _tool("screenshot", url=url, **args)
    return Image.open(io.BytesIO(r[1].data)).convert("RGB") if isinstance(r, list) else None


async def shot_long_page() -> bool:
    img = await _shot("https://en.wikipedia.org/wiki/Web_scraping")
    return bool(img) and img.height > 2000 and len(img.getcolors(1 << 24)) > 100      # full page, not blank


async def shot_red_image() -> bool:
    img = await _shot("https://dummyimage.com/600x400/ff0000/ff0000.png")
    if not img:
        return False
    r, g, b = img.getpixel((img.width // 2, img.height // 2))
    return r > 200 and g < 60 and b < 60


async def shot_mobile() -> bool:
    """A phone render (3x pixels, scaled down) cannot be told by width, so: the layout must differ from desktop's."""
    from PIL import ImageChops, ImageStat
    url = "https://en.wikipedia.org/wiki/Web_scraping"
    phone, desk = await _shot(url, mobile=True), await _shot(url)
    if not (phone and desk):
        return False
    diff = ImageChops.difference(phone.resize((256, 256)), desk.resize((256, 256)))
    return sum(ImageStat.Stat(diff).mean) / 3 > 10


# ---------------------------------------------------------------- page_metrics
async def metrics(url: str) -> bool:
    truth = _soup(url)
    r = await _tool("page_metrics", url=url)
    m = r.get("metrics") or {}
    h1 = [" ".join(h.get_text().split()) for h in truth.find_all("h1")]
    return (m.get("title") == " ".join(truth.title.get_text().split())
            and [" ".join(x.split()) for x in m.get("h1_texts") or []] == h1 and (m.get("request_count") or 0) >= 1)


# ---------------------------------------------------------------- discover_endpoints
async def endpoint_found(url: str, part: str) -> bool:
    r = await _tool("discover_endpoints", url=url, timeout=90)
    return any(part in e.get("url", "") for e in r.get("api_endpoints", []))


async def link_found(url: str, part: str) -> bool:
    r = await _tool("discover_endpoints", url=url, timeout=90, max_links=0)
    return any(part in x for x in r.get("links", []))


# ---------------------------------------------------------------- social
async def github_repo(repo: str) -> bool:
    truth = json.loads(_get(f"https://api.github.com/repos/{repo}"))["description"]
    r = await _tool("social", url=f"https://github.com/{repo}")
    return bool(r.get("success")) and truth.split(".")[0].lower() in (r.get("content") or "").lower()


async def youtube_title(video: str) -> bool:
    url = f"https://www.youtube.com/watch?v={video}"
    truth = json.loads(_get(f"https://www.youtube.com/oembed?url={url}&format=json"))["title"]
    r = await _tool("social", url=url)
    return bool(r.get("success")) and truth.lower() in (r.get("content") or "").lower()


async def social_search(channel: str, query: str, part: str) -> bool:
    r = await _tool("social", action="search", channel=channel, query=query)
    return bool(r.get("success")) and part in json.dumps(r).lower()


CASES = [
    ("download", "PyPI wheel matches its published sha256 (six)", lambda: wheel("six", "1.17.0")),
    ("download", "PyPI wheel matches its published sha256 (idna)", lambda: wheel("idna", "3.10")),
    ("download", "PyPI wheel matches its published sha256 (certifi)", lambda: wheel("certifi", "2024.8.30")),
    ("download", "PDF keeps its bytes", lambda: _fetched_file(
        "https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf", lambda b: b.startswith(b"%PDF"))),
    ("download", "large text file is complete", lambda: _fetched_file(
        "https://www.rfc-editor.org/rfc/rfc2616.txt", lambda b: len(b) > 400_000 and b"Hypertext Transfer" in b)),
    ("download", "missing file is an error, not a saved page", lambda: refused(
        "download", url="https://www.rfc-editor.org/rfc/rfc999999.txt", kind="file")),
    ("download", "private address refused", lambda: refused("download", url="http://127.0.0.1:8900/health")),
    ("download", "YouTube transcript", lambda: transcript("https://www.youtube.com/watch?v=jNQXAC9IVRw", "elephants")),
    ("screenshot", "full page of a long article", shot_long_page),
    ("screenshot", "colours are right", shot_red_image),
    ("screenshot", "mobile width", shot_mobile),
    ("screenshot", "private address refused", lambda: refused("screenshot", url="http://192.168.1.1/")),
    ("page_metrics", "example.com title and h1", lambda: metrics("https://example.com/")),
    ("page_metrics", "books.toscrape.com title and h1", lambda: metrics("https://books.toscrape.com/")),
    ("page_metrics", "python.org about", lambda: metrics("https://www.python.org/about/")),
    ("page_metrics", "Wikipedia article", lambda: metrics("https://en.wikipedia.org/wiki/Web_scraping")),
    ("discover_endpoints", "finds the JSON call behind infinite scroll",
     lambda: endpoint_found("https://quotes.toscrape.com/scroll", "/api/quotes")),
    ("discover_endpoints", "finds pagination links", lambda: link_found("https://books.toscrape.com/", "page-2.html")),
    ("social", "GitHub repository description", lambda: github_repo("psf/requests")),
    ("social", "YouTube video title", lambda: youtube_title("jNQXAC9IVRw")),
    ("social", "GitHub search", lambda: social_search("github", "trafilatura", "adbar/trafilatura")),
    ("social", "YouTube search", lambda: social_search("youtube", "Me at the zoo jawed", "jnqxac9ivrw")),
    ("social", "private address refused", lambda: refused("social", url="http://10.0.0.1/", action="read")),
]


async def main(out: str | None) -> None:
    rows = []
    for service, name, case in CASES:
        t0, note = time.monotonic(), ""
        try:
            ok = bool(await asyncio.wait_for(case(), 240))
        except Exception as e:
            ok, note = False, f"{type(e).__name__}: {e}"[:200]
        rows.append({"service": service, "case": name, "passed": ok, "s": round(time.monotonic() - t0, 1), "note": note})
        print("pass" if ok else "FAIL", f"{rows[-1]['s']:6.1f}s", service, "|", name, note, flush=True)
    for service in dict.fromkeys(r["service"] for r in rows):
        mine = [r for r in rows if r["service"] == service]
        print(f"{service}: {sum(r['passed'] for r in mine)}/{len(mine)}")
    print(f"total: {sum(r['passed'] for r in rows)}/{len(rows)}")
    if out:
        Path(out).write_text(json.dumps(rows, indent=1), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else None))
