"""ACS package setup that must run before any acs module imports anything."""
import html as _html
import os as _os
import sys as _sys
from pathlib import Path as _Path

# Where settings, the database, logs and downloads live: the checkout when run from one, else ~/.acs (pip install,
# where the folder next to the package is site-packages). ACS_HOME overrides both.
_CHECKOUT = _Path(__file__).resolve().parent.parent
HOME = _Path(_os.environ.get("ACS_HOME") or (_CHECKOUT if (_CHECKOUT / "requirements.txt").exists()
                                             or (_CHECKOUT / "pyproject.toml").exists() else _Path.home() / ".acs"))
HOME.mkdir(parents=True, exist_ok=True)

# A page with "&#" and 5,000 digits makes html.unescape raise (Python's limit on integer digits), in our code and in
# the parsers we use. unescape looks this helper up on every call, so one guard here covers all of them.
_charref = _html._replace_charref


def _safe_charref(match):
    try:
        return _charref(match)
    except ValueError:
        return "\ufffd"


_html._replace_charref = _safe_charref

# Keys and settings live in HOME/.env (never committed). Real environment variables win.
_ENV = HOME / ".env"
if _ENV.exists():
    for _line in _ENV.read_text(encoding="utf-8-sig").splitlines():
        _k, _eq, _v = _line.strip().partition("=")
        if _eq and _k and not _k.startswith("#"):
            _os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

# Optional second site-packages (older installs kept the browser layers in a separate venv).
# A fresh install puts everything in one environment and needs none of this.
# Inserted once, first, so a package and its dependencies always come from the same place. The default location is only
# used from a checkout, and only if that venv was made by this Python version: its compiled packages break any other.
def _default_extra_site() -> str:
    venv = _Path.home() / ".tools" / "crawl4ai"
    try:
        cfg = (venv / "pyvenv.cfg").read_text(encoding="utf-8")
    except OSError:
        return ""
    same = f"version = {_sys.version_info[0]}.{_sys.version_info[1]}." in cfg
    return str(venv / "Lib" / "site-packages") if same and (_CHECKOUT / "pyproject.toml").exists() else ""


_EXTRA = _os.environ.get("ACS_EXTRA_SITE") or _default_extra_site()
if _EXTRA and _os.path.isdir(_EXTRA) and _EXTRA not in _sys.path:
    _sys.path.insert(0, _EXTRA)

# Loading the certificate store takes 1-2 s on Windows, and httpx does it for every new client, on the event loop:
# each search and fetch paid it, and every other request waited. Load it once per setting.
try:
    import functools as _functools
    from httpx._transports import default as _transport
    _transport.create_ssl_context = _functools.lru_cache(maxsize=8)(_transport.create_ssl_context)
except (ImportError, AttributeError):    # httpx moved it: clients are slow again, nothing breaks
    pass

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
