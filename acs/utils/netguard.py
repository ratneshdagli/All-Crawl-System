"""SSRF guard: refuse URLs whose host is not a public internet address."""
import asyncio
import ipaddress
import re
import socket
import urllib.parse
from typing import Optional

BLOCK_MSG = "Blocked private/local address"   # router.FATAL_PATTERNS matches this

# NAT64 well-known prefix: 64:ff9b::/96 embeds a public IPv4 — do NOT block these
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _unwrap(ip: ipaddress.IPv6Address):
    """Unwrap IPv4-mapped and NAT64-prefixed addresses to their IPv4 equivalent."""
    if ip.ipv4_mapped:
        return ip.ipv4_mapped
    if ip in _NAT64:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip


async def private_host_reason(url: str) -> Optional[str]:
    # ponytail: resolve-then-fetch has a DNS-rebinding gap; pin the resolved IP in each client if that matters.
    # Browsers read "\" as "/", Python does not: the two would disagree about the host.
    if "\\" in re.split(r"[?#]", url, maxsplit=1)[0]:      # after "?" or "#" it cannot change the host
        return f"{BLOCK_MSG}: backslash in URL"
    try:
        parsed = urllib.parse.urlparse(url)
        host = parsed.hostname
    except ValueError:
        return f"{BLOCK_MSG}: malformed URL"
    if parsed.scheme not in ("http", "https") or not host:
        return f"{BLOCK_MSG}: only http(s) URLs with a host are allowed"
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return None   # DNS failure: layers report it and the router treats it as fatal
    for info in infos:
        try:
            raw = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            continue
        ip = _unwrap(raw) if isinstance(raw, ipaddress.IPv6Address) else raw
        # is_global also rejects 100.64.0.0/10 (Tailscale peers), which is_private lets through
        if not ip.is_global or ip.is_multicast:
            return f"{BLOCK_MSG} {host} -> {ip} (set allow_private=true to override)"
    return None


async def redirect_reason(req, final_url: str) -> Optional[str]:
    """Re-check after redirects: a public URL may 30x to localhost."""
    if getattr(req, "allow_private", False) or not final_url or final_url == req.url:
        return None
    if final_url.startswith(("about:", "chrome-error:")):
        return None
    return await private_host_reason(final_url)


async def guard_page(page, req) -> None:
    """Abort browser requests (navigation and subresources) aimed at non-public hosts.

    Playwright does not re-route redirect hops, so callers also check page.url with redirect_reason.
    """
    if getattr(req, "allow_private", False):
        return
    seen: dict = {}

    async def _route(route):
        url = route.request.url
        if url.startswith(("http://", "https://")):
            key = url.split("?")[0].split("/")[2]
            if key not in seen:
                seen[key] = await private_host_reason(url)
            if seen[key]:
                await route.abort()
                return
        await route.continue_()

    await page.route("**/*", _route)


async def httpx_guard(request) -> None:
    """httpx request hook: runs for every redirect hop, before it is sent."""
    reason = await private_host_reason(str(request.url))
    if reason:
        raise ValueError(reason)
