"""`drishti-client`: the thing a person double-clicks.

One window, one brain on loopback, no terminal. This module is the entry point the
packaged exe runs, so it is deliberately small: parse the few arguments the product
needs, then hand over to `Client`.

`--self-test` is for the build, not for the product: it connects to a brain that is
already listening, waits for the session to be created, and exits with a status. A
packaged binary that starts, talks to a real brain and exits cleanly is the most a
CI runner can honestly prove about an exe - it does not prove the window is pretty
on a laptop, and nothing here claims that.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Any, Sequence

DEFAULT_URL = "ws://127.0.0.1:8765/v1/session"


def parse(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """The product's arguments, and nothing an installer would have to explain."""
    parser = argparse.ArgumentParser(prog="drishti-client", description="the Drishti client")
    parser.add_argument("--url", default=DEFAULT_URL, help="the brain to talk to")
    # A plain run does the real thing. The default was dry-run, so a person who
    # downloaded the zip, unzipped it and ran the exe got a program that planned every
    # instruction, sent nothing, and said nothing about pretending - the same shape as
    # a stop reason that claimed the screen was unreadable. Planning is now something
    # you ask for by name: --mode dry-run.
    parser.add_argument("--mode", default="background", choices=("dry-run", "background", "drive", "guide"))
    parser.add_argument("--utterance", default="", help="say this instead of waiting for the microphone")
    parser.add_argument("--frames", default="", help="a picture to send as the screen, for a box with no capture")
    parser.add_argument("--seconds", type=float, default=30.0, help="how long to stay open")
    parser.add_argument("--self-test", action="store_true", help="connect, confirm the session, exit 0")
    parser.add_argument(
        "--licence",
        action="store_true",
        help="print the licence and the upstream notices bundled in this build, exit 0",
    )
    parser.add_argument("--log", default="", help="write what the client says to this file as well")
    parser.add_argument(
        "--check-instruction",
        default="",
        metavar="TEXT",
        help="submit TEXT over the session, print the transcript, the element count and any "
        "click, and exit non-zero if any of them is missing (7 no transcript, 8 no elements, "
        "9 a click that did not land)",
    )
    parser.add_argument(
        "--ink-check",
        action="store_true",
        help="draw one box on the real screen (capture exclusion off), print where it went, "
        "and exit 0; the check that runs it photographs the desktop",
    )
    parser.add_argument(
        "--click-table",
        action="store_true",
        help="print every element the reader can see (number, role, title) and exit 0",
    )
    parser.add_argument(
        "--click-name",
        default="",
        metavar="TEXT",
        help="read the window in front, click the control whose title is TEXT, and print the "
        "count searched, the element it matched and where the pointer went; exit 10 when no "
        "control carries that name",
    )
    parser.add_argument(
        "--no-spawn",
        action="store_true",
        help="never start a brain, even when one ships beside this program",
    )
    parser.add_argument(
        "--target-app",
        default="",
        help="limit capture and input to this app, the way background mode requires",
    )
    return parser.parse_args(argv)


def build_dispatcher(mode: str) -> Any:
    """The dispatcher this machine can carry lines out with.

    `desktop_actor` is the one function that answers "can this client drive?", the
    same one the `client` subcommand asks. Without an actor the client offers
    dry-run only and open() refuses a drive session, which is what the packaged exe
    did on every run it ever made: it built Dispatcher(mode=...) with no actor.
    """
    from drishti.client.dispatch import Dispatcher, desktop_actor
    from drishti.client.paint import Ink

    # The drawing layer is not part of "can this client drive?": Guide has to paint on a
    # screen whether or not the machine can be clicked. It refuses by itself, in a
    # sentence, when the window cannot be opened.
    return Dispatcher(actor=desktop_actor(), mode=mode, drawings=Ink())


def self_test(args: argparse.Namespace) -> int:
    """Connect, confirm the brain answered with a session, and close. Exit 0 or 1."""
    # Absolute, not relative: PyInstaller runs this file as __main__ with no
    # parent package, so a relative import here died with "attempted relative
    # import with no known parent package" at the packaged exe's line 38, and
    # the self-test never reached the network.
    from drishti.client.app import Client

    client = Client(
        args.url,
        mode=args.mode,
        platform="windows",
        seconds=min(args.seconds, 20.0),
        dispatcher=build_dispatcher(args.mode),
    )
    try:
        asyncio.run(client.open())
    except Exception as exc:  # a brain that is not there is the failure this checks for
        print(f"self-test failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            asyncio.run(client.close())
        except Exception:
            pass
    print(f"self-test ok: {client.report.session.get('brain', 'a brain')} answered")
    return 0


def ink_check() -> int:
    """Draw one box on the real screen and say where it went.

    The proof that the drawing layer works is a picture of ink over a real window, and a
    picture cannot be taken of a window excluded from capture. So this opens the ink
    window with exclusion off, draws a box at known screen pixels, prints the rectangle
    it drew, and leaves the ink up for a moment: the check that runs it photographs the
    desktop and looks for ink there.
    """
    from drishti.client import paint, trouble

    # Say something before anything that can fail: the run that first tried this
    # wrote an empty log and a fast exit, which says nothing about why.
    print("ink-check: starting", flush=True)
    try:
        from drishti.client import dpi

        screen = dpi.desktop()
        print(f"ink-check: the desktop is {screen.width}x{screen.height} at ({screen.x},{screen.y})", flush=True)
    except Exception as exc:
        print(f"ink-check: the desktop could not be measured ({type(exc).__name__}: {exc})", flush=True)
    try:
        window = paint.InkWindow(exclude_from_capture=False)
        opened = window.open()
    except Exception as exc:
        import traceback

        print(f"ink-check: the ink window raised ({type(exc).__name__}: {exc})", flush=True)
        print(traceback.format_exc(), flush=True)
        print("check: fail, the ink window could not be made", flush=True)
        return trouble.EXIT_OTHER
    if not opened:
        print("ink-check: the ink window could not be opened on this machine", flush=True)
        print("check: fail, no ink window", flush=True)
        return trouble.EXIT_OTHER
    x, y, width, height = window.desktop()
    box = (max(x + 200, x), max(y + 200, y), min(400, width - 400), min(200, height - 400))
    line = f'box {box[0]} {box[1]} {box[2]} {box[3]} "ink check"'
    layer = paint.Ink(window, frame=(width, height))
    try:
        done = layer.draw(line)
    except Exception as exc:
        print(f"ink-check: the ink layer refused ({type(exc).__name__}: {exc})", flush=True)
        print("check: fail, the ink layer refused", flush=True)
        return trouble.EXIT_OTHER
    print(f"ink-check: desktop at ({x},{y}) {width}x{height}", flush=True)
    print(f"ink-check: drew {done['drawn']} at ({box[0]},{box[1]}) {box[2]}x{box[3]}", flush=True)
    print(f"ink-check: box edges x={box[0]}..{box[0] + box[2]} y={box[1]}..{box[1] + box[3]}", flush=True)
    print("check: pass, ink is on the screen", flush=True)
    # The ink lives in this process's window, so it dies when the process does. Hold it up
    # while the check that launched us photographs the desktop.
    import time

    hold = float(os.environ.get("DRISHTI_INK_HOLD", "25"))
    print(f"ink-check: holding the ink for {hold:.0f}s while it is photographed", flush=True)
    time.sleep(hold)
    return trouble.EXIT_OK


def click_table() -> int:
    """Every element the reader can see, with its number, role and title.

    A click that matches the button proves nothing about the tie-break unless the label
    carrying the same name is in the table too. This prints the table so a check can say
    whether the tie was exercised or never happened on that control set.
    """
    from drishti.client import trouble

    try:
        from drishti.structure.uia_win import read_elements

        elements = read_elements()
    except Exception as exc:
        print(f"click-table: the reader could not run ({type(exc).__name__}: {exc})", flush=True)
        return trouble.EXIT_OTHER
    print(f"click-table: {len(elements)} elements", flush=True)
    for position, element in enumerate(elements, start=1):
        print(f"click-table: #{position} role={element.role} title={element.label()!r}", flush=True)
    return trouble.EXIT_OK


def click_by_name(args: argparse.Namespace) -> int:
    """Click the control a person named, and print what it hit.

    This is the product's central claim carried out on a real window: read the tree
    once, find the control by its name, click its centre, and say afterwards which
    element that was. A name that matches nothing exits 10 with the count and the
    nearest titles, because a click that cannot say what it hit is not evidence.
    """
    from drishti.client import byname, trouble, win_input

    name = args.click_name
    try:
        from drishti.structure.uia_win import read_elements

        elements = read_elements()
    except Exception as exc:  # no reader, no Windows: say which, do not invent
        print(f"click-name: the reader could not run ({type(exc).__name__}: {exc})", flush=True)
        return trouble.EXIT_OTHER
    found = byname.find(elements, name)
    print(f"click-name: searched {found.total} elements for {name!r}", flush=True)
    element = found.element
    rect = element.rect if element is not None else None
    if element is None or rect is None:
        print(f"click-name: no element matched {name!r}", flush=True)
        for alt in found.alternatives:
            print(f"click-name: nearest by name: {alt}", flush=True)
        print(f"check: fail, no element matched {name!r}", flush=True)
        return trouble.EXIT_NO_MATCH
    x, y = rect.x + rect.width // 2, rect.y + rect.height // 2
    print(
        f"click-name: matched #{found.index} of {found.total} for {name!r}: "
        f"role={element.role} title={element.label()!r} at ({x},{y}) screen pixels "
        f"({found.matches} element(s) carried the name)",
        flush=True,
    )
    if not element.enabled:
        print(f"check: fail, {element.label()!r} is disabled, so nothing was clicked", flush=True)
        return trouble.EXIT_CLICK_MISSED
    from drishti.client import dpi

    # Where the pointer is before the click, so the trace shows it moved to the
    # coordinates printed above rather than merely reporting them.
    try:
        before = win_input.pointer()
    except Exception:
        before = None
    print(f"click-name: pointer before {before}", flush=True)
    try:
        screen = dpi.desktop()
        win_input.click(x, y, (screen.x, screen.y, screen.width, screen.height))
    except Exception as exc:
        print(f"click-name: the click could not be sent ({type(exc).__name__}: {exc})", flush=True)
        return trouble.EXIT_OTHER
    at = win_input.pointer()
    print(f"click-name: pointer at {at} after the click", flush=True)
    if at is None or abs(at[0] - x) > 8 or abs(at[1] - y) > 8:
        print(f"check: fail, aimed at ({x},{y}) for {element.label()!r} and the pointer was at {at}", flush=True)
        return trouble.EXIT_CLICK_MISSED
    print(f"check: pass, the click landed on {element.label()!r} ({element.role})", flush=True)
    return trouble.EXIT_OK


def check_instruction(args: argparse.Namespace) -> int:
    """Submit one instruction over the session, print what came back, and judge it.

    This exists because every green check we had proved a handshake and nothing more:
    no instruction had ever gone from the packaged client into a brain and come back.
    It submits the instruction the way a person does (`input.text.append`), waits for
    the task to settle, and prints the three things that can be checked rather than
    inferred: the transcript the brain returned, the element count it read, and - in a
    mode that acts - where a click aimed and where the pointer was afterwards.

    The exit code names the failure, so a workflow step can say which one it was:
    0 everything came back, 7 no transcript, 8 no element count (or zero), 9 a click
    that did not land where the line aimed.
    """
    from drishti.client import trouble
    from drishti.client.app import Client

    client = Client(
        args.url,
        mode=args.mode,
        dispatcher=build_dispatcher(args.mode),
        platform="windows",
        seconds=args.seconds,
        utterance=args.check_instruction,
        exit_when_done=True,
        target_app=args.target_app,
    )
    client.arm_deadline()
    try:
        report = asyncio.run(client.run())
    except trouble.BrainTrouble as exc:
        trouble.say(exc.sentence)
        return exc.status
    except Exception as exc:
        trouble.say(f"the check could not run: {type(exc).__name__}: {exc}")
        return trouble.EXIT_OTHER

    transcript = " | ".join(report.said) if report.said else "(none)"
    print(f"transcript: {transcript}", flush=True)
    if report.elements is None:
        print("elements: unknown (the brain reported no count on this session)", flush=True)
    else:
        print(f"elements: {report.elements}", flush=True)
    if report.clicks:
        for click in report.clicks:
            print(f"click: aimed={click['aimed']} landed={click['landed']} ok={click['ok']}", flush=True)
    else:
        print("click: none", flush=True)

    if not report.said:
        print("check: fail, the brain returned no transcript", flush=True)
        return trouble.EXIT_NO_TRANSCRIPT
    if not report.elements:
        print("check: fail, the brain reported no elements for the turn", flush=True)
        return trouble.EXIT_NO_ELEMENTS
    for click in report.clicks:
        aimed, landed = click["aimed"], click["landed"]
        if landed is None or abs(landed[0] - aimed[0]) > 8 or abs(landed[1] - aimed[1]) > 8:
            # The client is handed frame coordinates and the screen may be smaller than
            # the frame, so a landing is judged against the aim within a few pixels; a
            # pointer that never moved is the failure this catches.
            print(f"check: fail, the click aimed at {aimed} and the pointer was at {landed}", flush=True)
            return trouble.EXIT_CLICK_MISSED
    print("check: pass", flush=True)
    return trouble.EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    args = parse(argv)
    if args.log:
        # A windowed build has no stdout: sys.stdout is None, so every print is a
        # no-op and the client says nothing anywhere. A file is the only place a
        # packaged run can be read from, and a run nobody can read is a run that
        # cannot be checked.
        handle = open(args.log, "a", encoding="utf-8", buffering=1)
        sys.stdout = handle
        sys.stderr = handle
    if getattr(args, "licence", False):
        from drishti.client import notices

        return notices.show()
    if args.self_test:
        return self_test(args)
    if getattr(args, "ink_check", False):
        return ink_check()
    if getattr(args, "click_table", False):
        return click_table()
    if getattr(args, "click_name", ""):
        return click_by_name(args)
    if args.check_instruction:
        return check_instruction(args)
    from drishti.client import brainhost, firstrun, trouble
    from drishti.client.app import Client

    hosted: brainhost.HostedBrain | None = None
    if not args.no_spawn:
        try:
            # Only when nothing answers on loopback and a brain shipped beside this
            # program: the step this removes is "start a brain in a terminal first",
            # and it removes no other caveat.
            hosted = brainhost.start_if_needed(
                args.url, log=Path(args.log) if args.log else None
            )
        except (OSError, RuntimeError, TimeoutError) as exc:
            trouble.say(trouble.failed_to_start(args.url, str(exc), args.log).sentence)
            return trouble.EXIT_NO_BRAIN

    client = Client(
        args.url,
        mode=args.mode,
        dispatcher=build_dispatcher(args.mode),
        platform="windows",
        seconds=args.seconds,
        utterance=args.utterance,
        frames=args.frames or None,
        target_app=args.target_app,
    )
    # Armed before run() and before anything else that can raise: a windowed build
    # that dies on an exception shows a dialog and waits for a person, and the
    # process then outlives a deadline that was only ever armed inside run().
    client.arm_deadline()
    try:
        report = asyncio.run(client.run())
    except trouble.BrainTrouble as exc:
        # One sentence a person can act on, and a status a script can read. No type
        # name and no traceback: the person who double-clicked the exe is not reading
        # a stack, and the script only wants the number.
        trouble.say(exc.sentence)
        return exc.status
    except trouble.Refused as exc:
        # A refusal is a sentence, not a crash: no type name, and the status the
        # refusal chose rather than a generic failure.
        trouble.say(exc.sentence)
        return exc.status
    except Exception as exc:
        # A windowed build that dies on an unhandled exception shows a dialog and
        # waits for a person to dismiss it, so the process outlives its own
        # deadline and a check that started it waits two minutes for a program
        # that is already gone. cli.py has always caught this; the packaged entry
        # point did not, and that is what a runner saw at 120 s.
        # No type name: the person reading the box is not reading a stack trace.
        trouble.say(f"the session ended early: {exc}")
        return trouble.EXIT_OTHER
    # The exit code follows how the session ended, not whether one was ever made.
    # A brain that goes away mid-session used to exit 0, because a session had
    # existed: the window was dead and the number said the run was fine. The rule
    # itself lives on the report, so this entry point and `drishti client` answer
    # the same way for the same session.
    finally:
        # Stop what this client started, and nothing else: a brain that was already
        # listening is not ours to kill.
        if hosted is not None:
            hosted.stop()
    if args.mode == "dry-run" and report.session:
        # The first run that actually opens a session says what it is, in the product's
        # own word for the state, and says it once. It is said after the session rather
        # than before the connect so that a failed run says only why it failed, and so
        # that a check reading the output of a failure sees one line and not two.
        firstrun.say_planned_once(trouble.say)
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
