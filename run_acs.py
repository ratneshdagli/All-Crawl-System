"""ACS launcher — sets ProactorEventLoop BEFORE uvicorn creates the event loop."""
import sys
if sys.platform == "win32":
    import asyncio
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "acs.server:app",
        host="127.0.0.1",
        port=8900,
        loop="asyncio",
    )
