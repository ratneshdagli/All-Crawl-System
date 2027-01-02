"""Turn a fetched page into text in a separate process with a time limit.

A page is untrusted and some parsers (ours, markdownify, lxml) can be made to run for minutes. A thread cannot be
stopped and a stuck regex holds Python's lock, so the work runs in a helper process that is killed when it takes too
long. The helpers stay alive between pages: starting one costs about a second."""
import asyncio
import faulthandler
import os
import pickle
import struct
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

LIMIT = float(os.environ.get("ACS_PAGE_LIMIT_S", "20"))     # seconds of work on one page
_slots = threading.BoundedSemaphore(2)
_idle: list = []
# its own two threads: pages waiting for a helper must not fill the pool that DNS lookups and the rest use
_threads = ThreadPoolExecutor(2, thread_name_prefix="pageworker")


class TooSlow(Exception):
    """The page could not be read: too slow, or it took the helper down."""


def _send(pipe, obj) -> None:
    data = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
    pipe.write(struct.pack("<Q", len(data)) + data)
    pipe.flush()


def _receive(pipe):
    head = pipe.read(8)
    size = struct.unpack("<Q", head)[0] if len(head) == 8 else -1
    data = pipe.read(size) if size >= 0 else b""
    if len(data) != size:
        raise EOFError("the page helper stopped")
    return pickle.loads(data)


def _start() -> subprocess.Popen:
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    # -P: never import from the folder ACS happens to be started in (any project can be that folder)
    boot = "import sys; r = sys.argv[1]; r in sys.path or sys.path.insert(0, r); from acs.utils.pageworker import _serve; _serve()"
    p = subprocess.Popen([sys.executable, "-P", "-c", boot, root, str(LIMIT)], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    timer = threading.Timer(60, p.kill)         # importing must not count against the page
    timer.start()
    try:
        _receive(p.stdout)                      # "ready"
    except Exception:
        p.kill()
        raise
    finally:
        timer.cancel()
    return p


def run(func, *args):
    """func(*args) in a helper (func must be a module-level function). TooSlow when it passes the limit;
    an exception raised by func comes back as itself. Blocking: call it from a thread."""
    with _slots:
        p = _idle.pop() if _idle else None
        if p is None or p.poll() is not None:
            try:
                p = _start()
            except Exception as e:
                raise TooSlow("the page helper could not start") from e
        late = threading.Event()
        timer = threading.Timer(LIMIT, lambda: (late.set(), p.kill()))
        timer.start()
        try:
            _send(p.stdin, (func, args))
            ok, value = _receive(p.stdout)
        except (OSError, EOFError) as e:
            p.kill()
            if late.is_set():
                raise TooSlow(f"it took over {LIMIT:g} s to read") from None
            raise TooSlow("reading it crashed the page helper") from e
        finally:
            timer.cancel()
        if not late.is_set():
            _idle.append(p)
        if ok:
            return value
        raise value


async def arun(func, *args):
    """run() for async code."""
    return await asyncio.get_running_loop().run_in_executor(_threads, run, func, *args)


def _serve() -> None:
    limit = float(sys.argv[2])
    out = sys.stdout.buffer
    sys.stdout = sys.stderr                     # a library that prints must not break the answers
    import acs.router                           # noqa: F401  (loads .env and everything the work needs)
    _send(out, "ready")
    while True:
        try:
            func, args = _receive(sys.stdin.buffer)
        except EOFError:
            return                              # the server closed the pipe: it is gone
        # the parent kills a slow helper; if the parent is gone, this does (it works while a regex holds the lock)
        faulthandler.dump_traceback_later(limit + 5, exit=True, file=sys.__stderr__)
        try:
            answer = (True, func(*args))
        except Exception as e:
            answer = (False, RuntimeError(f"{type(e).__name__}: {e}"))
        finally:
            faulthandler.cancel_dump_traceback_later()
        _send(out, answer)

