"""`python -m drishti.phone`: print the address and the code, then serve.

Two lines and a code, because the person is standing at the PC and about to pick
up a phone. Nothing here asks for a key, an account or a domain: the page is on
this network or it is nowhere.
"""

from __future__ import annotations

import argparse
import sys
import time

from drishti.phone import bridge


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="drishti.phone", description="Serve Drishti's page to a phone on this network.")
    parser.add_argument("--brain-port", type=int, default=8765, help="the port `drishti serve` is listening on")
    parser.add_argument("--host", default="0.0.0.0", help="0.0.0.0 for this network, 127.0.0.1 for this PC only")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--code", default=None, help="use this pairing code instead of a random one (for a script)")
    args = parser.parse_args(argv)

    try:
        server, pairing = bridge.start(args.brain_port, args.host, args.port, args.code)
    except OSError as exc:
        print(f"error: cannot listen on {args.host}:{args.port}: {exc.strerror or exc}", file=sys.stderr)
        return 2

    shown = bridge.lan_address() if args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{shown}:{args.port}"
    print(f"phone page: {url}", flush=True)
    print(f"pairing code: {pairing.code}", flush=True)
    print(f"brain: control channel for port {args.brain_port}", flush=True)
    if args.host in ("0.0.0.0", "::"):
        print("this network only: nothing is opened to the internet", flush=True)
    bridge.qr_lines(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
