"""Persistent failure log — JSON Lines, rotating at 5 MB, 5 backups."""
import asyncio
import itertools
import json
import logging
import os
import re
import sys
import time
import traceback
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from acs import HOME

_LOG_DIR = Path(os.environ.get("ACS_LOG_DIR") or HOME / "logs")
_LOG_DIR.mkdir(parents=True, exist_ok=True)
_FAIL_FILE = _LOG_DIR / "failures.jsonl"
_REQ_FILE  = _LOG_DIR / "requests.jsonl"


def _make_handler(path: Path) -> RotatingFileHandler:
    h = RotatingFileHandler(path, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(message)s"))
    return h


_fail_log = logging.getLogger("acs.fail")
_fail_log.setLevel(logging.DEBUG)
_fail_log.propagate = False
_fail_log.addHandler(_make_handler(_FAIL_FILE))

_req_log = logging.getLogger("acs.req")
_req_log.setLevel(logging.DEBUG)
_req_log.propagate = False
_req_log.addHandler(_make_handler(_REQ_FILE))


def record_request(result) -> None:
    """Log every crawl result (success or failure)."""
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "url": result.url,
        "task": result.task,
        "success": result.success,
        "layer": result.layer,
        "layers_tried": result.layers_tried,
        "latency_ms": result.latency_ms,
        "status_code": result.status_code,
        "error": result.error,
        "cached": getattr(result, "cached", False),
        "escalation_log": result.escalation_log,   # why each layer was skipped or failed
    }
    _req_log.debug(json.dumps(entry, ensure_ascii=False))
    if not result.success:
        _fail_log.error(json.dumps(entry, ensure_ascii=False))


# ---- detailed operation log: every tool call, REST request, warning and traceback ----
def _process_name() -> str:
    """server (:8900) | public (:8901) | stdio. One file per process: Windows cannot rotate a shared file."""
    argv = " ".join(getattr(sys, "orig_argv", sys.argv))
    if "pytest" in argv:
        return "test"
    return "public" if "mcp_http" in argv else "server" if "acs.server" in argv or "run_acs" in argv else "stdio"


PROCESS = _process_name()
OPS_FILE = _LOG_DIR / f"ops-{PROCESS}.jsonl"
ERRORS_FILE = _LOG_DIR / f"errors-{PROCESS}.log"
_SECRET = re.compile(r"cookie|token|secret|passw|api_?key|authorization|proxy", re.I)
_ids = itertools.count(1)

_ops_log = logging.getLogger("acs.ops")
_ops_log.setLevel(logging.DEBUG)
_ops_log.propagate = False
_ops_log.addHandler(_make_handler(OPS_FILE))

# Warnings and tracebacks from ACS and its libraries (the servers run hidden, so stderr is lost).
_errors = RotatingFileHandler(ERRORS_FILE, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8", delay=True)
_errors.setFormatter(logging.Formatter("%(asctime)s %(process)d %(levelname)s %(name)s: %(message)s"))
_errors.setLevel(logging.WARNING)
for _name in ("", "uvicorn", "uvicorn.error"):          # uvicorn does not propagate to the root logger
    logging.getLogger(_name).addHandler(_errors)


def clip(value, key: str = ""):
    """Make a value safe and small enough to log: secrets removed, long text cut."""
    if key and _SECRET.search(key) and value:
        return "<redacted>"
    if isinstance(value, str):
        return value if len(value) <= 600 else value[:600] + f"...<{len(value)} chars>"
    if isinstance(value, dict):
        return {k: clip(v, str(k)) for k, v in list(value.items())[:40]}
    if isinstance(value, (list, tuple)):
        return [clip(v, key) for v in value[:30]]
    return value if isinstance(value, (int, float, bool, type(None))) else clip(str(value))


def op(event: str, **fields) -> None:
    entry = {"ts": datetime.now(timezone.utc).isoformat(), "pid": os.getpid(), "event": event}
    entry.update({k: clip(v, k) for k, v in fields.items()})
    _ops_log.debug(json.dumps(entry, ensure_ascii=False, default=str))


def _outcome(out) -> dict:
    """What the calling agent got back: size, and success/error/layers when the result is JSON."""
    blocks = out[0] if isinstance(out, tuple) else out
    texts = [getattr(b, "text", None) for b in blocks] if isinstance(blocks, list) else []
    if isinstance(blocks, dict):           # plain Python callers (download()) hand back the dict itself
        texts = [json.dumps(blocks, ensure_ascii=False, default=str)]
    info = {"result_chars": sum(len(t) for t in texts if t) or None}
    for t in texts:
        try:
            d = json.loads(t)
        except Exception:
            continue
        if isinstance(d, dict):
            info.update({k: d[k] for k in ("success", "error", "layer", "layers_tried", "escalation_log",
                                           "status_code", "note", "failed") if d.get(k) is not None})
            break
    return info


async def logged_call(name: str, arguments: dict, call):
    """Run one MCP tool call, writing a start line (so hung calls are visible) and an end line."""
    cid, t0 = f"{os.getpid()}-{next(_ids)}", time.monotonic()
    ms = lambda: int((time.monotonic() - t0) * 1000)
    if name == "browser":   # what an agent types, selects or runs in the owner's Chrome never goes to the log
        arguments = {k: (f"<{len(str(v))} chars>" if k in ("text", "value", "js", "key") and v else v) for k, v in arguments.items()}
        if arguments.get("steps"):
            arguments["steps"] = [{k: (f"<{len(str(v))} chars>" if k in ("text", "value", "js", "key") and v else v)
                                   for k, v in s.items()} if isinstance(s, dict) else s for s in arguments["steps"]]
    op("tool_start", call_id=cid, tool=name, args=arguments)
    try:
        out = await call()
    except asyncio.CancelledError:
        op("tool_end", call_id=cid, tool=name, ms=ms(), success=False, error="cancelled: the client gave up")
        raise
    except Exception as e:
        op("tool_end", call_id=cid, tool=name, ms=ms(), success=False, error=f"{type(e).__name__}: {e}",
           traceback=traceback.format_exc()[-3000:])
        logging.getLogger("acs.tool").warning("%s failed: %s", name, e, exc_info=True)
        raise
    op("tool_end", call_id=cid, tool=name, ms=ms(), **{"success": True, **_outcome(out)})
    return out


def _tail(path: Path, n: int) -> list:
    if not path.exists():
        return []
    # Logs: use errors="replace" so a single non-UTF-8 byte never crashes stats()/logs
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    out = []
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            pass
        if len(out) >= n:
            break
    return out


def recent_failures(n: int = 100) -> list:
    return _tail(_FAIL_FILE, n)


def recent_requests(n: int = 200) -> list:
    return _tail(_REQ_FILE, n)


def stats() -> dict:
    """Quick stats: total requests, failures, success rate from request log."""
    all_reqs = _tail(_REQ_FILE, 10000)
    total = len(all_reqs)
    if total == 0:
        return {"total": 0, "success": 0, "failures": 0, "success_rate": 1.0}
    succ = sum(1 for r in all_reqs if r.get("success"))
    return {
        "total": total,
        "success": succ,
        "failures": total - succ,
        "success_rate": round(succ / total, 3),
        "layer_counts": _count_layers(all_reqs),
    }


def _count_layers(reqs: list) -> dict:
    counts: dict = {}
    for r in reqs:
        if r.get("success") and r.get("layer"):
            counts[r["layer"]] = counts.get(r["layer"], 0) + 1
    return dict(sorted(counts.items(), key=lambda x: -x[1]))
