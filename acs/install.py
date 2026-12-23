"""One-time setup after `pip install -r requirements.txt`:  python -m acs.install [--docker]

Downloads the browsers the layers drive, creates .env, then shows which layers are ready.
--docker also starts SearXNG (optional: search falls back to DuckDuckGo/Bing without it).
"""
import asyncio
import shutil
import subprocess
import sys
from pathlib import Path

from acs import HOME as ROOT


def step(title: str, cmd: list[str]) -> bool:
    print(f"\n== {title}\n   $ {' '.join(cmd)}")
    try:
        ok = subprocess.run(cmd, cwd=ROOT).returncode == 0
    except FileNotFoundError as e:
        ok = False
        print(f"   {e}")
    print("   ok" if ok else "   FAILED (that layer is skipped until this works; re-run any time)")
    return ok


def module(name: str, *args: str) -> list[str]:
    """`python -m name args`, but importing acs first so it finds the same packages ACS uses."""
    code = f"import acs, runpy, sys; sys.argv = {[name, *args]!r}; runpy.run_module({name!r}, run_name='__main__')"
    return [sys.executable, "-c", code]


def main() -> None:
    py = sys.executable
    step("Chromium + Firefox for playwright", module("playwright", "install", "chromium", "firefox"))
    step("Chromium for patchright (stealth)", module("patchright", "install", "chromium"))
    step("Camoufox (anti-detect Firefox)", module("camoufox", "fetch"))

    env, example = ROOT / ".env", ROOT / ".env.example"
    if not env.exists() and example.exists():
        shutil.copy(example, env)
        print(f"\n== Created {env.name} from {example.name}: add keys there (all optional)")

    from acs.layers import chrome_layer
    packaged = Path(__file__).resolve().parent / "extension"     # present in a pip install, not in a checkout
    if packaged.is_dir():
        shutil.copytree(packaged, chrome_layer.EXT_DIR, dirs_exist_ok=True)     # also refreshes it after an upgrade
    chrome_layer.token()   # extension/acs_token.js must exist before Chrome loads the extension

    if not shutil.which("ffmpeg"):
        print("\n== ffmpeg not found: downloads still work, but video+audio come as one lower-quality "
              "file and audio stays in its original format. Install ffmpeg for best quality / mp3.")

    if "--docker" in sys.argv:
        step("SearXNG (meta-search) in Docker", ["docker", "compose", "up", "-d", "searxng"])

    from acs import router
    h = asyncio.run(router.health_check())
    layers = h.get("layers", {})
    print("\n== Layers")
    for name, ok in sorted(layers.items()):
        print(f"   {'OK ' if ok else '-- '} {name}")
    for name, fix in (h.get("missing") or {}).items():
        print(f"   fix {name}: {fix}")

    print(f"""
== Run
   REST + dashboard : {py} -m uvicorn acs.server:app --port 8900   ->  http://127.0.0.1:8900/app/
   Claude Code MCP  : claude mcp add --transport http -s user acs http://127.0.0.1:8900/mcp
                      (all sessions share the REST server above; stand-alone: claude mcp add acs -- "{py}" -m acs.mcp_server)
   Chrome extension : chrome://extensions -> Developer mode -> Load unpacked -> {ROOT / 'extension'}
                      (lets ACS use your real Chrome and its logins; only talks to 127.0.0.1)""")


if __name__ == "__main__":
    main()
