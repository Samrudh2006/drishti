"""The brain's owner-only control channel, from Python.

`drishti serve` opens one of these next to the websocket: a unix socket in
`~/.drishti` on POSIX, a loopback TCP port with a random per-run token in a file
on Windows (a Windows service has no asyncio unix server). One request is one
connection and one JSON line each way, which is what `Hub.control` reads.

Using it, rather than opening a second session, is the whole reason the phone
adds no new way to act: the request lands in the session the person's own client
is already attached to, and that client carries the lines out.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any


class ControlError(RuntimeError):
    """The brain answered with a problem a person can read."""


def endpoint(port: int) -> Path:
    """Where `serve --port N` puts its control channel."""
    return Path.home() / ".drishti" / (f"control-{port}.json" if sys.platform == "win32" else f"control-{port}.sock")


def _windows_endpoint(path: Path) -> tuple[str, int, str]:
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ControlError("the brain is not running: start it with `drishti serve`") from exc
    return "127.0.0.1", int(info["port"]), str(info["token"])


async def call(port: int, op: str, **args: Any) -> Any:
    """One control request, one answer. Raises ControlError with the brain's words."""
    path = endpoint(port)
    request: dict[str, Any] = {"op": op, **args}
    if sys.platform == "win32":
        host, tcp_port, token = _windows_endpoint(path)
        request["token"] = token
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, tcp_port, limit=256 << 10), 5)
        except OSError as exc:
            raise ControlError(f"the brain is not running: {exc.strerror or exc}") from exc
    else:
        if not path.exists():
            raise ControlError("the brain is not running: start it with `drishti serve`")
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(str(path), limit=256 << 10), 5)
        except OSError as exc:
            raise ControlError(f"the brain is not answering: {exc.strerror or exc}") from exc
    try:
        writer.write(json.dumps(request).encode() + b"\n")
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), 20)
    finally:
        writer.close()
    if not line:
        raise ControlError("the brain closed the control channel without an answer")
    try:
        answer = json.loads(line)
    except ValueError as exc:
        raise ControlError("the brain sent something that is not an answer") from exc
    if not isinstance(answer, dict):
        raise ControlError("the brain sent something that is not an answer")
    if "error" in answer:
        raise ControlError(str(answer["error"]))
    if answer.get("offline"):
        raise ControlError("no Drishti client is connected to the brain on this PC")
    return answer.get("value")
