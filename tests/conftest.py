"""Tests never talk to a second PC: offload is off unless a test turns it on (with stubs)."""
import os
import tempfile

import pytest

# set before acs.utils.limits is imported: tests must never take the live ACS's browser-slot locks
os.environ["ACS_LOCK_DIR"] = tempfile.mkdtemp(prefix="acs-test-locks-")
os.environ["ACS_LOG_DIR"] = tempfile.mkdtemp(prefix="acs-test-logs-")     # nor write into its logs
os.environ.pop("ACS_WORKER_TOKEN", None)
os.environ["ACS_ALLOWED_HOSTS"] = "testserver"   # the host name FastAPI's TestClient sends


@pytest.fixture(autouse=True)
def _no_offload(monkeypatch):
    import acs
    from acs import offload
    monkeypatch.setattr(offload, "MODE", "off")
    from acs import research
    research._found.clear()                                 # no search answer carried from one test to the next
    monkeypatch.delenv("ACS_WORKER_TOKEN", raising=False)   # the real one lives in .env
