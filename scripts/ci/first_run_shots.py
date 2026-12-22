"""Pictures of the first-run page, taken from a page that is really being served.

A mockup is a drawing of what someone intends the page to look like. This starts
the page the client starts, reads the state the server really reports on the
machine it runs on, and has a real browser photograph it. Three states are
captured, and each one is reached by the page's own path:

* **fresh**: nothing set up. This is the state every machine is in on its first
  launch, so it is a real reading with nothing injected.
* **found**: a local server is answering with a model. Ollama is not installed
  here, so a stand-in answers the same `/api/tags` endpoint Ollama answers, and
  the page's own Check again button is pressed. The reading is the product's.
* **phone**: the phone card after the pairing press, which starts the real
  bridge on the real local address.

What it does not prove: that the browser the page opens in is the person's, or
that the page looks the same on Windows. Chrome on this machine is the browser
here; the Windows runner runs the same script with `--chrome`.

Usage:
    python scripts/ci/first_run_shots.py --out first-run-shots [--chrome PATH]
"""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

# This file runs two ways: `python scripts/ci/<name>.py` from a workflow, and
# `from scripts.ci.<name> import ...` from a test. Its own folder on the path makes the
# sibling helper importable both ways.
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from measured import photograph  # noqa: E402 - after the path insert, on purpose

VIEWPORT = "1300,1600"


def find_chrome(given: str = "") -> str:
    """The browser to photograph with: the argument, or the usual places."""
    if given:
        return given
    for name in ("google-chrome", "chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    for path in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ):
        if Path(path).is_file():
            return path
    raise SystemExit("no browser found; pass --chrome PATH")


def shoot(chrome: str, url: str, out: Path) -> None:
    """One photograph, after the page's own fetch has had time to land."""
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            chrome,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            f"--window-size={VIEWPORT}",
            # The page polls its own state on load; without a budget the shot is
            # taken before the first fetch resolves and every line reads "checking".
            "--virtual-time-budget=6000",
            f"--screenshot={out}",
            url,
        ],
        check=True,
        capture_output=True,
        timeout=90,
    )


def post(url: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(body or {}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as answer:
        return json.loads(answer.read() or b"{}")


class StandInOllama:
    """A server that answers the one request `ollama.installed` makes.

    It is not a model and it does not pretend to think: it exists so the page's
    "a local model is here" reading can be photographed on a machine where Ollama
    is not installed. The port is Ollama's own, so the reading is the product's.
    """

    def __init__(self, model: str = "qwen3-vl:8b") -> None:
        self.model = model
        self.httpd: ThreadingHTTPServer | None = None

    def start(self) -> bool:
        model = self.model

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
                if self.path != "/api/tags":
                    self.send_error(404)
                    return
                body = json.dumps({"models": [{"name": model, "model": model}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        # Something already answering on Ollama's port is somebody else's server,
        # and photographing its answer as this machine's reading would be a lie.
        # Asked before binding, because SO_REUSEADDR lets a second server bind a
        # port another one is listening on.
        try:
            with socket.create_connection(("127.0.0.1", 11434), timeout=0.3):
                return False
        except OSError:
            pass
        try:
            self.httpd = ThreadingHTTPServer(("127.0.0.1", 11434), Handler)
        except OSError:
            return False
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return True

    def wait_ready(self, timeout: float = 5.0) -> bool:
        """Wait until it answers, so the page's check cannot race its first accept.

        Binding and serving are two steps, and a probe that arrives between them
        waits out its timeout and reads as "no server", which is a photograph of
        the wrong state.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1) as answer:
                    if answer.status == 200:
                        return True
            except OSError:
                time.sleep(0.05)
        return False

    def stop(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="first-run-shots", help="folder for the pictures")
    parser.add_argument("--chrome", default="", help="the browser to photograph with")
    args = parser.parse_args(argv)

    chrome = find_chrome(args.chrome)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    from drishti.client import setup as first_page

    phones = first_page.Phones(8765)
    # Drive is the mode a double-click gets, so it is the mode the pictures show:
    # the page says what this run does, and a picture of any other mode would be a
    # picture of a launch nobody has.
    page = first_page.SetupServer(phones=phones, mode="drive")
    url = page.start()
    try:
        # 1. Nothing set up: the state a first launch is in, with no injection.
        shoot(chrome, url, out / "1-nothing-set-up.png")
        model = page.state()["model"]
        print(f"fresh: model kind={model['kind']!r} ready={model['ready']} label={model['label']!r}")

        # 2. A local server answering: press the page's own Check again.
        stand_in = StandInOllama()
        started = stand_in.start()
        try:
            ready = started and stand_in.wait_ready()
            print(f"stand-in: bound={started} answering={ready}")
            if ready:
                post(url + "api/check")
                shoot(chrome, url, out / "2-a-local-model-is-here.png")
                found = page.state()["model"]
                print(f"found: ready={found['ready']} offer={found['offer']!r} label={found['label']!r}")
            else:
                print("SKIP: port 11434 is already in use, so the found state was not photographed")
        finally:
            stand_in.stop()

        # 3. The phone card, after the pairing press.
        post(url + "api/phone")
        phone = page.state()["phone"]
        shoot(chrome, url, out / "3-your-phone.png")
        print(f"phone: started={phone.get('started')} url={phone.get('url')!r} error={phone.get('error')!r}")
    finally:
        page.stop()

    written = sorted(out.glob("*.png"))
    if not written:
        # `wrote []` and exit 0 is a green job with no evidence in it.
        print("FAIL: no photograph was written, so this run photographed nothing")
        print("      this is a missing measurement, not a product fault: the page never rendered.")
        return 1
    problems = [problem for problem in (photograph(path, "a first-run shot") for path in written) if problem]
    print(f"wrote {sorted(path.name for path in written)}")
    for problem in problems:
        print(f"FAIL: {problem}")
    if problems:
        print("      this is a missing measurement, not a product fault: the browser drew nothing.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
