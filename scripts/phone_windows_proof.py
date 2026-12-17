"""Prove the phone path on Windows: pair, one instant task, one confirmation.

Runs on a CI runner with no screen for the phone, so the phone is a real Chrome
in headless mode at 390x844, driven over the DevTools protocol with real typing
and real mouse events, and photographed with Page.captureScreenshot. The PC side
is whatever client is attached to the brain; on a runner that is the shipped
drishti-client.exe, so the lines land on a real Windows desktop.

    python scripts/phone_windows_proof.py --url http://127.0.0.1:8787 --code 481920 --out shots

Writes one PNG per step and prints the state each step saw. Exits non-zero if a
step does not happen, so a run that half-works is not a green run.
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
import urllib.request
from pathlib import Path

import websockets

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


class Page:
    def __init__(self, ws_url: str) -> None:
        self.ws_url = ws_url
        self.ws = None
        self.seq = 0

    async def open(self) -> None:
        self.ws = await websockets.connect(self.ws_url, max_size=32 << 20)
        await self.call("Page.enable")
        await self.call("Runtime.enable")
        await self.call("Emulation.setDeviceMetricsOverride",
                        {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True})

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

    async def js(self, expression: str):
        r = await self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
        return r.get("result", {}).get("value")

    async def wait_for(self, expression: str, what: str, timeout: float = 60.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if await self.js(expression):
                return
            await asyncio.sleep(0.3)
        raise SystemExit(f"timed out waiting for {what}")

    async def click(self, selector: str) -> None:
        box = await self.js(
            "(() => { const e = document.querySelector(%s); if (!e) return null;"
            " const r = e.getBoundingClientRect(); return [r.x + r.width/2, r.y + r.height/2]; })()" % json.dumps(selector)
        )
        if not box:
            raise SystemExit(f"no element {selector}")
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

    async def shot(self, path: Path) -> None:
        r = await self.call("Page.captureScreenshot", {"format": "png"})
        path.write_bytes(base64.b64decode(r["data"]))
        print(f"shot: {path.name}")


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
    parser.add_argument("--code", required=True, help="the pairing code the PC printed")
    parser.add_argument("--out", default="shots")
    parser.add_argument("--chrome", default=None)
    parser.add_argument("--port", type=int, default=9333)
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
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
        page = Page(await page_target(args.port))
        await page.open()
        await page.call("Page.navigate", {"url": args.url})
        await page.wait_for("!!document.getElementById('pair')", "the pairing view")
        await page.shot(out / "1-phone-pairing.png")

        await page.type_into("#code", args.code)
        await page.click("#pairgo")
        await page.wait_for("!document.getElementById('app').classList.contains('hidden')", "the app view")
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
        print("task row:", await page.js("document.querySelector('#tasks').textContent"))

        await page.type_into("#say", ASK)
        await page.click("#send")
        await page.wait_for("!document.getElementById('askcard').classList.contains('hidden')", "the confirmation", 60)
        await asyncio.sleep(1.0)
        await page.shot(out / "4-phone-asked.png")
        print("question:", await page.js("document.getElementById('asktext').textContent"))

        await page.click("#allow")
        await page.wait_for("document.getElementById('askcard').classList.contains('hidden')", "the card to go", 60)
        await page.wait_for(
            "document.querySelector('#tasks .s') && document.querySelector('#tasks .s').textContent === 'done'",
            "the confirmed task", 90,
        )
        await asyncio.sleep(1.5)
        await page.shot(out / "5-phone-allowed.png")
        print("task row:", await page.js("document.querySelector('#tasks').textContent"))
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
