import asyncio
import subprocess
import sys

import acs  # noqa: F401  (must come first: loads .env and the socket fix)
from acs import router


def test_camoufox_needs_the_package_or_a_server(monkeypatch):
    monkeypatch.setattr(router.camoufox_layer, "_HAS_PKG", False)
    monkeypatch.setattr(router.camoufox_layer, "_LOCAL", "http://127.0.0.1:1")     # nothing listens there
    monkeypatch.setattr(router.camoufox_layer, "_BRIDGE_HOST", "")
    h = asyncio.run(router.health_check())
    assert h["layers"]["camoufox"] is False
    assert "CAMOUFOX_URL" in h["missing"]["camoufox"]


def test_importing_the_models_warns_about_nothing():
    r = subprocess.run([sys.executable, "-W", "error::UserWarning", "-c", "import acs.models"],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
