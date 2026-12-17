"""Prove the phone path on Windows: pair, one instant task, one confirmation.

Runs on a CI runner with no screen for the phone, so the phone is a real Chrome
in headless mode at 390x844, driven over the DevTools protocol with real typing
and real mouse events, and photographed with Page.captureScreenshot. The PC side
is whatever client is attached to the brain; on a runner that is the shipped
drishti-client.exe, so the lines land on a real Windows desktop.

Two faults this run hit once, and what now happens instead:

* the client dialled 8765 and got `ConnectionRefusedError 1225` while the brain
  was printing "listening". The run now waits until the port accepts a real
  connection, and if it never does it prints what became of the brain, including
  the exit code a supervisor wrote down.
* the pairing view never appeared to headless Chrome and the run said only that.
  A wait that times out now photographs the page and prints its console, so the
  failure explains itself instead of describing itself.

    python scripts/phone_windows_proof.py --url http://127.0.0.1:8787 --out shots

The pairing code is read off the page, the way a person reads it off a phone, and
typed into the consent page on the PC - which is what this script is, so it posts
from 127.0.0.1 with the page's own origin. Writes one PNG per step and exits
non-zero if a step does not happen, so a run that half-works is not a green run.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import websockets

from drishti.phone import ready

TASK = "open https://example.com"
ASK = "press enter"


def find_chrome(given: str | None) -> str:
    if given:
        return given
    for name in ("google-chrome", "chrome", "chromium", "chromium-browser"):
        path = shutil.which(name)
        if path:
            return path
    for path in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ):
        if Path(path).exists():
            return path
    raise SystemExit("no Chrome found; pass --chrome")


def diagnose(what: str, console: list[str], shot: Path) -> str:
    """The sentence a timed-out wait leaves behind: what, what the page said, and the picture."""
    if console:
        tail = "\n".join(f"  {line}" for line in console[-12:])
        said = f"the page said:\n{tail}"
    else:
        said = "the page said nothing: no console output"
    return f"timed out waiting for {what}. Screenshot: {shot}\n{said}"


def wait_for_port(url: str, timeout: float, exit_code_file: str | None, log: str | None) -> float:
    """Wait until the phone page's port accepts a connection, or explain why it never did."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or "127.0.0.1"
    port = parts.port or 80
    try:
        return ready.wait_until_listening(host, port, timeout, exit_code=lambda: ready.read_exit_code(exit_code_file))
    except ready.BrainNotUp as exc:
        print(f"error: {exc}", flush=True)
        if log and Path(log).exists():
            tail = Path(log).read_text(encoding="utf-8", errors="replace").strip().splitlines()[-20:]
            print(f"--- {log} (last {len(tail)} lines)", flush=True)
            for line in tail:
                print(f"  {line}", flush=True)
        raise SystemExit(3) from exc


def answer_on_the_pc(url: str, code: str) -> int:
    """Type the code on the consent page, from this PC, with the page's own origin."""
    parts = urllib.parse.urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    body = urllib.parse.urlencode({"code": code}).encode()
    request = urllib.request.Request(f"{origin}/api/consent", data=body, method="POST")
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    request.add_header("Accept", "application/json")
    request.add_header("Origin", origin)
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            print("consent:", r.status, r.read().decode(errors="replace")[:200])
            return int(r.status)
    except urllib.error.HTTPError as exc:
        print("consent refused:", exc.code, exc.read().decode(errors="replace")[:300])
        return int(exc.code)


class Page:
    def __init__(self, ws_url: str, out: Path) -> None:
        self.ws_url = ws_url
        self.out = out
        self.ws = None
        self.seq = 0
        self.console: list[str] = []

    async def open(self) -> None:
        self.ws = await websockets.connect(self.ws_url, max_size=32 << 20)
        await self.call("Page.enable")
        await self.call("Runtime.enable")
        await self.call("Log.enable")
        await self.call("Emulation.setDeviceMetricsOverride",
                        {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True})

    def note(self, msg: dict) -> None:
        """Keep what the page said, so a timeout can quote it instead of guessing."""
        method = msg.get("method")
        params = msg.get("params") or {}
        if method == "Runtime.consoleAPICalled":
            args = " ".join(str(a.get("value", a.get("description", ""))) for a in params.get("args") or [])
            self.console.append(f"console.{params.get('type', 'log')}: {args}")
        elif method == "Log.entryAdded":
            entry = params.get("entry") or {}
            self.console.append(f"{entry.get('level', 'log')}: {entry.get('text', '')}")
        elif method == "Runtime.exceptionThrown":
            detail = (params.get("exceptionDetails") or {}).get("text") or ""
            self.console.append(f"exception: {detail}")

    async def call(self, method: str, params: dict | None = None) -> dict:
        self.seq += 1
        assert self.ws is not None
        await self.ws.send(json.dumps({"id": self.seq, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(await asyncio.wait_for(self.ws.recv(), 60))
            if msg.get("id") == self.seq:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})
            self.note(msg)

    async def js(self, expression: str):
        r = await self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
        return r.get("result", {}).get("value")

    async def shot(self, path: Path) -> None:
        r = await self.call("Page.captureScreenshot", {"format": "png"})
        path.write_bytes(base64.b64decode(r["data"]))
        print(f"shot: {path.name}", flush=True)

    async def fail(self, what: str) -> None:
        """A wait that timed out: photograph the page and quote its console, then stop."""
        shot = self.out / f"timeout-{what.replace(' ', '-')}.png"
        try:
            await self.shot(shot)
        except Exception as exc:  # a page that cannot be photographed is still a page to describe
            print(f"could not photograph the page: {exc}", flush=True)
        words = diagnose(what, self.console, shot)
        print(words, flush=True)
        raise SystemExit(words)

    async def wait_for(self, expression: str, what: str, timeout: float = 60.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if await self.js(expression):
                return
            await asyncio.sleep(0.3)
        await self.fail(what)

    async def click(self, selector: str) -> None:
        box = await self.js(
            "(() => { const e = document.querySelector(%s); if (!e) return null;"
            " const r = e.getBoundingClientRect(); return [r.x + r.width/2, r.y + r.height/2]; })()" % json.dumps(selector)
        )
        if not box:
            await self.fail(f"the element {selector}")
        x, y = box
        for kind in ("mousePressed", "mouseReleased"):
            await self.call("Input.dispatchMouseEvent",
                            {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1,
                             "buttons": 1 if kind == "mousePressed" else 0})
        await asyncio.sleep(0.2)

    async def type_into(self, selector: str, text: str) -> None:
        await self.js("document.querySelector(%s).focus()" % json.dumps(selector))
        await self.call("Input.insertText", {"text": text})
        await asyncio.sleep(0.2)


VISIBLE = (
    "(() => { const e = document.querySelector(%s);"
    " if (!e) return false; const r = e.getBoundingClientRect();"
    " const s = getComputedStyle(e);"
    " return !e.classList.contains('hidden') && r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; })()"
)


async def page_target(port: int) -> str:
    for _ in range(120):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=3) as r:
                for p in json.loads(r.read()):
                    if p.get("type") == "page":
                        return str(p["webSocketDebuggerUrl"])
        except Exception:
            pass
        await asyncio.sleep(0.5)
    raise SystemExit("no debuggable page in Chrome")


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True, help="the phone page, e.g. http://127.0.0.1:8787")
    parser.add_argument("--out", default="shots")
    parser.add_argument("--chrome", default=None)
    parser.add_argument("--port", type=int, default=9333)
    parser.add_argument("--brain-wait", type=float, default=30.0, help="how long to wait for the phone page's port")
    parser.add_argument("--brain-exit-code-file", default=None, help="a file a supervisor wrote the brain's exit code to")
    parser.add_argument("--brain-log", default=None, help="the brain's log, printed when its port never opens")
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    took = wait_for_port(args.url, args.brain_wait, args.brain_exit_code_file, args.brain_log)
    print(f"the phone page accepted a connection after {took:.2f}s", flush=True)

    profile = tempfile.mkdtemp(prefix="phone-proof-")
    chrome = subprocess.Popen(
        [
            find_chrome(args.chrome),
            "--headless=new",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-gpu",
            f"--user-data-dir={profile}",
            f"--remote-debugging-port={args.port}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        page = Page(await page_target(args.port), out)
        await page.open()
        await page.call("Page.navigate", {"url": args.url})

        # The phone shows the code; the PC types it. Nothing is typed on the phone.
        await page.wait_for(VISIBLE % json.dumps("#pair"), "the pairing view")
        await page.wait_for(
            "(() => { const t = (document.getElementById('code') || {}).textContent || '';"
            " return /^[0-9]{6}$/.test(t.trim()); })()",
            "the six-digit code on the phone",
        )
        await page.shot(out / "1-phone-pairing.png")
        code = str(await page.js("document.getElementById('code').textContent")).strip()
        print("the phone is showing a six-digit code", flush=True)

        if answer_on_the_pc(args.url, code) != 200:
            await page.fail("the consent page to accept the code")
        await page.wait_for(VISIBLE % json.dumps("#app"), "the app view")
        await asyncio.sleep(1.5)
        await page.shot(out / "2-phone-paired.png")

        await page.type_into("#say", TASK)
        await page.click("#send")
        await page.wait_for(
            "document.querySelector('#tasks .s') && document.querySelector('#tasks .s').textContent === 'done'",
            "the first task", 90,
        )
        await asyncio.sleep(2.0)
        await page.shot(out / "3-phone-task-done.png")
        print("task row:", await page.js("document.querySelector('#tasks').textContent"), flush=True)

        await page.type_into("#say", ASK)
        await page.click("#send")
        await page.wait_for("!document.getElementById('askcard').classList.contains('hidden')", "the confirmation", 60)
        await asyncio.sleep(1.0)
        await page.shot(out / "4-phone-asked.png")
        print("question:", await page.js("document.getElementById('asktext').textContent"), flush=True)

        await page.click("#allow")
        await page.wait_for("document.getElementById('askcard').classList.contains('hidden')", "the card to go", 60)
        await page.wait_for(
            "document.querySelector('#tasks .s') && document.querySelector('#tasks .s').textContent === 'done'",
            "the confirmed task", 90,
        )
        await asyncio.sleep(1.5)
        await page.shot(out / "5-phone-allowed.png")
        print("task row:", await page.js("document.querySelector('#tasks').textContent"), flush=True)
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=10)
        except subprocess.TimeoutExpired:
            chrome.kill()
        shutil.rmtree(profile, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
