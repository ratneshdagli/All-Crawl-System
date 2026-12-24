"""DNS-rebinding protection: a loopback-only forward proxy that resolves a host once, refuses it unless every address
is public, and connects to exactly the address it checked.

Checking a name and then letting the client resolve it again leaves a gap: a hostile DNS server can answer with a
public address the first time and 127.0.0.1 (or a router, or a cloud metadata service) the second. Every layer that
takes a proxy sends its traffic through here, so the check and the connection use the same answer. TLS stays end to
end (CONNECT tunnel), so browser fingerprints do not change. Off with ACS_PIN_DNS=0; off by itself when the machine
already uses an HTTP(S)_PROXY, or when a request has its own proxy (that proxy does the resolving)."""
import asyncio
import ipaddress
import os
import socket
from typing import Optional
from urllib.parse import urlsplit

_servers: dict = {}     # event loop -> (server, url)


async def public_addresses(host: str, port: int) -> list:
    """The addresses to connect to, or [] when the host does not resolve or any of them is not public."""
    from acs.utils.netguard import _unwrap
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return []
    out = []
    for info in infos:
        try:
            raw = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            return []
        ip = _unwrap(raw) if isinstance(raw, ipaddress.IPv6Address) else raw
        if not ip.is_global or ip.is_multicast:
            return []
        out.append(info[4][0])
    return out


async def _connect(addresses: list, port: int):
    for address in addresses:
        try:
            return await asyncio.wait_for(asyncio.open_connection(address, port), 15)
        except (OSError, asyncio.TimeoutError):
            continue
    return None


async def _pipe(reader, writer) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (OSError, asyncio.IncompleteReadError):
        pass
    finally:
        writer.close()


async def _handle(reader, writer) -> None:
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30)
        line, _, rest = head.partition(b"\r\n")
        method, target, version = line.decode("latin-1").split(" ", 2)
        tunnel = method.upper() == "CONNECT"
        url = urlsplit("//" + target if tunnel else target)
        host, port = url.hostname or "", url.port or (443 if tunnel else 80)
        addresses = await public_addresses(host, port)
        upstream = await _connect(addresses, port) if addresses else None
        if upstream is None:
            # 403 = refused on purpose, 502 = could not reach it; a dead host must not look like a bot wall
            status = "502 Bad Gateway" if addresses else "403 Forbidden"
            writer.write(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
            await writer.drain()
            writer.close()
            return
        up_reader, up_writer = upstream
        if tunnel:
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        else:
            # plain HTTP: one request per connection, so the next one is checked again
            path = (url.path or "/") + (f"?{url.query}" if url.query else "")
            headers = [h for h in rest.split(b"\r\n")
                       if h and not h.lower().startswith((b"connection:", b"proxy-connection:", b"proxy-authorization:"))]
            up_writer.write(f"{method} {path} {version}\r\n".encode("latin-1")
                            + b"\r\n".join(headers + [b"Connection: close"]) + b"\r\n\r\n")
        await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))
    except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        writer.close()


async def proxy_url() -> Optional[str]:
    """URL of this event loop's guarding proxy (started on first use), or None when it should not be used."""
    if os.environ.get("ACS_PIN_DNS") == "0" or any(os.environ.get(k) for k in
                                                   ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")):
        return None
    loop = asyncio.get_running_loop()
    if loop not in _servers:
        for old in [l for l in _servers if l.is_closed()]:
            del _servers[old]
        server = await asyncio.start_server(_handle, "127.0.0.1", 0)
        _servers[loop] = (server, f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}")
    return _servers[loop][1]


async def for_request(req) -> Optional[str]:
    """The proxy a layer should use: the request's own, else the guard (unless private addresses were asked for)."""
    own = getattr(req, "proxy", None)     # not every request type has one (the agent's has none)
    if own or getattr(req, "allow_private", False):
        return own
    return await proxy_url()


async def for_browser(req=None) -> Optional[dict]:
    """Playwright's `proxy=` for a launch: the request's own proxy, else the guard."""
    if getattr(req, "proxy", None):
        from acs.utils import proxy
        return proxy.to_playwright(req.proxy)
    if req is not None and getattr(req, "allow_private", False):
        return None
    url = await proxy_url()
    # without "<-loopback>" Chromium sends loopback addresses around the proxy
    return {"server": url, "bypass": "<-loopback>"} if url else None
