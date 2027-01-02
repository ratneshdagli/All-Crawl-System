"""Facts read from their official source, beside web search: a search engine's copy of a version number is often
months old. Fires only on an explicit signal in the query (a URL, a registry's name, "github" + "release",
founding year) and only adds hits: nothing the engines found is dropped, and any failure here is silent.
"""
import asyncio
import re
from urllib.parse import quote

import httpx

from acs.utils import pageworker
from acs.utils.netguard import httpx_guard

_UA = {"User-Agent": "all-crawl-system lookup (https://github.com/ratneshdagli/All-Crawl-System)"}
_URL = re.compile(r"https?://[^\s\"'<>]+")
_ASKS = re.compile(r"\b(version|releases?|latest|newest|current|install)\b", re.I)
# words of the question itself: what is left over is the package name, and there must be exactly one
_NOISE = set("latest stable version release releases newest current install command the of in for on a an is what "
             "package packages gem crate module formula library number find give me how to and its from".split())


def _first_date(data: dict) -> str:
    files = data.get("releases", {}).get(data["info"]["version"]) or [{}]
    return files[0].get("upload_time", "")[:10]


def _go_path(name: str) -> str:
    return re.sub(r"[A-Z]", lambda m: "!" + m.group().lower(), name)


# registry word -> (API url, page url, version of the JSON, release date of the JSON, install command)
_REG = {
    "pypi": ("https://pypi.org/pypi/{n}/json", "https://pypi.org/project/{n}/",
             lambda d: d["info"]["version"], _first_date, "pip install {n}"),
    "npm": ("https://registry.npmjs.org/{n}/latest", "https://www.npmjs.com/package/{n}",
            lambda d: d["version"], None, "npm install {n}"),
    "crates": ("https://crates.io/api/v1/crates/{n}", "https://crates.io/crates/{n}",
               lambda d: d["crate"]["max_stable_version"], None, "cargo add {n}"),
    "rubygems": ("https://rubygems.org/api/v1/gems/{n}.json", "https://rubygems.org/gems/{n}",
                 lambda d: d["version"], lambda d: d.get("version_created_at", "")[:10], "gem install {n}"),
    "hex": ("https://hex.pm/api/packages/{n}", "https://hex.pm/packages/{n}",
            lambda d: d["latest_stable_version"], None, "mix hex.info {n}"),
    "pub": ("https://pub.dev/api/packages/{n}", "https://pub.dev/packages/{n}",
            lambda d: d["latest"]["version"], lambda d: d["latest"].get("published", "")[:10], "dart pub add {n}"),
    "homebrew": ("https://formulae.brew.sh/api/formula/{n}.json", "https://formulae.brew.sh/formula/{n}",
                 lambda d: d["versions"]["stable"], None, "brew install {n}"),
    "go": ("https://proxy.golang.org/{n}/@latest", "https://pkg.go.dev/{n}",
           lambda d: d["Version"].lstrip("v"), lambda d: d.get("Time", "")[:10], "go get {n}@latest"),
    "metacpan": ("https://fastapi.metacpan.org/v1/release/{n}", "https://metacpan.org/dist/{n}",
                 lambda d: str(d["version"]), lambda d: d.get("date", "")[:10], "cpanm {n}"),
    "packagist": ("https://repo.packagist.org/p2/{n}.json", "https://packagist.org/packages/{n}",
                  lambda d: next(v["version"] for v in next(iter(d["packages"].values()))
                                 if "-" not in v["version"]).lstrip("v"), None, "composer require {n}"),
    "nuget": ("https://api.nuget.org/v3-flatcontainer/{n}/index.json", "https://www.nuget.org/packages/{n}",
              lambda d: [v for v in d["versions"] if "-" not in v][-1], None, "dotnet add package {n}"),
}
_ALIAS = {"crate": "crates", "gem": "rubygems", "brew": "homebrew", "golang": "go", "cpan": "metacpan",
          "composer": "packagist", "dart": "pub"}
_AMBIGUOUS = {"go", "pub", "hex", "gem", "crate", "dart", "brew", "composer"}   # ordinary words too


def package_query(query: str):
    """(registry, package) for "typer pypi latest stable version", else None."""
    if not _ASKS.search(query):
        return None
    words = [w.strip(".,?!:;\"'()") for w in query.split()]
    lower = [w.lower() for w in words]
    named = [w for w in lower if _ALIAS.get(w, w) in _REG]
    sure = [w for w in named if w not in _AMBIGUOUS] or named
    if not sure:
        return None
    registry = _ALIAS.get(sure[-1], sure[-1])
    left = [w for w, low in zip(words, lower) if w and low not in _NOISE and low != sure[-1]]
    if len(left) != 1 or not re.fullmatch(r"@?[\w.-]+(/[\w.-]+){0,3}", left[0]):
        return None
    return registry, left[0]


async def _json(client, url: str):
    r = await client.get(url)
    r.raise_for_status()
    return r.json()


def _hit(url: str, title: str, content: str, source: str) -> dict:
    return {"url": url, "title": title, "content": content, "source": "lookup:" + source}


async def _package(client, registry: str, name: str) -> list[dict]:
    api, page, version, date, install = _REG[registry]
    key = _go_path(name) if registry == "go" else name.lower() if registry in ("nuget", "packagist") else name
    data = await _json(client, api.format(n=quote(key, safe="/@!")))
    v, when = version(data), date(data) if date else ""
    text = (f"{name} latest stable version on {registry}: {v}" + (f" (released {when})" if when else "")
            + f". Install: {install.format(n=name)}")
    return [_hit(page.format(n=name), f"{name} {v} ({registry})", text, registry)]


async def _github(client, repo: str) -> list[dict]:
    r = await client.get(f"https://api.github.com/repos/{repo}/releases/latest")
    if r.status_code == 200:
        d = r.json()
        tag, when = d["tag_name"], d["published_at"][:10]
    else:   # the unauthenticated API allows 60 calls an hour; the releases feed has no such limit
        feed = await client.get(f"https://github.com/{repo}/releases.atom")
        feed.raise_for_status()
        entry = re.search(r"<entry>.*?<updated>([\d-]{10}).*?/releases/tag/([^\"]+)\"", feed.text, re.S)
        when, tag = entry.group(1), entry.group(2)
    return [_hit(f"https://github.com/{repo}/releases/tag/{tag}", f"{repo} latest release {tag}",
                 f"Latest release of {repo} on GitHub: tag {tag}, published {when}.", "github")]


async def _founded(client, query: str) -> list[dict]:
    qid = re.search(r"\bQ\d+\b", query)
    wd = "https://www.wikidata.org/w/api.php?format=json&"
    if qid:
        qid = qid.group()
    else:
        name = " ".join(w for w in re.findall(r"[\w.&'-]+", query) if w.lower() not in
                        {"founded", "founding", "inception", "year", "when", "was", "is", "did", "the", "date",
                         "of", "company", "what", "in"})
        found = (await _json(client, wd + "action=wbsearchentities&language=en&search=" + quote(name)))["search"]
        if not found:
            return []
        qid = found[0]["id"]
    entity = (await _json(client, wd + f"action=wbgetentities&props=claims|labels&languages=en&ids={qid}"))
    entity = entity["entities"][qid]
    years = sorted({c["mainsnak"]["datavalue"]["value"]["time"][1:5] for c in entity["claims"].get("P571", [])
                    if c["rank"] != "deprecated" and "datavalue" in c["mainsnak"]})
    if not years:
        return []
    label = entity.get("labels", {}).get("en", {}).get("value", qid)
    return [_hit(f"https://www.wikidata.org/wiki/{qid}", f"{label} - founded {years[0]}",
                 f"{label} ({qid}) founded (Wikidata inception): {', '.join(years)}.", "wikidata")]


async def _page(url: str) -> list[dict]:
    from acs import router
    from acs.models import CrawlRequest
    res = await router.run(CrawlRequest(url=url, task="html", timeout=20))
    if not (res.success and res.html):
        return []
    try:
        return await pageworker.arun(_page_hit, res.html, url)
    except pageworker.TooSlow:
        return []


def _page_hit(html: str, url: str) -> list[dict]:
    """The heading, title and start of a page. Runs in the page helper."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    h1 = soup.find("h1")
    heading = h1.get_text(" ", strip=True).rstrip(" ¶#") if h1 else ""
    title = soup.title.get_text(strip=True) if soup.title else url
    start = " ".join((soup.find("main") or soup.body or soup).get_text(" ", strip=True).split())[:600]
    return [_hit(url, title, (f"First level-one heading: {heading}. " if heading else "") + start, "page")]


def plan(query: str):
    """What the query asks for by name: a coroutine function and its argument, or None for plain web search."""
    url = _URL.search(query)
    if url:
        return "page", url.group().rstrip(".,)")
    pkg = package_query(query)
    if pkg:
        return "package", pkg
    low = query.lower()
    repo = re.search(r"(?<![\w./-])([A-Za-z0-9][\w-]*/[\w.-]+)", query)
    if repo and "release" in low and "github" in low:
        return "github", repo.group(1).rstrip(".")
    if re.search(r"\b(founded|founding|inception)\b", low) and ("year" in low or low.startswith("when")):
        return "founded", query
    return None


async def lookup(query: str, timeout: float = 6) -> list[dict]:
    wanted = plan(query)
    if not wanted:
        return []
    kind, arg = wanted
    try:
        if kind == "page":
            return await asyncio.wait_for(_page(arg), 25)
        async with httpx.AsyncClient(timeout=timeout, headers=_UA, follow_redirects=True,
                                     event_hooks={"request": [httpx_guard]}) as client:
            job = (_package(client, *arg) if kind == "package"
                   else _github(client, arg) if kind == "github" else _founded(client, arg))
            return await asyncio.wait_for(job, timeout)
    except Exception:
        return []
