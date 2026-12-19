"""PyInstaller entry point for the one-download Windows build.

One file, double-clicked, and it runs: it starts the brain it carries as a
child process of itself, waits until that brain is listening on loopback, then
opens the screen client against it. Nothing else is installed, no Python, no
model download.

The brain is started by re-running this same executable with a private flag.
In a frozen one-file build ``sys.executable`` is the bundle itself, so the
child is the same file the person downloaded; nothing extra has to ship beside
it. The flag is not offered in the help text because it is not a mode a person
chooses.

What this does not do: it does not install anything, so it is not called an
installer, and it does not bundle model weights, so a run that needs a model
still needs a key the person supplies.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time

# The flag that turns this executable into the brain instead of the app.
SERVE_FLAG = "--drishti-brain"
SERVE_FLAG_PORT = "--drishti-brain-port"


def _free_port() -> int:
    """A port the OS picks, so two runs on one machine do not collide."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _listening(port: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.25)
    return False


def _run_brain(port: int) -> int:
    from drishti.cli import main as cli_main

    return cli_main(["serve", "--port", str(port)])


def _run_app(argv: list[str]) -> int:
    from drishti.client.__main__ import main as client_main

    port = _free_port()
    child_args = [sys.executable, SERVE_FLAG, SERVE_FLAG_PORT, str(port)]
    brain = subprocess.Popen(child_args, close_fds=True)
    try:
        if not _listening(port, timeout=90.0):
            # The client would fail with a connection error that says nothing
            # about why. Say what actually happened.
            print(f"the brain this build carries never listened on {port}", file=sys.stderr)
            return 1
        if "--url" in argv:
            return client_main(argv)
        return client_main([*argv, "--url", f"ws://127.0.0.1:{port}/v1/session"])
    finally:
        brain.terminate()
        try:
            brain.wait(timeout=10)
        except subprocess.TimeoutExpired:
            brain.kill()


def main() -> int:
    argv = sys.argv[1:]
    # The element helper, the same way: one private flag, no help text, because it is not
    # a mode a person chooses. It reads another program's window, so it lives in a process
    # whose death is an exit code rather than the end of the app.
    from drishti.structure.win_helper import FLAG as ELEMENT_HELPER_FLAG
    from drishti.structure.win_helper import main as element_helper_main

    if ELEMENT_HELPER_FLAG in argv:
        return element_helper_main()
    if SERVE_FLAG in argv:
        port = 8765
        if SERVE_FLAG_PORT in argv:
            port = int(argv[argv.index(SERVE_FLAG_PORT) + 1])
        return _run_brain(port)
    return _run_app(argv)


if __name__ == "__main__":
    raise SystemExit(main())
