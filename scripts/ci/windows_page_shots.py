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
import hashlib
import io
import os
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

# The hero: four short lines in a real Notepad, typed by the product one line at a
# time. A line break is a key, not a character - a newline inside the typed text is
# ignored by an edit control - so the plan presses Enter between the lines.
HERO_LINES = (
    "release notes, draft",
    "the pill shows the plan",
    "then the queue behind it",
    "next: the hand-run",
)
HERO_PLAN = (
    'open "Notepad"\n'
    f'type "{HERO_LINES[0]}"\npress return\n'
    f'type "{HERO_LINES[1]}"\npress return\n'
    f'type "{HERO_LINES[2]}"\npress return\n'
    f'type "{HERO_LINES[3]}"\n'
    'done "typed four lines into Notepad"\n'
)
# Three instructions in one breath: the splitter makes three tasks, the first runs
# and two wait behind it, which is the pill's "then 2 more" row.
HERO_UTTERANCE = "open Notepad, then type the release notes, then save them as notes.txt"
# A real page with real content on it: a blank white page is a real capture of
# nothing, and the hero frame is the first thing anyone sees.
SEARCH_URL = "https://en.wikipedia.org/wiki/Hyderabad"
SEARCH_PLAN = f'open "chrome {SEARCH_URL}"\ndone "opened the page in Chrome"\n'
FAIL_PLAN = 'open "nosuchapp.exe"\ndone "opened it"\n'


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def display_scale(pill_width: int) -> str:
    """What scale this desktop runs at, and so how big the pill really is.

    The pill is drawn at its theme's size in device-independent pixels. On a 125%
    display those 420 pixels are either 525 physical ones (a DPI-aware process) or
    420 physical ones stretched by Windows (an unaware one, which also softens the
    text). The frame cannot say which it got by looking at it, so the run asks.
    """
    import ctypes

    dpi = 96
    aware = -1
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)  # type: ignore[attr-defined]
        try:
            dpi = int(user32.GetDpiForSystem())
        except Exception:
            hdc = user32.GetDC(None)
            dpi = int(gdi32.GetDeviceCaps(hdc, 88))  # LOGPIXELSX
            user32.ReleaseDC(None, hdc)
        try:
            value = ctypes.c_int()
            ctypes.WinDLL("shcore").GetProcessDpiAwareness(None, ctypes.byref(value))
            aware = int(value.value)  # 0 unaware, 1 system, 2 per-monitor
        except Exception:
            aware = -1
    except Exception as exc:  # a machine that will not answer is reported, not assumed
        return f"display scale: could not be read ({type(exc).__name__}: {exc})"
    scale = dpi / 96
    drawn = pill_width if aware != 0 else int(round(pill_width * scale))
    how = "scaled by Windows (this process is DPI unaware, so the pill's text is stretched)" if aware == 0 else "drawn 1:1, text at 100%"
    return (
        f"display scale: {dpi} dpi, {scale:.2f}x, process DPI awareness {aware} ({how}); "
        f"pill {pill_width}px drawn, {drawn}px on the desktop"
    )


def hide_foreign_windows(keep: tuple[str, ...] = ()) -> list[str]:
    """Minimise every window this run did not open, before the shutter.

    A frame that shows the runner's own console advertises the machine that took
    the photo, which is the one thing a real capture must never do. Only the
    windows the product opened - and the pill - may be in frame.
    """
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
    sw_minimize = 6
    hidden: list[str] = []
    prototype = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
    callback_type = prototype(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd: Any, _param: Any) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = int(user32.GetWindowTextLengthW(hwnd))
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value
        if any(word.lower() in title.lower() for word in keep if word):
            return True
        user32.ShowWindow(hwnd, sw_minimize)
        hidden.append(title)
        return True

    user32.EnumWindows(callback_type(callback), 0)
    return hidden


def capture(out: Path, name: str, keep: tuple[str, ...] = ()) -> dict[str, Any]:
    """Save the whole desktop, unmodified, and say whether it is a real picture."""
    hidden = hide_foreign_windows(keep)
    frame = base.capture_desktop(size=None)
    path = out / name
    saved = base.save_frame(frame, path)
    return {
        "file": name,
        "saved": bool(saved),
        "bytes": path.stat().st_size if path.exists() else 0,
        **({"minimised": hidden} if hidden else {}),
    }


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
        seen_plans = 0
        while not stop.is_set():
            commands = harness.result.commands
            steps = harness.result.steps
            plans = harness.result.plans
            changed = False
            waiting = [
                str(task.get("title", ""))
                for task in harness.result.tasks
                if str(task.get("state")) == "queued" and task.get("title")
            ]
            if waiting != self.feed.model.queue:
                self.feed.queued(waiting)
                changed = True
            while seen_plans < len(plans):
                # A plan the engine showed before acting: the pill displays the
                # model's own steps, with nothing marked running yet.
                self.feed.plan_shown([str(item) for item in plans[seen_plans].get("steps") or []])
                seen_plans += 1
                changed = True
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
    """Run the real element dump, then photograph its output in a real console.

    The command runs first and its own stdout is what the console shows: if the
    dump cannot read the tree (no uiautomation, no window), this frame is not
    evidence and says so instead of photographing an error.
    """
    out = out.resolve()
    dump = out / "tree.json"
    text = out / "elements.txt"
    run = subprocess.run(  # noqa: S603 - a fixed command with fixed arguments
        [sys.executable, "-m", "drishti", "elements", "--dump", str(dump), "--max-lines", "40"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    # The dump writes the tree and prints a one-line summary; the numbered
    # vocabulary the page is meant to show comes from reading that tree back.
    shown = subprocess.run(  # noqa: S603 - a fixed command with fixed arguments
        [sys.executable, "-m", "drishti", "elements", "--from-json", str(dump), "--max-lines", "40"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    text.write_text(
        (run.stdout or "") + (run.stderr or "") + "\n" + (shown.stdout or "") + (shown.stderr or ""), encoding="utf-8"
    )
    ok = (
        run.returncode == 0
        and shown.returncode == 0
        and dump.exists()
        and dump.stat().st_size > 0
        and bool((shown.stdout or "").strip())
    )
    shot: dict[str, Any] = {
        "file": "shot-06-element-tree.png",
        "window": "cmd.exe console showing the dump's own output",
        "ran": "drishti elements --dump on the live Windows UI tree, then its output shown in a console",
        "pill": "none: this frame is a console, not the pill",
        "real": "the console window is real and the text is the command's own output, not re-rendered by us",
        "exit": run.returncode,
    }
    if not ok:
        shot.update({"saved": False, "bytes": 0, "why": f"the element dump failed: {text.read_text()[:300]}"})
        return shot
    proc = subprocess.Popen(  # noqa: S603 - fixed command, fixed arguments
        ["cmd.exe", "/c", "start", "", "cmd.exe", "/k", f'type "{text}" & pause'],
        close_fds=True,
        cwd=str(ROOT),
    )
    time.sleep(6.0)
    shot.update(capture(out, "shot-06-element-tree.png", keep=("cmd.exe", "Administrator:")))
    proc.terminate()
    return shot


async def pump_with_go(harness: Any, seconds: float, stop_when: Any = None) -> Any:
    """Pump the session, answering every plan the engine shows with a go.

    A shown plan waits for an answer, so a pump that never answers would sit on
    the plan until the run timed out and photograph nothing. The go is sent after
    the plan has arrived, so the frame still shows a plan the engine asked for.
    """
    approved = len(harness.result.plans)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        await harness.pump(seconds=0.25, stop_when=stop_when)
        while approved < len(harness.result.plans):
            await harness.approve_plan()
            approved += 1
        if stop_when is not None and stop_when(harness.result):
            break
    return harness.result


async def hero(url: str, plan_file: Path, out: Path, live: Any) -> dict[str, Any]:
    """The frame on the page: four real typed lines, the real plan, the real queue.

    The shutter is not a sleep: it fires on the moment the last typed line is in
    Notepad, which is the one moment the frame can show all three things at once -
    text on the screen, a plan on the pill, and instructions still waiting behind it.
    """
    from drishti.actor import actor_for_platform
    from drishti.harness import Harness

    actor = actor_for_platform(sys.platform)
    harness = Harness(url, mode="background", platform="windows", actor=actor, target_app="Notepad")
    await harness.open()
    stop_watching = threading.Event()
    watcher = threading.Thread(target=live.watch, args=(harness, stop_watching), daemon=True)
    watcher.start()

    def typed(_result: Any = None) -> bool:
        text = actor.read_text() if actor is not None else None
        return bool(text) and HERO_LINES[-1] in str(text)

    try:
        frame = base.capture_desktop()
        for _ in range(3):
            await harness.frame(frame, changed_rect=[0, 0, harness.size[0], harness.size[1]])
            await asyncio.sleep(0.3)
        write(plan_file, HERO_PLAN)
        await harness.say(HERO_UTTERANCE)
        await pump_with_go(harness, 120.0, typed)
        # Paint once more and take the shutter now, while the harness is still
        # open: the queue is only in the pill for as long as the first task is
        # the running one, so a capture taken after this returns could miss it.
        live.paint()
        time.sleep(0.05)
        shot = capture(out, "shot-05-hero.png", keep=(getattr(actor, "title", ""), "Drishti"))
        result = harness.result
        return {
            **shot,
            "states": result.states,
            "queue": [str(t.get("title", "")) for t in result.tasks if str(t.get("state")) == "queued"],
            "plans": [list(item.get("steps") or []) for item in result.plans],
            "lines": [str(command.get("line", "")) for command in result.commands],
            "window": getattr(actor, "title", ""),
            "window_text": actor.read_text() if actor is not None else None,
            "typed": typed(),
            "notes": list(getattr(actor, "notes", []) or []),
        }
    finally:
        stop_watching.set()
        watcher.join(timeout=5)
        await harness.close()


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
            await pump_with_go(
                harness,
                60.0,
                lambda res, before=before: len(res.tasks) > before and base.settled(res),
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

    # Evidence only: the pill keeps itself out of every capture path in use, and
    # a frame that is meant to show the product's own interface has to be the
    # one exception. Nothing else sets this.
    os.environ["DRISHTI_PILL_CAPTURABLE"] = "1"
    # The plan on the pill has to be a plan the engine really showed and the
    # client really answered, so the preview is on for this run and pump_with_go
    # answers it. A pill whose steps were drawn in would not be a capture.
    os.environ["DRISHTI_PLAN_PREVIEW"] = "1"
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report: list[str] = []
    shots: list[dict[str, Any]] = []
    plan_file = write(out / "plan.txt", TYPING_PLAN)
    screen = base.capture_desktop(size=None)
    from PIL import Image

    screen_width, screen_height = Image.open(io.BytesIO(screen)).size
    from drishti.pill.theme import PillTheme

    theme = PillTheme()
    report.append(display_scale(theme.px_width))
    report.append(
        f"desktop: {screen_width}x{screen_height}; the pill is {theme.px_width}px wide at 100% scale "
        f"({100 * theme.px_width / screen_width:.1f}% of the frame's width), "
        f"{theme.plan_height(len(HERO_PLAN.strip().splitlines()), queued=2)}px tall in the plan with a queue "
        f"({100 * theme.plan_height(len(HERO_PLAN.strip().splitlines()), queued=2) / screen_height:.1f}% of its height)"
    )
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
                **capture(out, "shot-01-notepad-typing.png", keep=(typed["window"], "Drishti")),
                "ran": "open Notepad, type a real line",
                "window": typed["window"],
            }
        )
        typed_shot = shots[-1]
        if not typed["window"] or "release notes" not in str(typed.get("window_text") or ""):
            typed_shot["why"] = (
                f"Notepad does not hold the typed line: window={typed['window']!r} text={typed.get('window_text')!r}"
            )

        # The hero is the frame the page leads with: four lines the product typed,
        # the plan it showed before acting, and two instructions still waiting
        # behind that task. Every one of those three is the product's own state.
        hero_run = asyncio.run(hero(url, plan_file, out, live))
        report.append(f"hero: {hero_run}")
        hero_shot = dict(hero_run)
        plan_steps = hero_run["plans"][0] if hero_run["plans"] else []
        hero_shot.update(
            {
                "ran": f"one instruction, split into {len(hero_run['states'])} tasks: {HERO_UTTERANCE!r}",
                "window": hero_run["window"],
                "pill": (
                    f"the engine's own plan ({len(plan_steps)} steps, {theme.max_steps} shown and "
                    f"\"+{max(0, len(plan_steps) - theme.max_steps)} more\" when longer), "
                    f"running {live.feed.running_step()!r}, ticked {len(live.feed.ticked())}, "
                    f"queued behind it {hero_run['queue']}"
                ),
            }
        )
        if not hero_run["typed"]:
            hero_shot["why"] = f"the four typed lines are not all in Notepad: {hero_run['window_text']!r}"
        elif not hero_run["plans"]:
            hero_shot["why"] = "the engine showed no plan, so the pill has none to show"
        elif len(hero_run["queue"]) < 2:
            hero_shot["why"] = f"nothing was queued behind the task: {hero_run['states']}"
        shots.append(hero_shot)

        searched = asyncio.run(drive(url, plan_file, (f"open chrome {SEARCH_URL}",), "chrome", out, live))
        report.append(f"searching: {searched}")
        search_shot = capture(out, "shot-03-search.png", keep=(searched["window"], "Drishti"))
        search_shot.update(
            {
                "ran": f"open chrome {SEARCH_URL}",
                "window": searched["window"],
                "pill": f"running step from the task's own line: {live.feed.running_step()!r}; ticked: {live.feed.ticked()}",
            }
        )
        # A frame of the wrong desktop is worse than no frame: the browser drive
        # must have opened a window and finished, or this picture is not the page.
        if not searched["window"] or "done" not in [state for _, state in searched["states"]]:
            search_shot["why"] = (
                f"the browser drive opened no window or did not finish: {searched['states']} {searched['notes']}"
            )
        shots.append(search_shot)

        failed = asyncio.run(drive(url, plan_file, ("open nosuchapp.exe",), "Notepad", out, live))
        report.append(f"failure: {failed}")
        # The pill's error state, with the reason the run actually failed.
        reason = " ".join(str(item.get("message", "")) for item in failed["errors"]).strip()
        live.feed.failed(reason or "the run failed")
        live.paint()
        time.sleep(0.5)
        error_shot = capture(out, "shot-04-pill-error.png", keep=(failed["window"], "Drishti"))
        error_shot.update(
            {
                "ran": "open nosuchapp.exe, which is not on this machine: the failure is real, and the pill shows that failure's own words",
                "window": failed["window"],
            }
        )
        if not failed["errors"]:
            error_shot["why"] = "the run did not fail, so there is no error state to show"
        shots.append(error_shot)
    finally:
        live.close()

    stop(brain, brain_log)
    shots.append(element_tree_console(out))

    # No shot-02: it was the same desktop as the hero, and two names for one
    # picture is how a page ends up claiming four states it does not have.

    # No listening frame: its waveform would have to be drawn, because a runner
    # has no microphone. A drawn waveform on a page that shows real captures is
    # the one thing this run must not produce, so it is not produced at all. That
    # frame is recorded on a real laptop with a real microphone, or not shown.

    lines = ["# page frames", ""]
    for shot in shots:
        lines.append(f"- {shot.get('file')}: {shot.get('bytes', 0)} bytes, saved={shot.get('saved')}")
        for key in ("ran", "window", "pill", "real", "why", "exit"):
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
    why = [f"{shot['file']}: {shot['why']}" for shot in shots if shot.get("why")]
    if why:
        print("FAIL: frames that are not the picture they claim to be:")
        for line in why:
            print(f"  {line}")
        ok = False
    # Two names for one picture is how a page claims four states and shows one.
    hashes = {
        shot["file"]: hashlib.sha256((out / shot["file"]).read_bytes()).hexdigest()
        for shot in shots
        if (out / shot["file"]).exists()
    }
    seen: dict[str, str] = {}
    for name, digest in hashes.items():
        if digest in seen:
            print(f"FAIL: {name} is the same picture as {seen[digest]}")
            ok = False
        else:
            seen[digest] = name
    if live.window is None:
        print(f"FAIL: the pill never opened on this machine: {live.notes}")
        ok = False
    elif live.notes:
        print(f"FAIL: the pill could not paint: {live.notes}")
        ok = False
        ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
