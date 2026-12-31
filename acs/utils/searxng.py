"""SearXNG meta-search client — queries the local instance at 127.0.0.1:8080."""
import os
import httpx
from typing import List, Optional

_BASE = os.environ.get("SEARXNG_URL", "http://127.0.0.1:8080").rstrip("/")


async def search(query: str, engines=None, language: str = "en",
                 max_results: int = 10, info: Optional[dict] = None) -> List[dict]:
    """Returns list of {title, url, content, engine, score} dicts.
    engines: comma-separated string or list of engine names.
    info, when given, is filled with "failed" (engines that did not answer, with why) and "infoboxes".
    Raises RuntimeError with a fix command when SearXNG is unreachable."""
    if not query or not query.strip():
        raise ValueError("query must not be empty")
    params = {"q": query, "format": "json", "language": language}
    if engines:
        params["engines"] = ",".join(engines) if isinstance(engines, list) else engines
    else:
        # The usual general engines plus ones SearXNG ships switched off that still answered when the usual ones were
        # blocked (2026-12-24). Set SEARXNG_EXTRA_ENGINES to change them, or to "" for your instance's defaults only.
        extra = os.environ.get("SEARXNG_EXTRA_ENGINES", "yandex,mwmbl")
        if extra:
            params.update(categories="general", engines=extra)
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(f"{_BASE}/search", params=params)
            r.raise_for_status()
            data = r.json()
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException):
        raise RuntimeError(
            f"SearXNG not reachable at {_BASE}. "
            "Start it with: docker run -p 8080:8080 searxng/searxng"
        ) from None
    except httpx.HTTPStatusError as e:
        raise RuntimeError(f"SearXNG returned HTTP {e.response.status_code}") from None
    except ValueError:
        raise RuntimeError("SearXNG returned non-JSON (enable the json format in settings.yml)") from None
    failed = [": ".join(str(x) for x in e[:2]) if isinstance(e, (list, tuple)) else str(e)
              for e in data.get("unresponsive_engines") or []]
    if info is not None:
        info.update(failed=failed, infoboxes=data.get("infoboxes") or [])
    results = data.get("results", [])[:max_results]
    # H9: raise when no results and engines were unresponsive — silent empty is misleading
    if not results:
        if failed:
            raise RuntimeError(
                f"SearXNG returned no results; unresponsive engines: {', '.join(failed)}. "
                "Check SearXNG engine config or try different engines."
            )
    return [
        {
            "title": r.get("title", ""),
            "url": r.get("url", ""),
            "content": r.get("content", ""),
            "engine": r.get("engine", ""),
            "score": float(r.get("score") or 0),
        }
        for r in results
    ]


async def is_available() -> bool:
    try:
        async with httpx.AsyncClient(timeout=3) as c:
            r = await c.get(f"{_BASE}/healthz")
            return r.status_code == 200
    except Exception:
        return False
