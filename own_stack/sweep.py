"""Reclaim Chrome profiles (and, opt-in, processes) leaked when an own_stack run is HARD-killed.

Graceful exit and cancel already clean up (Engine.__aexit__ / __aenter__), so this only matters on
SIGKILL / a crashed interpreter, which skips both. Then the per-fetch `own_stack_<pid>_<rand>` temp
profile and its Chrome survive -- a dev who Ctrl-breaks a bench can end up with many of each.

`sweep_profiles()` is always safe: it removes only own_stack_* temp dirs OLDER than min_age_s, and a
live fetch's profile is seconds old, so an active run is never touched. The CLI (`python -m
own_stack.sweep`) is different: it kills EVERY own_stack Chrome and, by default, removes own_stack_*
profiles of ANY age -- it can't tell a leaked run from a live sibling, so run it only when no
own_stack job is active. (Pass a min-age in seconds to spare recent profiles.)
"""
from __future__ import annotations

import glob
import os
import shutil
import time

_PREFIX = "own_stack_"


def _temp() -> str:
    return os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp"


def stale_profiles(min_age_s: float = 600, temp: str | None = None) -> list[str]:
    """own_stack_* dirs in temp whose mtime is older than min_age_s (older than any live fetch)."""
    temp = temp or _temp()
    now = time.time()
    out = []
    for p in glob.glob(os.path.join(temp, _PREFIX + "*")):
        try:
            if os.path.isdir(p) and now - os.path.getmtime(p) > min_age_s:
                out.append(p)
        except OSError:
            pass
    return out


def sweep_profiles(min_age_s: float = 600, temp: str | None = None) -> int:
    """Remove stale own_stack_* profile dirs. Safe to call at any time. Returns how many went away."""
    n = 0
    for p in stale_profiles(min_age_s, temp):
        shutil.rmtree(p, ignore_errors=True)
        if not os.path.exists(p):
            n += 1
    return n


def kill_chromes() -> int:
    """Best-effort kill of Chrome processes launched with an own_stack_ profile. NOT age-aware, so it
    may hit a live sibling run -- call only when idle (hence CLI-only, never from the fetch path).
    `own_stack_` (trailing underscore) matches the --user-data-dir, not `python -m own_stack.bench`."""
    killed = 0
    try:
        import psutil
    except Exception:
        psutil = None
    if psutil is not None:
        for pr in psutil.process_iter(["name", "cmdline"]):
            try:
                name = (pr.info.get("name") or "").lower()
                cl = " ".join(pr.info.get("cmdline") or [])
                if "chrom" in name and _PREFIX in cl and "--user-data-dir" in cl:
                    pr.kill()
                    killed += 1
            except Exception:
                pass
        return killed
    # No psutil: one platform command, best-effort.
    import subprocess
    import sys
    try:
        if sys.platform == "win32":
            ps = ("Get-CimInstance Win32_Process -Filter \"name='chrome.exe'\" | "
                  f"Where-Object {{ $_.CommandLine -like '*{_PREFIX}*' }} | "
                  "ForEach-Object { Stop-Process -Id $_.ProcessId -Force; 'k' }")
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                               capture_output=True, text=True, timeout=30)
            killed = r.stdout.count("k")
        else:
            # scope to Chrome's --user-data-dir flag, NOT a bare own_stack_ substring (which would also
            # match e.g. an editor open on own_stack_notes.md).
            r = subprocess.run(["pkill", "-f", "--", r"user-data-dir=.*own_stack_"], capture_output=True)
            killed = -1 if r.returncode == 0 else 0   # pkill reports no count; -1 = "some, count unknown"
    except Exception:
        pass
    return killed


if __name__ == "__main__":
    # Manual, IDLE-ONLY cleanup: kills ALL own_stack Chromes and (by default) removes own_stack_*
    # profiles of ANY age -- do NOT run it while an own_stack job is active. Optional arg = minimum
    # profile age in seconds to keep (e.g. `python -m own_stack.sweep 600` spares profiles < 10 min).
    import sys
    age = float(sys.argv[1]) if len(sys.argv) > 1 else 0
    procs = kill_chromes()   # kill FIRST: a live Chrome locks its profile dir on Windows -> rmtree fails
    time.sleep(0.5)          # let the OS release the file handles before we remove the dirs
    profs = sweep_profiles(min_age_s=age)
    print(f"killed {'unknown' if procs < 0 else procs} own_stack Chrome process(es); "
          f"swept {profs} profile dir(s)")
