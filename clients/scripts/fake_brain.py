"""The real brain running on the scripted model, for client tests.

It serves the same WebSocket the app serves, on a free loopback port, and says
`PORT <n>` on stdout before it serves anything - that line is how a test learns
where to connect. It stops when its stdin closes, which is also how a test ends
it, so nothing has to be signalled or reaped by pid.

No model, no key, no network beyond 127.0.0.1. The task store is in memory and
nothing is written outside --data-dir.

    python clients/scripts/fake_brain.py --data-dir .scratch/fake-brain
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from websockets.asyncio.server import serve

from drishti.config import Config
from drishti.server import Hub

# A frame from a real screen is a few hundred kilobytes; the cap is the same one
# the app's own server runs with, so a client cannot behave differently here.
MAX_FRAME = 8 << 20


async def serve_until_stdin_closes(args: argparse.Namespace) -> None:
    """Serve on an ephemeral port until stdin closes."""
    config = Config(provider=args.provider, decider="fake", stt="fake:search", data_dir=args.data_dir)
    hub = Hub(config)
    # origins=[None]: a client that sends no Origin header (every Rust client)
    # is accepted. This listens on loopback only, so it is not open to a page.
    async with serve(hub.websocket, "127.0.0.1", 0, max_size=MAX_FRAME, origins=[None]) as server:
        print(f"PORT {server.sockets[0].getsockname()[1]}", flush=True)
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, sys.stdin.read)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--provider", default="fake:demo")
    parser.add_argument("--data-dir", required=True, help="where the brain keeps its state")
    asyncio.run(serve_until_stdin_closes(parser.parse_args(argv)))


if __name__ == "__main__":
    main()
