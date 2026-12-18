#!/usr/bin/env python3
"""What actually works on this Mac, measured, with the permissions named.

Run it on a Mac:

    python scripts/ci/macos_desktop_check.py

It answers five questions and prints one line each, so the answer is readable by a
person as well as by a job:

1. do the frameworks the macOS code imports load here?
2. does Quartz enumerate this machine's displays?
3. which of the three grants (Screen Recording, Accessibility, Post events) does this
   process have?
4. does the real pyobjc binding accept the calls our backend makes - a mouse event and
   a unicode key event, built exactly the way `act/macos.py` builds them?
5. can the whole chain run: read the tree as named controls, press one by name, type a
   line, read the line back?

Question 5 needs the Accessibility grant, and a headless runner cannot give it: the
grant is a person clicking a checkbox in System Settings. So on a machine without it
the script does not pretend - it prints `COULD NOT PROVE` with the pane to open, and it
still proves the part that does not need the grant (questions 1-4, and that the product
refuses in words instead of posting into nothing).

Exit codes: 0 everything this machine could prove was proved; 2 a claim this script
made was false; 3 the real binding rejected a call our code makes, which is a bug on
every Mac and is printed with the exception.
"""

from __future__ import annotations

import os
import sys

FAILED: list[str] = []
COULD_NOT_PROVE: list[str] = []


def say(section: str, verdict: str, detail: str = "") -> None:
    line = f"{section:<22} {verdict}"
    print(f"{line:<34} {detail}".rstrip(), flush=True)


def cannot(section: str, why: str) -> None:
    COULD_NOT_PROVE.append(f"{section}: {why}")
    say(section, "COULD NOT PROVE", why)


def wrong(section: str, why: str) -> None:
    FAILED.append(f"{section}: {why}")
    say(section, "FALSE", why)


def frameworks() -> None:
    try:
        import ApplicationServices  # noqa: F401
        import Quartz  # noqa: F401
        import ScreenCaptureKit  # noqa: F401
    except Exception as exc:
        wrong("frameworks", f"{type(exc).__name__}: {exc}")
        return
    say("frameworks", "ok", "Quartz, ApplicationServices and ScreenCaptureKit import")


def displays() -> None:
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))
    from drishti.capture.displays import cursor_position, list_displays

    try:
        found = list_displays()
    except Exception as exc:
        wrong("displays", f"{type(exc).__name__}: {exc}")
        return
    if not found:
        wrong("displays", "Quartz reported no active display")
        return
    x, y = cursor_position()
    first = found[0]
    say(
        "displays",
        "ok",
        f"{len(found)} display(s), main {first.width_pt:.0f}x{first.height_pt:.0f} @{first.scale:g}x, cursor at ({x:.0f}, {y:.0f})",
    )


def permissions() -> dict[str, bool]:
    import Quartz as Q

    from drishti.act import ax

    grants = {
        "screen recording": bool(Q.CGPreflightScreenCaptureAccess()),
        "accessibility": ax.is_trusted(),
        "post events": bool(Q.CGPreflightPostEventAccess()),
    }
    for name, granted in grants.items():
        if granted:
            say(f"permission: {name}", "granted", "")
        else:
            cannot(f"permission: {name}", "not granted to this process (a person grants it in System Settings)")
    return grants


def capture(grants: dict[str, bool]) -> None:
    """A frame off the screen, if Screen Recording is granted."""
    if not grants["screen recording"]:
        cannot("capture", "needs the Screen Recording grant")
        return
    from drishti.capture.backends import make_backend
    from drishti.capture.displays import pick_display

    try:
        backend = make_backend("auto")
        display = pick_display()
        frame = backend.grab(display, 640)
    except Exception as exc:
        wrong("capture", f"{type(exc).__name__}: {exc}")
        return
    say("capture", "ok", f"{backend.name}: {frame.width}x{frame.height} px from display {display.display_id}")


def events() -> None:
    """The real bindings, called the way the backend calls them.

    This is the part a fake cannot check and a runner can: `CGEventKeyboardSetUnicodeString`
    takes a count and a string, and pyobjc rejects a wrong shape with ArgumentError. If
    that call is wrong, typing is broken on every Mac, so it is worth proving here.
    """
    import Quartz as Q

    from drishti.act.macos import MOUSE_MOVED, SIGNATURE

    try:
        mouse = Q.CGEventCreateMouseEvent(None, MOUSE_MOVED, (120.0, 90.0), 0)
        if mouse is None:
            wrong("events", "CGEventCreateMouseEvent returned None")
            return
        Q.CGEventSetIntegerValueField(mouse, Q.kCGEventSourceUserData, SIGNATURE)
        where = Q.CGEventGetLocation(mouse)
        if (round(where.x), round(where.y)) != (120, 90):
            wrong("events", f"a mouse event built at (120, 90) reads back as ({where.x}, {where.y})")
            return
        if Q.CGEventGetIntegerValueField(mouse, Q.kCGEventSourceUserData) != SIGNATURE:
            wrong("events", "the signature field did not survive being set on the event")
            return
    except Exception as exc:
        wrong("events", f"mouse: {type(exc).__name__}: {exc}")
        return

    try:
        typed = "hello"
        event = Q.CGEventCreateKeyboardEvent(None, 0, True)
        if event is None:
            wrong("events", "CGEventCreateKeyboardEvent returned None")
            return
        Q.CGEventKeyboardSetUnicodeString(event, len(typed), typed)
        Q.CGEventSetIntegerValueField(event, Q.kCGEventSourceUserData, SIGNATURE)
    except Exception as exc:
        wrong("events", f"unicode typing: {type(exc).__name__}: {exc}")
        return
    say("events", "ok", "a mouse event and a unicode key event are accepted by the real bindings")


def tree(grants: dict[str, bool]) -> None:
    """The reader's dispatch, the actor's dispatch, and - only with the grant - a tree."""
    from drishti.act.backend import live_backend
    from drishti.client.dispatch import desktop_actor
    from drishti.structure.reader import make_reader, read_elements

    reader = make_reader("darwin")
    say("reader dispatch", "ok", f"darwin answers {type(reader).__name__}")
    actor = desktop_actor("darwin")
    granted = grants["accessibility"] and grants["post events"]
    if granted:
        if actor is None:
            wrong("the actor", "the grants are there and the dispatch still handed out no actor")
        else:
            say("the actor", "ok", f"{type(actor).__name__} can drive this desktop")
    elif actor is None:
        say("the actor", "refused", "no grant, so the client runs dry-run instead of posting into nothing")
    else:
        wrong("the actor", "an actor was handed out on a machine where macOS drops posted events")
    if not grants["accessibility"]:
        # The two claims that matter without the grant: the tree read fails soft, and a
        # live backend refuses in words rather than posting events macOS will drop.
        if read_elements():
            wrong("tree", "an untrusted process read elements; the grant is not what gates it")
        else:
            say("tree", "refused", "no Accessibility grant, so the tree reads as empty rather than invented")
        try:
            live_backend()
        except RuntimeError as exc:
            if "Accessibility" in str(exc):
                say("live input", "refused", "names the pane to open instead of posting into nothing")
            else:
                wrong("live input", f"refused with the wrong sentence: {exc}")
        else:
            wrong("live input", "a backend was handed out on a machine where events are dropped")
        return
    say("tree", "ok", f"{len(read_elements())} elements in the focused window")


def real_task() -> None:
    """The client's own path: open a document, type a line, read the line back.

    This goes through `actor_mac` rather than through the backend directly, so what is
    proved is the path the client drives with - `open` for the launch, Quartz for the
    window, CGEvent for the keys, AX for the read-back - and the acknowledgement it
    prints is the one a person would see.
    """
    from drishti.actor import WindowsRefused
    from drishti.client.dispatch import desktop_actor
    from drishti.structure import ax_mac

    actor = desktop_actor("darwin")
    if actor is None:
        wrong("the real task", "the grants are there and there is still no actor")
        return
    document = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".macos-check.txt"))
    with open(document, "w", encoding="utf-8") as handle:
        handle.write("")
    try:
        opened = actor.run({"line": f"open {document}"})
        say("the real task", "opened", str(opened.get("window") or "a window"))
        elements = ax_mac.elements()
        say("the real task", "tree", f"{len(elements)} elements: {[(e['role'], e['name']) for e in elements][:6]}")
        line = "hello from macos"
        done = actor.run({"line": f"type {line}"})
    except WindowsRefused as exc:
        wrong("the real task", f"refused: {exc}")
        return
    finally:
        if os.path.exists(document):
            os.remove(document)
    shown = str(done.get("text") or "")
    if line in shown:
        say("the real task", "ok", f"{done.get('did')}, and the field shows {shown!r}")
    else:
        wrong("the real task", f"typed {line!r} and the field shows {shown!r}")


def main() -> int:
    if sys.platform != "darwin":
        print(f"this is {sys.platform}, not macOS: nothing here applies", flush=True)
        return 2
    print(f"macOS desktop check on {os.uname().machine}, python {sys.version.split()[0]}\n", flush=True)
    frameworks()
    displays()
    grants = permissions()
    capture(grants)
    events()
    tree(grants)
    if grants["accessibility"] and grants["post events"]:
        real_task()
    else:
        cannot("the real task", "needs Accessibility and Post events granted to this process")
    print("", flush=True)
    if FAILED:
        print(f"{len(FAILED)} claim(s) were false:", flush=True)
        for line in FAILED:
            print(f"  - {line}", flush=True)
        return 2
    if COULD_NOT_PROVE:
        print(f"{len(COULD_NOT_PROVE)} thing(s) this machine could not prove:", flush=True)
        for line in COULD_NOT_PROVE:
            print(f"  - {line}", flush=True)
    print("everything this machine could prove, was proved", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
