"""A brain that is a second late must not fail a task, and a dead brain must not hang."""

from __future__ import annotations

import asyncio
import socket
import time

import pytest

from drishti.client.app import Client


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class Listener:
    """A socket that starts accepting after a delay, and closes whatever connects."""

    def __init__(self, port: int, after: float) -> None:
        self.port = port
        self.after = after
        self._sock: socket.socket | None = None
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        async def run() -> None:
            await asyncio.sleep(self.after)
            self._sock = socket.socket()
            self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._sock.bind(("127.0.0.1", self.port))
            self._sock.listen(1)

        self._task = asyncio.create_task(run())

    async def stop(self) -> None:
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)
        if self._sock is not None:
            self._sock.close()


def client(url: str) -> Client:
    return Client(url=url, mode="dry", display=(1280, 800))


def test_a_brain_listening_late_still_gets_its_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    port = free_port()
    listener = Listener(port, after=1.5)

    async def run() -> bool:
        import websockets

        await listener.start()
        app = client(f"ws://127.0.0.1:{port}/v1/session")

        async def fake_connect(address: str, **kwargs: object) -> object:
            # The real connect either succeeds or is refused; the delay above is what
            # this test is about, so a refusal is reported the way websockets does.
            started = time.monotonic()
            while time.monotonic() - started < 5:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        return object()
                except OSError:
                    await asyncio.sleep(0.05)
            raise ConnectionRefusedError(111, "Connection refused")

        monkeypatch.setattr(websockets, "connect", fake_connect)
        socket_ = await app._connect(websockets, 1.0)
        await listener.stop()
        return socket_ is not None

    assert asyncio.run(run()) is True


def test_a_brain_that_never_listens_fails_with_its_address_in_under_ten_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> tuple[float, str]:
        import websockets

        port = free_port()
        app = client(f"ws://127.0.0.1:{port}/v1/session")

        async def refused(address: str, **kwargs: object) -> object:
            raise ConnectionRefusedError(111, "Connection refused")

        monkeypatch.setattr(websockets, "connect", refused)
        started = time.monotonic()
        with pytest.raises(RuntimeError) as caught:
            await app._connect(websockets, 1.0)
        return time.monotonic() - started, str(caught.value)

    elapsed, message = asyncio.run(run())
    assert elapsed < 10
    assert "did not answer" in message and "127.0.0.1" in message
