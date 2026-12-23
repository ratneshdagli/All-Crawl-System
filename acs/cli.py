"""The `acs` command.

  acs serve      REST API, dashboard and MCP at http://127.0.0.1:8900  (one server for every client)
  acs mcp        MCP over stdio, for clients that start their own server
  acs install    download the browsers the optional layers use, create .env, check every layer
  acs health     which layers work on this machine, and how to fix the rest
"""
import asyncio
import json
import os
import sys


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "help"
    if cmd == "serve":
        import uvicorn
        if sys.platform == "win32":     # Playwright needs subprocess pipes
            asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
        uvicorn.run("acs.server:app", host=os.environ.get("ACS_HOST", "127.0.0.1"),
                    port=int(os.environ.get("ACS_PORT", "8900")), log_level="info")
    elif cmd == "mcp":
        from acs.mcp_server import run
        run()
    elif cmd == "install":
        from acs.install import main as install
        sys.argv = sys.argv[1:]
        install()
    elif cmd == "health":
        from acs import router
        print(json.dumps(asyncio.run(router.health_check()), indent=2, default=str))
    else:
        print(__doc__)
        sys.exit(0 if cmd in ("help", "-h", "--help") else 2)


if __name__ == "__main__":
    main()
