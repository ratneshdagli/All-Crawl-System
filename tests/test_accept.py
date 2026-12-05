"""A client that hangs up before accept (WinError 64) must not stop the server listening (Windows only)."""
import asyncio
import socket
import sys

import pytest

import acs  # noqa: F401  (installs the guard)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows proactor only")
def test_dropped_client_does_not_close_listener(monkeypatch):
    from asyncio import windows_events as we
    import acs as pkg

    async def main():
        loop = asyncio.get_running_loop()
        calls = []

        def fake(self, listener):          # first client vanished (WinError 64), second is real
            f = loop.create_future()
            calls.append(1)
            if len(calls) == 1:
                f.set_exception(OSError(22, "The specified network name is no longer available", None, 64))
            else:
                f.set_result(("conn", ("127.0.0.1", 1)))
            return f
        monkeypatch.setattr(pkg, "_accept", fake)
        s = socket.socket()
        try:
            got = await we.IocpProactor.accept(loop._proactor, s)
        finally:
            s.close()
        return got, len(calls)

    assert asyncio.run(main()) == (("conn", ("127.0.0.1", 1)), 2)
