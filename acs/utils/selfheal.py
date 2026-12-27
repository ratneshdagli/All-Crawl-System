"""Tell exactly what is missing and how to fix it; optionally auto-install (ACS_AUTO_INSTALL=1)."""
import asyncio
import importlib
import os
import sys
from typing import Dict, List

_PY = sys.executable
# layer -> list of commands (each an argv list). First is the pip install.
FIXES: Dict[str, List[List[str]]] = {
    "curl_cffi":  [[_PY, "-m", "pip", "install", "curl_cffi"]],
    "playwright": [[_PY, "-m", "pip", "install", "playwright"], [_PY, "-m", "playwright", "install", "chromium"]],
    "patchright": [[_PY, "-m", "pip", "install", "patchright"], [_PY, "-m", "patchright", "install", "chromium"]],
    "crawl4ai":   [[_PY, "-m", "pip", "install", "crawl4ai"], ["crawl4ai-setup"]],
    "vision":     [[_PY, "-m", "pip", "install", "anthropic"]],
}
MANUAL = {
    "cdp": 'pip install "all-crawl-system[browser]"',
    "scrapling": f'{_PY} -m pip install "scrapling[fetchers]" && scrapling install, '
                 "then remove the _AVAILABLE=False override in acs/layers/scrapling_layer.py",
    "vision_key": "set ANTHROPIC_API_KEY (or ACS_VISION=1 with an `ant auth login` profile)",
}
_attempted: set = set()


def fix_text(layer: str) -> str:
    if layer in MANUAL:
        return MANUAL[layer]
    return " && ".join(" ".join(cmd) for cmd in FIXES.get(layer, [])) or "see layer docs"


def missing(modules: dict) -> Dict[str, str]:
    return {name: fix_text(name) for name, mod in modules.items()
            if getattr(mod, "_AVAILABLE", True) is False}


async def try_install(layer: str, module) -> bool:
    """Install once per process when ACS_AUTO_INSTALL=1, then reload the layer module."""
    if os.environ.get("ACS_AUTO_INSTALL") != "1" or layer not in FIXES or layer in _attempted:
        return False
    _attempted.add(layer)
    for cmd in FIXES[layer]:
        # stdout must stay clean: the MCP server speaks JSON-RPC over stdio.
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        if await proc.wait() != 0:
            return False
    importlib.invalidate_caches()
    importlib.reload(module)
    return getattr(module, "_AVAILABLE", True) is not False
