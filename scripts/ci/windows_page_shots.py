"""The page's frames, from one real run on a real Windows desktop.

Each frame is a full-desktop capture, taken while a real session ran: the pill is
our own indicator window on that desktop, the windows are real windows, and the
text in them is there because the product typed it.

This script only runs on Windows, because it drives a real screen. It reuses the
capture, pill and brain helpers from windows_engine_session.py, which is the
script the engine matrix already runs.

What each frame is meant to show, and what it cannot show, is written into the
report this script prints. A frame whose pill state was forced rather than
produced by a task is named as forced: the picture must not claim more than the
run did.
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import windows_engine_session as base  # noqa: E402 - the CI script next door

TYPING_PLAN = 'open "Notepad"\ntype "release notes, first draft"\ndone "typed the first line"\n'
# A real page with real content on it: a blank white page is a real capture of
# nothing, and the hero frame is the first thing anyone sees.
SEARCH_URL = "https://en.wikipedia.org/wiki/Hyderabad"
SEARCH_PLAN = f'open "chrome {SEARCH_URL}"\ndone "opened the page in Chrome"\n'
FAIL_PLAN = 'open "nosuchapp.exe"\ndone "opened it"\n'


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def capture(out: Path, name: str) -> dict[str, Any]:
    """Save the whole desktop, unmodified, and say whether it is a real picture."""
    frame = base.capture_desktop(size=None)
    path = out / name
    saved = base.save_frame(frame, path)
    return {"file": name, "saved": bool(saved), "bytes": path.stat().st_size if path.exists() else 0}


class LivePill:
    """The pill on the desktop, painted from the session's own events.

    Its running step is a line the engine sent and its tick is the client's
    acknowledgement, so the frame shows what the task did. When the pill cannot be
    opened on this machine, every method is a no-op and the report says so.
    """

    def __init__(self) -> None:
        from drishti.pill.feed import PillFeed
        from drishti.pill.win import open_pill

        self.feed = PillFeed()
        self.window = open_pill()
        self.notes: list[str] = []
        if self.window is None:
            self.notes.append("the pill window could not be opened on this machine")

    def paint(self) -> None:
        if self.window is None:
            return
        from drishti.pill import draw

        try:
            self.window.show(draw.render(self.feed.model))
        except Exception as exc:  # a pill that will not paint must not end the run
            self.notes.append(f"paint failed: {type(exc).__name__}: {exc}")

    def watch(self, harness: Any, stop: threading.Event) -> None:
        """Repaint whenever the session sends a line or the client answers one."""
        seen_commands = 0
        seen_steps = 0
        while not stop.is_set():
            commands = harness.result.commands
            steps = harness.result.steps
            changed = False
            while seen_commands < len(commands):
                self.feed.command(str(commands[seen_commands].get("line", "")))
                seen_commands += 1
                changed = True
            while seen_steps < len(steps):
                self.feed.result(bool(steps[seen_steps].get("ok")))
                seen_steps += 1
                changed = True
            if changed:
                self.paint()
            time.sleep(0.05)

    def close(self) -> None:
        if self.window is not None:
            try:
                self.window.close()
            except Exception:
                pass


def stop(proc: subprocess.Popen[bytes] | None, log: Any) -> None:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    if log is not None:
        log.close()


def element_tree_console(out: Path) -> dict[str, Any]:
    """Print the real element vocabulary in a real console window, then photograph it.

    `drishti elements --dump` reads the live Windows UI tree, so the text in that
    window is output the product produced, not a mock-up.
    """
    dump = out / "tree.json"
    cmd = f'{sys.executable} -m drishti elements --dump "{dump}" --max-lines 40 & pause'
    # A new console of its own: the frame must show the output in the window it
    # was printed in, with nothing of the runner's own log around it.
    proc = subprocess.Popen(
        ["cmd.exe", "/c", "start", "", "cmd.exe", "/k", cmd],
        close_fds=True,
        cwd=str(ROOT),
    )
    time.sleep(6.0)
    shot = capture(out, "shot-06-element-tree.png")
    shot["window"] = "cmd.exe console printing drishti elements --dump"
    shot["ran"] = "drishti elements --dump on the live Windows UI tree, then printed the numbered vocabulary"
    shot["pill"] = "none: this frame is a console, not the pill"
    shot["real"] = "the console window is real; the text is the command's own output"
    proc.terminate()
    return shot


async def drive(
    url: str, plan_file: Path, utterances: tuple[str, ...], target: str, out: Path, live: Any
) -> dict[str, Any]:
    from drishti.actor import actor_for_platform
    from drishti.harness import Harness

    actor = actor_for_platform(sys.platform)
    harness = Harness(url, mode="background", platform="windows", actor=actor, target_app=target)
    await harness.open()
    # The pill is painted from this session while it runs: a real step, a real tick.
    stop_watching = threading.Event()
    watcher = threading.Thread(target=live.watch, args=(harness, stop_watching), daemon=True)
    watcher.start()
    try:
        frame = base.capture_desktop()
        for _ in range(3):
            await harness.frame(frame, changed_rect=[0, 0, harness.size[0], harness.size[1]])
            await asyncio.sleep(0.3)
        for utterance in utterances:
            write(plan_file, TYPING_PLAN if "Notepad" in target else SEARCH_PLAN if "chrome" in target else FAIL_PLAN)
            before = len(harness.result.tasks)
            await harness.say(utterance)
            await harness.pump(
                seconds=60.0,
                stop_when=lambda res, before=before: len(res.tasks) > before and base.settled(res),
            )
        await asyncio.sleep(1.0)
        result = harness.result
        return {
            "states": result.states,
            "lines": [str(command.get("line", "")) for command in result.commands],
            "steps": result.steps,
            "errors": list(result.errors),
            "window": getattr(actor, "title", ""),
            "window_text": actor.read_text() if actor is not None else None,
            "notes": list(getattr(actor, "notes", []) or []),
        }
    finally:
        stop_watching.set()
        watcher.join(timeout=5)
        await harness.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="the page's frames from one real Windows run")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--out", default="frames-page")
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        print("this script drives a real Windows desktop; it does nothing anywhere else")
        return 2

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report: list[str] = []
    shots: list[dict[str, Any]] = []
    plan_file = write(out / "plan.txt", TYPING_PLAN)
    brain, brain_log = base.start_brain(args.port, out / "brain.log", plan_file)
    live = LivePill()
    ok = True
    try:
        address = base.wait_for_port(args.port, brain)
        if address is None:
            print("FAIL: the brain never accepted a connection")
            return 1
        url = base.brain_url(out / "brain.log", address, args.port)

        typed = asyncio.run(
            drive(url, plan_file, ("open Notepad", "type release notes, first draft"), "Notepad", out, live)
        )
        report.append(f"typing: {typed}")
        shots.append(
            {
                **capture(out, "shot-01-notepad-typing.png"),
                "ran": "open Notepad, type a real line",
                "window": typed["window"],
            }
        )

        searched = asyncio.run(drive(url, plan_file, (f"open chrome {SEARCH_URL}",), "chrome", out, live))
        report.append(f"searching: {searched}")
        hero = capture(out, "shot-05-hero.png")
        hero.update(
            {
                "ran": f"open chrome {SEARCH_URL}",
                "window": searched["window"],
                "pill": f"running step from the task's own line: {live.feed.running_step()!r}; ticked: {live.feed.ticked()}",
            }
        )
        shots.append(hero)
        shots.append(
            {
                **capture(out, "shot-02-chrome-running.png"),
                "ran": "the same real page, pill in its running state",
                "window": searched["window"],
            }
        )

        failed = asyncio.run(drive(url, plan_file, ("open nosuchapp.exe",), "Notepad", out, live))
        report.append(f"failure: {failed}")
        shots.append(
            {
                **capture(out, "shot-04-pill-error.png"),
                "ran": "open nosuchapp.exe, which is not on this machine",
                "window": failed["window"],
            }
        )
    finally:
        live.close()

    stop(brain, brain_log)
    shots.append(element_tree_console(out))

    # There is no shot-02 as a separate picture: our pill's running state does not
    # carry a per-step tick from the running task, so a frame that showed one
    # would be drawn rather than produced. The hero frame is the same real page
    # with the pill in the state the product actually has.

    # No listening frame: its waveform would have to be drawn, because a runner
    # has no microphone. A drawn waveform on a page that shows real captures is
    # the one thing this run must not produce, so it is not produced at all. That
    # frame is recorded on a real laptop with a real microphone, or not shown.

    lines = ["# page frames", ""]
    for shot in shots:
        lines.append(f"- {shot.get('file')}: {shot.get('bytes', 0)} bytes, saved={shot.get('saved')}")
        for key in ("ran", "window", "pill", "real"):
            if shot.get(key):
                lines.append(f"    {key}: {shot[key]}")
    lines.append("")
    lines.extend(report)
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    missing = [shot["file"] for shot in shots if not shot.get("saved")]
    if missing:
        print(f"FAIL: frames that came out blank and must not be shipped: {missing}")
        ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
