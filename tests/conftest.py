"""Tests never talk to a second PC: offload is off unless a test turns it on (with stubs)."""
import pytest


@pytest.fixture(autouse=True)
def _no_offload(monkeypatch):
    import acs
    from acs import offload
    monkeypatch.setattr(offload, "MODE", "off")
