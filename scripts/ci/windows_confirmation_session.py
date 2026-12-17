"""Prove a confirmation on an interactive Windows desktop, against scratch text.

Run on an unlocked desktop with no other work open. One case per invocation:
    python scripts/ci/windows_confirmation_session.py yes --out yes-proof
    python scripts/ci/windows_confirmation_session.py no --out no-proof
    python scripts/ci/windows_confirmation_session.py late --out late-proof
    python scripts/ci/windows_confirmation_session.py escape --out escape-proof
    python scripts/ci/windows_confirmation_session.py moved --out moved-proof

Use the physical mouse for Yes or No; injected button input is deliberately refused.
For late, let the prompt close on its own, then click where Yes was. For moved, wait
until the scratch edit moves, then click Yes. For escape, press Escape twice. Add
--exe with the path to the installed client to prove the release binary as well.
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

from PIL import ImageGrab
from websockets.asyncio.server import serve

from drishti.config import load_config
from drishti.engine.confirmtarget import CAPABILITY
from drishti.server import Hub

SCRATCH = "Xscratch text for confirmation"
TITLE = "Drishti confirmation scratch pad"


class ScratchPad:
    """A real Win32 edit control. Only this disposable text may change."""

    def __init__(self) -> None:
        dll = ctypes.WinDLL
        self.user = user = dll("user32", use_last_error=True)
        kernel = dll("kernel32", use_last_error=True)
        kernel.GetModuleHandleW.restype = wintypes.HMODULE
        hmodule = kernel.GetModuleHandleW(None)
        user.CreateWindowExW.argtypes = [
            wintypes.DWORD,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            wintypes.HMENU,
            wintypes.HINSTANCE,
            wintypes.LPVOID,
        ]
        user.CreateWindowExW.restype = wintypes.HWND
        self.window = user.CreateWindowExW(
            0, "STATIC", TITLE, 0x10CF0000, 190, 290, 660, 185, None, None, hmodule, None
        )
        self.edit = user.CreateWindowExW(
            0x200, "EDIT", SCRATCH, 0x50010084, 20, 30, 590, 85, self.window, None, hmodule, None
        )
        if not self.window or not self.edit:
            raise RuntimeError("could not open the scratch edit")
        user.SetForegroundWindow(self.window)
        user.SetFocus(self.edit)
        user.SendMessageW(self.edit, 0x00B1, 0, 0)  # EM_SETSEL, put the caret before X

    def pump(self) -> None:
        msg = wintypes.MSG()
        while self.user.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            self.user.TranslateMessage(ctypes.byref(msg))
            self.user.DispatchMessageW(ctypes.byref(msg))

    def text(self) -> str:
        buffer = ctypes.create_unicode_buffer(256)
        self.user.GetWindowTextW(self.edit, buffer, len(buffer))
        return buffer.value

    def move_edit(self) -> None:
        self.user.MoveWindow(self.edit, 38, 46, 565, 66, True)


async def wait_until(predicate: Any, seconds: float) -> Any:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if value := predicate():
            return value
        await asyncio.sleep(0.02)
    raise RuntimeError("condition not met in time")


async def run(args: argparse.Namespace) -> None:
    os.environ["DRISHTI_HOME"] = str(args.out / "state")
    os.environ["DRISHTI_PILL_CAPTURABLE"] = "1"  # evidence only, on the disposable desktop
    cfg = load_config()
    cfg.provider = "fake:"
    cfg.decider = "local"
    cfg.risk_threshold = 0.0  # the offline gate always asks for this ordinary live command
    cfg.risk_fast_path = False
    cfg.confirmations = True
    pad = ScratchPad()

    async def pump() -> None:
        while True:
            pad.pump()
            await asyncio.sleep(0.01)

    ui = asyncio.create_task(pump())
    hub = Hub(cfg)
    async with serve(hub.websocket, "127.0.0.1", 0, max_size=8 << 20) as server:
        port = server.sockets[0].getsockname()[1]
        entry = [str(args.exe)] if args.exe else [sys.executable, "-m", "drishti.client"]
        child = subprocess.Popen(
            entry
            + [
                "--no-spawn",
                "--mode",
                "drive",
                "--seconds",
                "90",
                "--log",
                str(args.out / "client.log"),
                "--url",
                f"ws://127.0.0.1:{port}/v1/session",
            ],
        )
        try:
            session = await wait_until(lambda: next(iter(hub.sessions), None), 12)
            assert CAPABILITY in session.capabilities, "not the shipped confirmation client"
            assert pad.text() == SCRATCH, pad.text()
            replies: list[bool] = []
            original_resolve = session.resolve

            def observe_reply(key: str, value: Any) -> None:
                if session.pending_detail.get(key, {}).get("kind") == "confirm.request":
                    replies.append(value.get("approved") is True)
                original_resolve(key, value)

            session.resolve = observe_reply
            job = asyncio.create_task(session.call("act", lines=["press delete"]))
            await wait_until(lambda: session.pending_asks() or job.done(), 12)
            if not session.pending_asks():
                raise RuntimeError(f"no real confirmation reached the wire: {job.result()!r}")
            opened = time.monotonic()
            print(session.pending_asks(), flush=True)
            await asyncio.sleep(0.7)
            assert not replies and pad.text() == SCRATCH, "answer arrived before the proof capture"
            ImageGrab.grab().save(args.out / "question.png")
            print("Question captured; respond according to this case.", flush=True)
            if args.case == "moved":
                await asyncio.sleep(2)
                pad.move_edit()
                print("The edit moved. Click Yes now.", flush=True)
            if args.case == "late":
                await asyncio.sleep(53)
                ImageGrab.grab().save(args.out / "countdown.png")
            try:
                outcome = await asyncio.wait_for(job, 65 if args.case == "late" else 60)
            except ValueError as exc:
                if args.case != "escape" or str(exc) != "interrupted":
                    raise
                outcome = ["interrupted"]
            elapsed = time.monotonic() - opened
            if args.case == "late":
                print("The question expired. Click where Yes was now.", flush=True)
                await asyncio.sleep(5)
            else:
                await asyncio.sleep(0.3)
            expected = SCRATCH[1:] if args.case == "yes" else SCRATCH
            result = {
                "case": args.case,
                "result": outcome,
                "text": pad.text(),
                "expected": expected,
                "elapsed_s": round(elapsed, 2),
                "replies": replies,
                "posted": session.posted_lines,
            }
            (args.out / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            ImageGrab.grab().save(args.out / "after.png")
            assert pad.text() == expected, result
            assert bool(session.posted_lines) == (args.case == "yes"), result
            if args.case == "escape":
                assert not replies and outcome == ["interrupted"], result
            elif args.case == "late":
                assert elapsed >= 59 and True not in replies, result
            else:
                assert replies == [args.case != "no"], result
        finally:
            child.terminate()
            child.wait(timeout=5)
            ui.cancel()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=("yes", "no", "late", "escape", "moved"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--exe", type=Path)
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        parser.error("an interactive Win32 desktop is required")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
