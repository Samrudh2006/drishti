"""`python -m drishti.phone`: wait for the brain, print the two addresses, then serve.

Three lines, because the person is standing at the PC and about to pick up a
phone: where the phone goes, where the consent page is, and what to do with the
code. Nothing here asks for a key, an account or a domain: the page is on this
network or it is nowhere.

The brain is waited for before the page is offered, because a page that answers
while the brain behind it refuses the connection is the failure this run hit:
`ConnectionRefusedError 1225` on 8765 with the brain claiming to listen.
"""

from __future__ import annotations

import argparse
import sys
import time

from drishti.phone import bridge, ready


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="drishti.phone", description="Serve Drishti's page to a phone on this network.")
    parser.add_argument("--brain-port", type=int, default=8765, help="the port `drishti serve` is listening on")
    parser.add_argument("--host", default="0.0.0.0", help="0.0.0.0 for this network, 127.0.0.1 for this PC only")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--code", default=None, help="use this pairing code instead of a random one (for a script)")
    parser.add_argument(
        "--brain-wait",
        type=float,
        default=ready.DEFAULT_TIMEOUT_S,
        help="how long to wait for the brain's port to accept a connection",
    )
    args = parser.parse_args(argv)

    try:
        ready.wait_until_listening("127.0.0.1", args.brain_port, args.brain_wait)
    except ready.BrainNotUp as exc:
        # Said plainly, and before the page is offered: a phone page over a brain
        # that is not there is a page whose every request fails for no stated reason.
        print(f"error: {exc}", file=sys.stderr)
        print("start the brain first: python -m drishti serve --port " + str(args.brain_port), file=sys.stderr)
        return 3

    try:
        server, pairing = bridge.start(args.brain_port, args.host, args.port, args.code)
    except OSError as exc:
        print(f"error: cannot listen on {args.host}:{args.port}: {exc.strerror or exc}", file=sys.stderr)
        return 2

    shown = bridge.lan_address() if args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{shown}:{args.port}"
    print(f"phone page: {url}", flush=True)
    print(f"consent page on this PC: http://127.0.0.1:{args.port}/consent", flush=True)
    print("the phone shows a six-digit code: type it on the consent page to let that phone in", flush=True)
    print(f"brain: control channel for port {args.brain_port}", flush=True)
    if args.host in ("0.0.0.0", "::"):
        print("this network only: nothing is opened to the internet", flush=True)
    bridge.qr_lines(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        return 0
    finally:
        try:
            server.shutdown()
        finally:
            server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
