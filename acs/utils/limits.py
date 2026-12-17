"""Machine-wide safety limits, shared by EVERY ACS process (REST server, each Claude session's MCP copy,
the public connector): at most ACS_MAX_BROWSERS browsers at once, none started while RAM is low, and
child process trees killed on timeout/cancel so no orphaned Chromium is ever left behind.
"""
import asyncio
import contextvars
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

import psutil
from filelock import FileLock, Timeout

MAX_BROWSERS = max(1, int(os.environ.get("ACS_MAX_BROWSERS", "2")))
MAX_MEMORY_PCT = float(os.environ.get("ACS_MAX_MEMORY_PCT", "96"))  # no new browser once RAM use would pass this
SOFT_MEMORY_PCT = float(os.environ.get("ACS_SOFT_MEMORY_PCT", "88"))  # "peak": above this, new work should go to the other PC
MIN_COMMIT_MB = int(os.environ.get("ACS_MIN_COMMIT_MB", "2048"))   # RAM+pagefile headroom (the 28 Nov crash ran this out)
BROWSER_MB = int(os.environ.get("ACS_BROWSER_MB", "500"))         # headroom each running browser needs
LOW_MEM_WAIT_S = 60            # wait this long for memory to free up, then give up (callers aren't held for minutes)
_DIR = Path(os.environ.get("ACS_LOCK_DIR") or Path(__file__).resolve().parent.parent.parent / "data" / "locks")   # tests use a temp folder
_held: set = set()             # slots this process holds (Windows file locks are per handle)
_in_slot = contextvars.ContextVar("acs_in_slot", default=False)


class Busy(RuntimeError):
    """No browser slot (all in use, or not enough free memory) within the wait."""


def free_mb() -> tuple:
    """(available RAM MB, commit headroom MB). Commit = what Windows can still hand out (RAM + page file)."""
    ram = psutil.virtual_memory().available // 2**20
    if os.name == "nt":
        import ctypes

        class _M(ctypes.Structure):
            _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong)] + \
                       [(n, ctypes.c_ulonglong) for n in ("tp", "ap", "tpf", "apf", "tv", "av", "aev")]
        m = _M(len=ctypes.sizeof(_M))
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return ram, m.apf // 2**20
    return ram, ram + psutil.swap_memory().free // 2**20


def memory_pct(ram_free_mb: int, running: int = 0) -> float:
    """RAM use in %, counting BROWSER_MB for each browser already running (they are still growing)."""
    total = psutil.virtual_memory().total // 2**20
    return 100.0 * (total - ram_free_mb + running * BROWSER_MB) / total


def memory_ok() -> bool:
    """True when a new local browser would be allowed right now (RAM % and commit headroom)."""
    ram, commit = free_mb()
    return memory_pct(ram, 0) < MAX_MEMORY_PCT and commit >= MIN_COMMIT_MB


def light_check() -> None:
    """Gate for work done inside the user's already-running Chrome (no new process): only refuse when
    RAM use is at the hard limit. Says which threshold was hit."""
    ram, _ = free_mb()
    pct = memory_pct(ram, 0)
    if pct >= MAX_MEMORY_PCT:
        raise Busy(f"RAM {pct:.0f}% used, at the {MAX_MEMORY_PCT:.0f}% limit (ACS_MAX_MEMORY_PCT)")


def running_browsers() -> int:
    """Browsers running machine-wide right now (a look only: no slot is kept)."""
    n = 0
    for i in range(MAX_BROWSERS):
        if i in _held:
            n += 1
            continue
        lock = FileLock(_DIR / f"browser-{i}.lock")
        try:
            lock.acquire(timeout=0)
            lock.release()
        except Timeout:
            n += 1
    return n


def pressure() -> str | None:
    """Why this PC should not start another browser, or None while it has room. Looks further ahead than the hard
    limit that browser_slot enforces: it says "peak" early, so work can move to the other PC before anything fails."""
    _DIR.mkdir(parents=True, exist_ok=True)
    ram, commit = free_mb()
    running = running_browsers()
    pct = memory_pct(ram, running)
    if running >= MAX_BROWSERS:
        return f"all {MAX_BROWSERS} browser slots are in use"
    if pct >= SOFT_MEMORY_PCT:
        return f"RAM {pct:.0f}% used (peak mark {SOFT_MEMORY_PCT:.0f}%)"
    if commit < MIN_COMMIT_MB * 1.5:
        return f"only {commit} MB of memory headroom left"
    return None


def snapshot() -> dict:
    """What another ACS needs to decide whether to send work here."""
    why = pressure()
    ram, commit = free_mb()
    return {"ok": why is None, "reason": why, "running": running_browsers(), "max_browsers": MAX_BROWSERS,
            "ram_free_mb": ram, "commit_free_mb": commit, "ram_pct": round(memory_pct(ram, 0), 1),
            "cpu_pct": psutil.cpu_percent(interval=None)}


def _try_slot():
    """(slot, lock, browsers already running machine-wide). lock is None when every slot is taken."""
    running = 0
    for i in range(MAX_BROWSERS):
        if i in _held:
            running += 1
            continue
        lock = FileLock(_DIR / f"browser-{i}.lock")
        try:
            lock.acquire(timeout=0)
        except Timeout:
            running += 1
            continue
        return i, lock, running
    return None, None, running


@asynccontextmanager
async def browser_slot(wait: float = 60):
    """Hold one machine-wide browser slot. Nested use in the same task does not take a second one."""
    if _in_slot.get():
        yield
        return
    _DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    while True:
        slot, lock, running = _try_slot()
        ram, commit = free_mb()
        pct = memory_pct(ram, running)
        if lock and pct < MAX_MEMORY_PCT and commit >= MIN_COMMIT_MB:
            break
        if lock:
            lock.release()
        waited = time.monotonic() - t0
        if not lock and waited >= wait:
            raise Busy(f"all {MAX_BROWSERS} browser slots busy for {wait:.0f}s (ACS_MAX_BROWSERS)")
        if lock and waited >= min(wait, LOW_MEM_WAIT_S):
            raise Busy(f"low memory: RAM {pct:.0f}% used (limit {MAX_MEMORY_PCT:.0f}%, {running} browser(s) running), "
                       f"{commit} MB commit free (need {MIN_COMMIT_MB}) - ACS_MAX_MEMORY_PCT / ACS_MIN_COMMIT_MB")
        await asyncio.sleep(0.5)
    _held.add(slot)
    token = _in_slot.set(True)
    try:
        yield
    finally:
        try:
            _in_slot.reset(token)
        except ValueError:     # closed from another context (e.g. an async generator finalised later)
            _in_slot.set(False)
        _held.discard(slot)
        lock.release()


def kill_tree(pid: int) -> None:
    """Kill a process and everything it started (proc.kill() alone leaves Chromium children on Windows)."""
    try:
        p = psutil.Process(pid)
        procs = p.children(recursive=True) + [p]
    except psutil.Error:
        return
    for c in procs:
        try:
            c.kill()
        except psutil.Error:
            pass


async def run_proc(*cmd, timeout: float, stdin: bytes = None, env=None):
    """Run a command, return (returncode, stdout, stderr). On timeout (asyncio.TimeoutError) or when the
    caller is cancelled, the whole process tree is killed before the exception propagates."""
    proc = await asyncio.create_subprocess_exec(
        *cmd, env=env,
        stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(stdin), timeout)
    except BaseException:
        kill_tree(proc.pid)
        try:
            await asyncio.wait_for(proc.wait(), 5)   # reap it, so its pipes close cleanly
        except BaseException:
            pass
        raise
    return proc.returncode, out, err
