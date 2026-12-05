"""ACS package setup that must run before any acs module imports anything."""
import os as _os
import sys as _sys
from pathlib import Path as _Path

# Keys and settings live in <project>/.env (never committed). Real environment variables win.
_ENV = _Path(__file__).resolve().parent.parent / ".env"
if _ENV.exists():
    for _line in _ENV.read_text(encoding="utf-8-sig").splitlines():
        _k, _eq, _v = _line.strip().partition("=")
        if _eq and _k and not _k.startswith("#"):
            _os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

# Optional second site-packages (older installs kept the browser layers in a separate venv).
# A fresh install puts everything in one environment and needs none of this.
# Inserted once, first, so a package and its dependencies always come from the same place.
_EXTRA = _os.environ.get("ACS_EXTRA_SITE") or str(_Path.home() / ".tools" / "crawl4ai" / "Lib" / "site-packages")
if _os.path.isdir(_EXTRA) and _EXTRA not in _sys.path:
    _sys.path.insert(0, _EXTRA)

# Windows: when a client hangs up before its connection is accepted (WinError 64 and friends), Python's
# proactor loop closes the LISTENING socket, so the server process lives on but takes no more connections
# (ACS 8900 went dark this way on 2026-12-04 23:06 and 2026-12-05 00:20). Drop that one connection, keep listening.
if _sys.platform == "win32":
    from asyncio import windows_events as _we

    _accept = _we.IocpProactor.accept
    _DROPPED = {64, 121, 1236, 10053, 10054}   # network name gone, timeout, aborted, reset

    def _accept_keep_listening(self, listener):
        out = self._loop.create_future()

        def done(f):
            if out.done():
                return
            if f.cancelled():
                out.cancel()
                return
            exc = f.exception()
            if isinstance(exc, OSError) and getattr(exc, "winerror", None) in _DROPPED and listener.fileno() != -1:
                _accept(self, listener).add_done_callback(done)        # wait for the next client instead
            elif exc is not None:
                out.set_exception(exc)
            else:
                out.set_result(f.result())

        _accept(self, listener).add_done_callback(done)
        return out

    _we.IocpProactor.accept = _accept_keep_listening
