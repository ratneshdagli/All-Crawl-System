import httpx

import acs  # noqa: F401  installs the cache


def test_clients_share_one_certificate_store():
    """Loading it takes seconds on Windows: see acs/__init__.py."""
    first, second = httpx.AsyncClient(), httpx.AsyncClient()
    assert first._transport._pool._ssl_context is second._transport._pool._ssl_context
