"""
Standalone MCP HTTP server on port 8901 (streamable HTTP transport).
Wraps MCP app with a GET / health endpoint so Claude Desktop App status check passes.
Start: python -m acs.mcp_http
claude.ai connector URL: https://<tunnel>/  (tunnel -> localhost:8901)
"""
import os
import secrets
import sys
from pathlib import Path

# This process is reachable from the internet (Tailscale Funnel): restrict risky features.
os.environ["ACS_PUBLIC"] = "1"

from acs.mcp_server import mcp

if mcp is None:
    print("ERROR: mcp package not available", flush=True)
    sys.exit(1)

if __name__ == "__main__":
    import uvicorn

    _HEALTH = b'{"ok":true,"server":"ACS All-Crawl-System"}'
    _CORS = [
        (b"access-control-allow-origin", b"*"),
        (b"access-control-allow-methods", b"GET, POST, OPTIONS"),
        (b"access-control-allow-headers", b"content-type, accept, mcp-session-id"),
        (b"access-control-max-age", b"86400"),
    ]
    # Quick tunnels don't support SSE: answer with plain JSON, no sessions.
    mcp.settings.json_response = True
    mcp.settings.stateless_http = True
    # Unguessable endpoint path: the tunnel is public and has no other auth.
    secret_file = Path(__file__).resolve().parent.parent / ".mcp_secret"
    if not secret_file.exists():
        secret_file.write_text(secrets.token_urlsafe(24))
    _PATH = "/mcp-" + secret_file.read_text().strip()
    mcp.settings.streamable_http_path = _PATH
    _mcp_asgi = mcp.streamable_http_app()

    async def app(scope, receive, send):
        if scope["type"] != "http":
            await _mcp_asgi(scope, receive, send)
            return

        method = scope["method"]

        # CORS preflight — browser does this before every cross-origin POST
        if method == "OPTIONS":
            await send({"type": "http.response.start", "status": 200, "headers": _CORS})
            await send({"type": "http.response.body", "body": b""})
            return

        # Health check: GET on the endpoint → 200
        if method == "GET" and scope["path"] == _PATH:
            await send({"type": "http.response.start", "status": 200,
                        "headers": [(b"content-type", b"application/json")] + _CORS})
            await send({"type": "http.response.body", "body": _HEALTH})
            return

        # Inject CORS into every MCP response so browser can read it
        async def cors_send(event):
            if event["type"] == "http.response.start":
                event = {**event, "headers": list(event.get("headers", [])) + _CORS}
            await send(event)

        await _mcp_asgi(scope, receive, cors_send)

    # Funnel connects from this machine; access logs would record the secret path.
    uvicorn.run(app, host="127.0.0.1", port=8901, access_log=False)
