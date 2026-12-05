"""Launch ACS FastAPI server (and optionally the MCP server)."""
import asyncio
import os
import sys

# Windows: use ProactorEventLoop so Playwright subprocess pipes work
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

import uvicorn


def main():
    host = os.environ.get("ACS_HOST", "127.0.0.1")
    port = int(os.environ.get("ACS_PORT", "8900"))

    if "--mcp" in sys.argv:
        # Also start MCP server on a separate thread
        import threading
        from acs.mcp_server import run as mcp_run
        t = threading.Thread(target=mcp_run, daemon=True)
        t.start()

    uvicorn.run("acs.server:app", host=host, port=port, reload=False, log_level="info")


if __name__ == "__main__":
    main()
