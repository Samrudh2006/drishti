"""The packaged exe's entry point, run the way PyInstaller runs it.

PyInstaller runs src/drishti/client/__main__.py as a top-level script with no
parent package, so anything relative in it fails at startup. The first version of
the self-test imported `.app`, and the packaged exe died with "attempted relative
import with no known parent package" before it touched the network. The build
step had been failing on its own harness, so nobody saw it.
"""

from __future__ import annotations

import importlib.util
import socket
import time
from pathlib import Path
from types import ModuleType

ENTRY = Path(__file__).resolve().parents[1] / "src" / "drishti" / "client" / "__main__.py"


def load_without_a_package() -> ModuleType:
    """Load the entry point the way a frozen exe does: no parent package."""
    spec = importlib.util.spec_from_file_location("drishti_client_entry", ENTRY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # a relative import raises here
    return module


def closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_the_entry_point_loads_with_no_parent_package() -> None:
    module = load_without_a_package()
    assert callable(module.self_test)
    assert callable(module.main)


def test_the_self_test_against_a_dead_brain_fails_fast() -> None:
    module = load_without_a_package()
    started = time.monotonic()
    code = module.main(["--self-test", "--url", f"ws://127.0.0.1:{closed_port()}/v1/session"])
    took = time.monotonic() - started
    assert code == 1
    assert took < 15.0, took
