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
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Sequence, cast

# `CoInitializeEx` models, for `sys.coinit_flags`: the single-threaded apartment is what UI
# Automation and the clipboard need, and it is not zero.
COINIT_MULTITHREADED = 0x0
COINIT_APARTMENTTHREADED = 0x2

if TYPE_CHECKING:
    from drishti.client.app import ClientReport

DEFAULT_URL = "ws://127.0.0.1:8765/v1/session"
# How long a run that nobody gave a deadline stays open.
#
# The client is the program a person installed, and its face is a floating icon: it is
# open until they close it, so an installed launch has no deadline at all (`STAY_OPEN`).
# A run from a checkout is a check - a CI step, a script, a test - and a check that never
# ends is a hung job, so that one still ends on its own.
#
# It used to be the other way round for a first run: the page stretched the run to
# thirty minutes, because the page was the reason to stay open. That tied the program's
# lifetime to a page. A fresh install got half an hour and the icon went with it, while
# the same install on its second launch got thirty seconds. The lifetime is the
# client's, not the page's, and a page that wants more time does not get to decide.
DEFAULT_SECONDS = 30.0
STAY_OPEN: float | None = None


def _platform() -> str:
    """The platform this client is running on, named as the protocol names it.

    Every session used to be created as `windows`, which was true while Windows was
    the only desktop the client shipped on. On Linux that made the brain plan ctrl
    shortcuts for a desktop it believed was Windows, and it made a client that could
    drive an X11 desktop say it was somewhere else. The platform is read from the
    machine the client is actually on; a client with no opinion passes nothing and
    the brain answers with its own OS, which is the same answer on one machine.
    """
    from drishti.platforms import local_platform

    return local_platform()


def parse(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """The product's arguments, and nothing an installer would have to explain."""
    parser = argparse.ArgumentParser(prog="drishti-client", description="the Drishti client")
    parser.add_argument("--url", default=DEFAULT_URL, help="the brain to talk to")
    # A plain run does the real thing. The default was dry-run, so a person who
    # downloaded the zip, unzipped it and ran the exe got a program that planned every
    # instruction, sent nothing, and said nothing about pretending - the same shape as
    # a stop reason that claimed the screen was unreadable. Planning is now something
    # you ask for by name: --mode dry-run.
    # None, not "background": a mode named on the command line is the person's
    # choice, and no mode at all is a double-click. `mode_for` decides the second
    # one, and keeping the two apart is the whole rule.
    parser.add_argument("--mode", default=None, choices=("dry-run", "background", "drive", "guide"))
    parser.add_argument("--utterance", default="", help="say this instead of waiting for the microphone")
    parser.add_argument(
        "--then",
        action="append",
        default=[],
        metavar="TEXT",
        help="say TEXT after the task the previous sentence started has ended (repeatable): the sentences "
        "are one conversation, so a follow-up is planned with what was said before it",
    )
    parser.add_argument("--frames", default="", help="a picture to send as the screen, for a box with no capture")
    parser.add_argument("--seconds", type=float, default=None, help="how long to stay open")
    parser.add_argument(
        "--unattended", action="store_true", help="do not show prompts; refuse actions that still require an answer"
    )
    # The first run shows a page, and the page is the reason to stay open. Recorded
    # separately so an explicit --seconds is never stretched by the setup.
    parser.add_argument("--setup", action="store_true", help="show the first-run page even if it has been seen")
    parser.add_argument("--no-setup", action="store_true", help="never show the first-run page")
    parser.add_argument("--check-audio-runtime", action="store_true", help="load microphone support without recording")
    parser.add_argument("--self-test", action="store_true", help="connect, confirm the session, exit 0")
    parser.add_argument(
        "--allow-injected-chord",
        action="store_true",
        help="accept a chord that arrived injected (Remote Desktop, a remapping tool); "
        "any program on this machine could then open the microphone",
    )
    parser.add_argument(
        "--autostart",
        choices=("on", "off", "status"),
        help="start Drishti when you sign in: turn it on, off, or say which it is, then exit",
    )
    parser.add_argument(
        "--licence",
        action="store_true",
        help="print the licence and the upstream notices bundled in this build, exit 0",
    )
    parser.add_argument(
        "--log",
        default="",
        help="write what the client says to this file as well (default: the per-machine log; empty disables)",
    )
    parser.add_argument(
        "--check-instruction",
        default="",
        metavar="TEXT",
        help="submit TEXT over the session, print the transcript, the element count and any "
        "click, and exit non-zero if any of them is missing (7 no transcript, 8 no elements, "
        "9 a click that did not land)",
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
        "--require",
        action="append",
        default=[],
        metavar="VERB",
        help="a line the instruction asked for and the run must carry out (repeatable, e.g. type); "
        "the check exits 10 when no such line was carried",
    )
    # The practice canvas, on its own. It exists because the first thing a person meets
    # should not be five steps and a model key: this opens a page whose three lessons need
    # no key, no network and no permission, and it runs no session at all.
    parser.add_argument(
        "--practice",
        action="store_true",
        help="open the practice canvas (no model, no network, no permission) and wait for it to be finished",
    )
    parser.add_argument(
        "--practice-json",
        action="store_true",
        help="print the practice record as JSON when it ends, for a script or a runner",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="print the page's address instead of opening a browser",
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
    args = parser.parse_args(argv)
    args.mode_given = args.mode is not None
    args.mode = args.mode or "background"
    # `--seconds` is the only thing that sets a deadline, and it stays None when nobody
    # said: `lifetime` decides what that means, because the answer depends on whether
    # this is the installed program or a checkout.
    args.seconds_default = args.seconds is None
    return args


def lifetime(args: argparse.Namespace, *, installed: bool) -> float | None:
    """How long this launch stays open, and the one rule that decides it.

    A deadline somebody gave is theirs and is kept, whatever this is. With none given,
    the program a person installed stays open until they close it, and a run from a
    checkout ends on its own so a check cannot hang. Nothing here looks at the first-run
    page: a page that is open when the client ends is a page that ends with it, and a
    client kept alive for a page is a client that dies on a timer while the person is
    still using the icon.
    """
    if args.seconds is not None:
        return float(args.seconds)
    return STAY_OPEN if installed else DEFAULT_SECONDS


def mode_for(args: argparse.Namespace, *, can_drive: bool) -> str:
    """The mode this launch runs in, and the one rule that decides it.

    A mode named on the command line is the person's choice and is kept, including
    `--mode background` with no app: `Client.open` refuses that pair in words, and
    that refusal is correct, because the person named background by name. Naming an
    app is the same kind of choice, since background is what naming an app means.

    Nothing named at all means somebody double-clicked this program: the Start menu
    entry, the desktop shortcut, the installer's last page, the zip's exe. None of
    those can answer a sentence about `--target-app`, and an error box is not a
    first run. A double-click therefore comes up in the mode that does something on
    its own: drive, which acts on the screen in front of the person while they
    watch, or dry-run on a machine that cannot be driven at all.
    """
    if args.mode_given or args.target_app:
        return str(args.mode)
    return "drive" if can_drive else "dry-run"


def _say_how_it_opens(mode: str) -> None:
    """One line when the mode came from a double-click rather than from a person."""
    if mode == "drive":
        sentence = (
            "no mode and no app were named, so this is a double-click: running in drive, "
            "which acts on the screen in front of you while you watch"
        )
    else:
        sentence = (
            "no mode and no app were named, so this is a double-click: running in dry-run, "
            "which shows what it would do without touching anything"
        )
    if sys.stdout is not None:
        print(sentence, flush=True)


def build_dispatcher(mode: str, target_app: str = "") -> Any:
    """The dispatcher this machine can carry lines out with.

    `desktop_actor` is the one function that answers "can this client drive?", the
    same one the `client` subcommand asks. Without an actor the client offers
    dry-run only and open() refuses a drive session, which is what the packaged exe
    did on every run it ever made: it built Dispatcher(mode=...) with no actor.
    """
    from drishti.client.dispatch import Dispatcher, desktop_actor

    # The client carries element lines out itself: it presses the control at the centre
    # of the box the brain re-read, so the prompt's preferred lane is one it can run.
    return Dispatcher(actor=desktop_actor(), mode=mode, supports_elements=True, target_app=target_app)


def _say_through(box: dict[str, Any], text: str) -> tuple[bool, str]:
    """Send one instruction over the session the page belongs to.

    The page is served from a thread and the session lives on the event loop, so
    this is the one crossing between them. A session that is not open yet answers
    with a sentence instead of dropping the words, because the person who typed
    them is watching the page and silence reads as a button that does nothing.
    """
    client = box.get("client")
    loop = box.get("loop")
    if client is None or loop is None:
        return (False, "the session is not open yet; try again in a moment")
    try:
        asyncio.run_coroutine_threadsafe(client.say(text), loop).result(timeout=10.0)
    except Exception as exc:
        from drishti.client import applog

        applog.write(f"setup: the session did not take the request ({type(exc).__name__})")
        return (False, "Drishti couldn't send the task. Wait a moment, then try again.")
    return (True, "")


def _task_from_setup(box: dict[str, Any], action: str, task_id: int) -> tuple[bool, str]:
    """Send one task-list press over the session the page belongs to.

    Same crossing as `_say_through`: the page is served from a thread, the session lives
    on the event loop. A press with no session answers with a sentence, because a button
    that does nothing and says nothing is the complaint this page exists to avoid.
    """
    client = box.get("client")
    loop = box.get("loop")
    if client is None or loop is None:
        return (False, "the session is not open yet; try again in a moment")
    try:
        asyncio.run_coroutine_threadsafe(client.task_action(action, task_id), loop).result(timeout=10.0)
    except Exception as exc:
        from drishti.client import applog

        applog.write(f"setup: the session did not take the task press ({type(exc).__name__})")
        return (False, "Drishti couldn't send that to the session. Wait a moment, then try again.")
    return (True, "")


def _quit_from_setup(box: dict[str, Any]) -> bool:
    """The panel's Quit. A session ends it when there is one, and a launch that never got
    a session ends the wait that is holding the page open - so a client that cannot work
    can still be closed from the panel rather than from Task Manager."""
    client = box.get("client")
    if client is not None:
        client.request_quit()
        return True
    quit_now = box.get("quit")
    if quit_now is None:
        return False
    return bool(quit_now())


def _answer_consent(box: dict[str, Any], approved: bool, consent_id: str) -> dict[str, Any]:
    """Carry the page's answer to the screen question over to the session.

    The same crossing as `_say_through`, and the same rule: a page whose session is
    not open yet says so rather than looking as if the answer went somewhere.
    """
    client = box.get("client")
    loop = box.get("loop")
    if client is None or loop is None:
        return {"answered": False, "error": "the session is not open yet"}
    try:
        answer: object = asyncio.run_coroutine_threadsafe(
            client.answer_consent(approved, consent_id=consent_id), loop
        ).result(timeout=10.0)
    except Exception as exc:
        return {"answered": False, "error": f"the session did not take it ({type(exc).__name__}: {exc})"}
    if isinstance(answer, dict):
        return {str(name): value for name, value in answer.items()}
    return {"answered": False, "error": "the session answered with something that is not an answer"}


def _show_consent(setup_page: Any, open_panel: Callable[[], bool]) -> bool:
    """Open the panel on the screen question. Nothing is answered here.

    The question is the disclosure, line by line, and a page is the only surface this
    product has that can show a list. A run with no panel says so out loud; the brain
    has already been told this client cannot show it, and does not look.
    """
    if setup_page is None:
        print("[drishti] the brain asked to look at the screen and this run has no panel to ask in", flush=True)
        return False
    try:
        return open_panel()
    except Exception as exc:  # a panel that cannot open must not take the session with it
        print(f"[drishti] could not open the panel for the screen question ({type(exc).__name__})", flush=True)
        return False


async def _run_with_setup(client: Any, box: dict[str, Any]) -> "ClientReport":
    """Hand the page the loop the session runs on, then run the session."""
    if box:
        box["loop"] = asyncio.get_running_loop()
    return cast("ClientReport", await client.run())


def _is_installed(*, frozen: bool | None = None, under_pytest: bool | None = None) -> bool:
    """Whether this is a person running the program, rather than a test or a check.

    It used to be `sys.frozen` alone, so a source install - `pip install -e .`, which is
    how the documented Windows route and the Linux checkout route both begin - never
    opened the first-run page. That page is the on-ramp: the hotkey, whether a model is
    reachable, and the box for a first task. A packaging detail decided whether a person
    got it, and the answer was no.

    What must still not open a page is a test, so the test run says so itself rather than
    the packaging deciding it. `frozen` and `under_pytest` exist so the rule can be
    tested without freezing anything.
    """
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if frozen:
        return True
    if under_pytest is None:
        under_pytest = "pytest" in sys.modules or bool(os.environ.get("PYTEST_CURRENT_TEST"))
    return not under_pytest


def _hotkey_live(box: dict[str, Any]) -> dict[str, Any]:
    """Whether the chord is installed, and why not, for the page to say out loud.

    Three answers, and the page needs all three to stay honest: a hook that is installed, a
    hook that was tried and refused (with the sentence the client already wrote for it), and
    a launch that has no hook at all - `--unattended` - where the page must say nothing
    rather than claim a chord nobody tried.
    """
    hook = box.get("hotkey")
    if hook is None:
        return {"installed": None, "why": "", "route": "", "live": ""}
    return {
        "installed": bool(getattr(hook, "installed", False)),
        "why": str(getattr(hook, "error", "") or ""),
        # Which way in is installed: the hook, or Windows' own hotkey when the hook was
        # refused. They do not carry the same presets, so the page cannot draw the choice
        # without knowing which one is live.
        "route": str(getattr(hook, "route", "") or ""),
        "live": str(getattr(getattr(hook, "live_hotkey", None), "name", "") or ""),
    }


def _open_setup(args: argparse.Namespace, box: dict[str, Any]) -> Any:
    """Start the first-run page. The caller shows it - in our window, or a tab."""
    from drishti.client import brainhost, practice as practice_mod, setup as first_page

    port = brainhost.address(args.url)
    phones = first_page.Phones(port[1] if port is not None else 8765)
    # The practice canvas is on the first-run page and not only behind `--practice`: the
    # card that needs nothing is the first thing a person should be able to finish, and a
    # mode they have to know about first is a mode most of them will never meet.
    canvas = practice_mod.Practice()
    box["practice"] = canvas
    page = first_page.SetupServer(
        phones=phones,
        mode=args.mode,
        say=lambda text: _say_through(box, text),
        task=lambda: first_page.task_state(getattr(box.get("client"), "report", None)),
        quit_client=lambda: _quit_from_setup(box),
        task_action=lambda action, task_id: _task_from_setup(box, action, task_id),
        speech_exe=brainhost.beside_client(),
        practice=canvas,
        consent=lambda: (
            box["client"].consent_state() if box.get("client") else {"needed": False, "lines": [], "consent_id": ""}
        ),
        answer_consent=lambda approved, key: _answer_consent(box, approved, key),
        # The chord is installed after this page exists, so the reading is taken when the
        # page asks rather than when the page is built.
        hotkey_live=lambda: _hotkey_live(box),
        # The brain is started after this page exists, so both are read when the page asks.
        brain=lambda: dict(box.get("brain") or {}),
        retry_brain=lambda: _ask_again(box),
    )
    url = page.start()
    # The address is printed whether or not a window opens: it is what the client-exe check
    # reads to know a first run served a page at all, and it is what a person needs when the
    # panel cannot start. Printing it is not opening it - the caller shows the surface, and
    # opening a tab here as well was the defect he photographed.
    if sys.stdout is not None:
        print(f"first-run page: {url}", flush=True)
    return page


def _open_setup_surface(setup_page: Any) -> Any:
    """Setup, in our own window when one can start, in the page when it cannot.

    Start opens a native window with the setup page. A machine without a working WebView2 runtime
    gets the page in a tab, which is what it did before the icon existed - a fallback, and
    the return value says which one happened.
    """
    if setup_page is None:
        return None
    from drishti.client import panel as panel_module, setup as setupmod

    url = setup_page.url()
    made = panel_module.open_panel(url, loaded=setup_page.native_panel_loaded)
    from drishti.client import applog

    if made is not None:
        applog.write("setup: native window loaded")
        return made
    if setupmod.open_page(url):
        applog.write("setup: the default browser accepted the local setup page")
        return panel_module.BrowserPanel()
    return None


def _build_line() -> str:
    """The version and build sha, or a note when the log module cannot be imported."""
    try:
        from drishti.client import applog

        return applog.build()
    except Exception:
        return "drishti (build unknown)"


def _fresh(state: str) -> str:
    """Whether the state folder was empty when this run began, which first-run bugs need."""
    try:
        from pathlib import Path

        if state == "default":
            return "default"
        return "yes" if not any(Path(state).iterdir()) else "no"
    except Exception:
        return "unknown"


def _started_line() -> str:
    """What this run is, for the log. Every value is computed defensively.

    This runs before the icon exists, so an exception here would be a client that never
    shows anything - which is exactly what happened the first time this line was written
    inline and one of the two calls raised on a fresh state folder. A log line is never
    worth a client that does not start.
    """
    try:
        state = os.environ.get("DRISHTI_STATE_DIR") or "default"
    except Exception:
        state = "unknown"
    try:
        installed: object = _is_installed()
    except Exception as exc:
        installed = f"unknown ({type(exc).__name__})"
    try:
        from drishti.client import setup as setupmod

        seen: object = setupmod.seen()
    except Exception as exc:
        seen = f"unknown ({type(exc).__name__})"
    return (
        f"client starting: {_build_line()} state={state} fresh={_fresh(state)} installed={installed} setup_seen={seen}"
    )


def _ask_quit(quit_now: threading.Event) -> bool:
    """The page's Quit for a launch that never got a session: end the wait, then exit."""
    quit_now.set()
    return True


def _ask_again(box: dict[str, Any]) -> bool:
    """The page's Try again: wake the wait that is holding the page open for another go."""
    again = box.get("brain_again")
    if again is None:
        return False
    again.set()
    return True


def _start_the_brain(
    args: argparse.Namespace,
    icon: Any,
    setup_page: Any,
    open_setup: Callable[[], bool],
    reading: dict[str, Any],
    again: threading.Event,
    quit_now: threading.Event,
    *,
    attempts: int = 2,
    backoff: float = 2.0,
) -> tuple[Any, bool]:
    """Start the brain this client ships, and keep the panel up when it will not come up.

    Two attempts before the person is asked, because the ordinary cause is a race: the brain
    needs a moment to listen and the client does not always give it one, and a second try
    usually wins. After that the page stays open with the sentence, the details, Try again
    and Quit. What it used to do was paint the sentence on the pill, hold it eight seconds
    and exit, which leaves an eye that says something and then disappears - and a person
    with nothing to press.

    Returns the hosted brain, and whether the person gave up.
    """
    from drishti.client import brainhost, trouble

    last = ""
    tries = 0
    while True:
        tries += 1
        try:
            hosted = brainhost.start_if_needed(args.url, log=Path(_effective_log(args)))
        except (OSError, RuntimeError, TimeoutError) as exc:
            last = str(exc)
            if tries < attempts:
                time.sleep(backoff)
                continue
            sentence = trouble.failed_to_start(args.url, last, args.log).sentence
            log = _effective_log(args)
            details = f"Details: {last}" + (f". Log: {log}" if log else "")
            reading.update({"known": True, "running": False, "sentence": sentence, "details": details})
            # The eye says it too, for the case where the panel cannot open: the sentence is
            # short enough to read on a pill and the detail is on the page.
            print(f"[drishti] {sentence} ({last})", flush=True)
            _report_failure(icon, sentence, hold=0.0)
            if setup_page is None or not open_setup():
                # No page to put the sentence and its two buttons on. The panel has just
                # been painted and is about to go with the process, so the box is the only
                # thing left that a person can read and dismiss - and without it the run
                # exited 4 with nothing on screen at all. That is the silent window
                # `client_dead_brain_check.py` exists for: run 51045735625 found no dialog,
                # no marker, and status 4, on a machine with no browser to open the page in.
                trouble.say(sentence)
                return None, True
            again.clear()
            while not again.is_set() and not quit_now.is_set():
                time.sleep(0.2)
            if quit_now.is_set():
                # The same sentence for the quit path. A page that "opened" is not proof a
                # person saw it - on a machine with no browser `webbrowser.open` can answer
                # True and show nothing - and this return ends the process with status 4.
                # Run 51047424805 took exactly this path: a pill painted for zero seconds,
                # a page reported as opened, a five-second lifetime that ended the wait,
                # and no dialog and no marker at all.
                trouble.say(sentence)
                return None, True
            # The person asked for another go: the same two attempts, then the page again.
            tries = 0
            continue
        reading.update({"known": True, "running": True, "sentence": "", "details": ""})
        return hosted, False


def _report_failure(icon: Any, sentence: str, *, hold: float = 8.0) -> None:
    """Say why this run cannot start, on the panel when there is one.

    The panel alone, not the panel and a box: the box sits over the window that is telling
    the same story, and the person has to dismiss it to see the panel they were reading.
    The panel stays up for `hold` seconds - long enough to read a sentence and long enough
    that a window which vanished in a blink is not mistaken for a crash - and then the
    process ends, which takes the window with it.

    With no panel to paint on, the sentence goes where it always did: `trouble.say`, which
    draws a box in a windowed build and prints in a console one.
    """
    from drishti.client import trouble

    painted = False
    try:
        painted = bool(icon is not None and icon.say(sentence))
    except Exception:
        painted = False
    if not painted:
        trouble.say(sentence)
        return
    try:
        print(f"[drishti] {sentence}", flush=True)
    except Exception:
        pass
    time.sleep(max(0.0, hold))


def _asked_mode(mode: str, client: Any) -> None:
    """A mode tab on the panel was pressed: ask the session, and let it answer.

    The mode belongs to the session, because the mode is what decides whether a line is
    sent. So the press is a request on the session's own channel, and the panel paints the
    mode the session says it is in - which is how a refused request (drive without consent,
    a mode this client does not offer) leaves the panel telling the truth rather than
    showing a mode nothing agreed to.
    """
    if client is None:
        return
    loop = getattr(client, "_loop", None)
    sender = getattr(client, "set_mode", None)
    if sender is None:
        return
    try:
        if loop is not None:
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(sender(mode)))
        else:
            print(f"[drishti] the panel asked for {mode}; the session is not open yet", flush=True)
    except Exception as exc:
        print(f"[drishti] the panel could not ask for {mode}: {exc}", flush=True)


def _toggle(icon: Any, shown: list[bool]) -> None:
    """One chord press: open the panel, or close it if it is already open."""
    if shown[0]:
        icon.hide()
        shown[0] = False
        return
    icon.show(model_ready=bool(getattr(icon, "model_ready", False)))
    shown[0] = True


def _listening(client: Any, icon: Any) -> Any:
    """The microphone, joined to the session the client already has open.

    The device and the pump are the ones `drishti talk` uses - `open_microphone` and
    `MicPump` - so there is one capture path in the product and not two. What the client
    adds is where the blocks go: the session it already holds.
    """
    from drishti.client.listen import Listening
    from drishti.voice.mic import MicPump, open_microphone

    def failed(reason: str) -> None:
        # The panel says it, not the console: a person who pressed the chord is looking at
        # the screen, and a silent chord is the worst version of this.
        print(f"[drishti] {reason}", flush=True)
        try:
            icon.say(reason)
        except Exception:
            pass

    # Deferred, not bound here: the entry point must not require a client to have an audio
    # method before anything is spoken, and a stand-in client in a test does not.
    return Listening(
        send_block=lambda pcm: client.audio_threadsafe(pcm),
        send_end=lambda: client.audio_end_threadsafe(),
        on_level=lambda level: None,  # the eye takes the level once its surface lands
        on_error=failed,
        open_mic=open_microphone,
        pump_factory=MicPump,
    )


def _start_hotkey(icon: Any, box: list[Any], *, allow_injected: bool = False) -> Any:
    """The chord, installed on a thread with its own message pump, holding to talk.

    The chord is push to talk, the way the product has always described it: a press opens
    the microphone and shows the panel, a release ends the take and leaves the panel up
    with what it heard and what it plans. The panel is not toggled by the chord any more -
    a chord that closed the panel could not also open a take - so a dismissed panel comes
    back on the next press, and the exit or hide it goes to is `_dismissed`.

    `box` holds the microphone once the session exists: the chord is installed before the
    client is built, and a press before then has nothing to send to.
    """
    from drishti.client.hotkey import HotkeyHook, make_hotkey

    shown = [True]

    def pressed() -> None:
        if not shown[0]:
            icon.show(model_ready=bool(getattr(icon, "model_ready", False)))
            shown[0] = True
        listening = box[0]
        if listening is not None:
            listening.press()

    def released() -> None:
        listening = box[0]
        if listening is not None:
            listening.release()

    state = make_hotkey(pressed, released, allow_injected=allow_injected)
    hook = HotkeyHook(state)
    hook.start()
    # Returned even when no keyboard route could be installed: the page says why the keys do
    # nothing, and a failed hotkey the page cannot see is the silence that sentence exists to
    # end. `hook.installed` is the truth the caller asks about.
    return hook


# What this client started and has to stop. The window procedure cannot unwind a
# `finally` - it runs on the window's own thread and the only way out of it is
# `os._exit` - so the stops are registered here and called from the exit path. Before
# this, dismissing the panel left `drishti.exe serve` running: the next launch found it
# listening and silently reused it, and Task Manager was the only way to end it.
_STOPPERS: list[Any] = []


def _register_stopper(stop: Any) -> None:
    _STOPPERS.append(stop)


def _stop_everything() -> None:
    """Stop what this client started, newest first, and never raise on the way out."""
    while _STOPPERS:
        stop = _STOPPERS.pop()
        try:
            stop()
        except Exception:
            pass


def _dismissed(icon: Any, hook: Any = None) -> None:
    """The panel was dismissed: Esc, Alt+F4 or its own close box.

    The window is already hidden when this runs, so nothing here can put it back on top of
    the desktop. What happens next depends on whether the chord is installed: with a
    working chord the panel can be called back, so the client stays and says how; without
    one, hiding would leave a process he cannot see or reach, so the client closes.

    The hook is stopped on both paths, before the decision is acted on. A hook that
    outlives its pump is a callback into a thread that no longer exists, and that is the
    one failure worse than the bug being fixed.
    """
    live = bool(getattr(hook, "installed", False)) if hook is not None else False
    if hook is not None:
        try:
            hook.stop()
        except Exception:
            pass
    if live:
        print("[drishti] the panel is hidden; Ctrl Alt Space brings it back", flush=True)
        state = getattr(hook, "state", None)
        if state is not None:
            from drishti.client.hotkey import chord_unreachable

            note = chord_unreachable(state)
            if note is not None:
                print(f"[drishti] {note}", flush=True)
        return
    print("[drishti] the panel was dismissed; the client is closing", flush=True)
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None:
                stream.flush()
        except Exception:
            pass
    _stop_everything()
    try:
        icon.close()
    except Exception:
        pass
    os._exit(0)


def _already_running() -> bool:
    """True when another client holds the machine's lock, which is a normal answer."""
    try:
        from drishti.client import instance
    except Exception:
        return False
    return not instance.acquire()


def _open_icon(*, notes: bool = False, box: list[Any]) -> Any:
    """The floating icon, wearing the face the model reading says.

    A missing model is the face of a fresh install, so the icon is shown in that state and
    a press opens setup (pill.face decides both). The surface is the indicator's: the
    layered pill window on Windows, tkinter, or one log line when neither can start - a
    machine with no surface behaves as it did rather than failing.
    """
    from drishti import indicator as indicator_module
    from drishti.client import icon as icon_module, setup as first_page

    try:
        ready = bool(first_page.detect().ready)
    except Exception:  # a broken config is a face, not a crash before the window opens
        ready = False

    def build() -> Any:
        # The face line goes to stderr only when this run has a log file to land in: a
        # console run prints the sentences a person reads, and a face line among them
        # is output the person did not ask for and a check cannot tell apart.
        return indicator_module.build(notes=notes)

    # `on_dismiss` needs the icon and the hook, and the hook needs the icon, so the
    # dismissal is wired by the caller once both exist.
    icon = icon_module.Icon(build=build, on_mode=lambda mode: _asked_mode(mode, box[0]), on_dismiss=lambda: None)
    try:
        icon.show(model_ready=ready)
    except Exception:
        pass
    icon.route(on_dismiss=lambda: _dismissed(icon))
    # The eye's spot is kept in the client's own state folder, beside its markers: where
    # the person put the eye survives a restart. Best effort - a profile that cannot be
    # written puts the eye where it always opened.
    try:
        from drishti.client import firstrun

        icon.remember_place(firstrun.state_dir())
    except Exception:
        pass
    return icon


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
        platform=_platform(),
        seconds=min(args.seconds if args.seconds is not None else 30.0, 20.0),
        dispatcher=build_dispatcher(args.mode, args.target_app),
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
    from drishti.client import instance

    # Said out loud because an installer can only see this mutex, and the only machine
    # that can prove it was created is a Windows runner.
    held = instance.hold_installer_mutex()
    print(f"installer mutex: {'held' if held else 'not available on this platform'}", flush=True)
    print(f"self-test ok: {client.report.session.get('brain', 'a brain')} answered")
    return 0


def click_table() -> int:
    """The table a session sends, with its numbers, roles and titles.

    A click that matches the button proves nothing about the tie-break unless the label
    carrying the same name is in the table too. This prints the table so a check can say
    whether the tie was exercised or never happened on that control set.

    The NUMBER is the number a plan line has to use, so it is the session's order and not
    the reader's: `client/app.py` sends `table_payload(actionable(found))`, which moves the
    roles a person acts on ahead of the structure. Printing the reader's raw order gave a
    check a number that meant a different control in the session - run 51039022116 built
    `press #2` from this print, the session's #2 was not the button, the window counted
    nothing, and the check blamed the press for not reaching the control it named.
    """
    from drishti.client import trouble

    try:
        from drishti.client.ax import actionable
        from drishti.structure.reader import read_elements

        elements = actionable(read_elements())
    except Exception as exc:
        print(f"click-table: the reader could not run ({type(exc).__name__}: {exc})", flush=True)
        return trouble.EXIT_OTHER
    print(f"click-table: {len(elements)} elements", flush=True)
    for position, element in enumerate(elements, start=1):
        print(f"click-table: #{position} role={element.role} title={element.label()!r}", flush=True)
    return trouble.EXIT_OK


def _click_at(x: int, y: int) -> None:
    """Press one point, with this desktop's own input lane.

    Windows keeps the SendInput call it has always made. Every other desktop goes
    through the backend the client's own actor drives with - XTest on Linux, a
    CGEvent on macOS - so this check and the product press the same way. A desktop
    with no backend raises here and the caller says so, rather than reporting a
    click that never left the process.
    """
    if sys.platform == "win32":
        from drishti.client import dpi, win_input

        screen = dpi.desktop()
        win_input.click(x, y, (screen.x, screen.y, screen.width, screen.height))
        return
    from drishti.act.backend import live_backend
    from drishti.act.target import click_rect

    # A one-pixel box whose centre is the point itself: the element's own box has
    # already been reduced to the coordinates this function was given.
    if click_rect(live_backend(), (x, y, 1, 1)) is None:
        raise OSError("this desktop has no live input backend")


def click_by_name(args: argparse.Namespace) -> int:
    """Click the control a person named, and print what it hit.

    This is the product's central claim carried out on a real window: read the tree
    once, find the control by its name, click its centre, and say afterwards which
    element that was. A name that matches nothing exits 10 with the count and the
    nearest titles, because a click that cannot say what it hit is not evidence.
    """
    from drishti.client import byname, pointer, trouble

    name = args.click_name
    try:
        from drishti.structure.reader import read_elements

        elements = read_elements()
    except Exception as exc:  # no reader, no Windows: say which, do not invent
        print(f"click-name: the reader could not run ({type(exc).__name__}: {exc})", flush=True)
        return trouble.EXIT_OTHER
    found = byname.find(elements, name)
    print(f"click-name: searched {found.total} elements for {name!r}", flush=True)
    if found.state == "ask":
        # More than one control carries the name. Nothing is clicked: the ladder found
        # a question, and a check that pressed the first of two would be reporting a
        # guess as a pass.
        print(f"click-name: {found.question}", flush=True)
        for alt in found.alternatives:
            print(f"click-name: carries the name: {alt}", flush=True)
        print(f"check: fail, {found.matches} controls carry {name!r}, so nothing was clicked", flush=True)
        return trouble.EXIT_AMBIGUOUS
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
        f"click-name: matched #{found.index} of {found.total} for {name!r} "
        f"(by {found.rung or 'exact'}): "
        f"role={element.role} title={element.label()!r} at ({x},{y}) screen pixels "
        f"({found.matches} element(s) carried the name)",
        flush=True,
    )
    if not element.enabled:
        print(f"check: fail, {element.label()!r} is disabled, so nothing was clicked", flush=True)
        return trouble.EXIT_CLICK_MISSED
    # Where the pointer is before anything, so a path that never moves it can say so and
    # a path that does can show where it was.
    try:
        before = pointer.pointer()
    except Exception:
        before = None
    print(f"click-name: pointer before {before}", flush=True)
    # The control's own press first. InvokePattern is what a control publishes for exactly
    # this: no pointer, no keys, no injected events, nothing taken from the person - and it
    # is the mechanism the element the table named already carries. Only a control that
    # publishes no pattern falls through to the pointer, and then the answer says the
    # pointer moved.
    invoked, why = False, ""
    try:
        from drishti.structure.reader import invoke_named

        invoked, why = invoke_named(element.name)
    except Exception as exc:
        why = f"{type(exc).__name__}: {exc}"
    if invoked:
        try:
            still = pointer.pointer()
        except Exception:
            still = None
        print(f"click-name: {element.label()!r} was invoked through its own pattern, not clicked", flush=True)
        if still is not None and before is not None and still != before:
            print(f"check: fail, the control was invoked and the pointer moved from {before} to {still}", flush=True)
            return trouble.EXIT_CLICK_MISSED
        print(
            f"check: pass, {element.label()!r} was asked to press itself and the pointer stayed at {still}",
            flush=True,
        )
        return trouble.EXIT_OK
    print(f"click-name: no invoke pattern ({why}), so the press goes through the pointer", flush=True)
    try:
        _click_at(x, y)
    except Exception as exc:
        print(f"click-name: the click could not be sent ({type(exc).__name__}: {exc})", flush=True)
        return trouble.EXIT_OTHER
    # The pointer is read until it arrives, inside a deadline, because the move is
    # applied after the click is sent: reading once reported a click that landed as one
    # that missed. The tolerance and the sentence below are unchanged.
    at = pointer.pointer_within(x, y)
    print(f"click-name: pointer at {at} after the click", flush=True)
    if at is None:
        print("check: unverified, the click was sent but the pointer could not be read back", flush=True)
        return trouble.EXIT_OTHER
    if abs(at[0] - x) > 8 or abs(at[1] - y) > 8:
        print(f"check: fail, aimed at ({x},{y}) for {element.label()!r} and the pointer was at {at}", flush=True)
        return trouble.EXIT_CLICK_MISSED
    # What was measured is where the pointer ended up, not what the control did. Saying
    # "the click landed on" claims the effect from the acknowledgement, which is the one
    # thing this check exists not to do: a click that hit the control's centre and a
    # control that acted are two different facts, and only the first is observed here.
    print(
        f"check: pass, the pointer was at ({x},{y}) within 8 px of {element.label()!r} "
        f"({element.role}); whether the control acted is not measured here",
        flush=True,
    )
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
        dispatcher=build_dispatcher(args.mode, args.target_app),
        platform=_platform(),
        seconds=args.seconds if args.seconds is not None else 30.0,
        utterance=args.check_instruction,
        then=args.then,
        # A check runs on the same client as a person does, so it takes the same
        # picture argument. It used to be dropped here, which made `--frames` work for
        # a normal run and silently do nothing for a check.
        frames=args.frames or None,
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

    # What the brain said when it refused, before anything is judged. A session that
    # starts no task answers with a sentence naming the reason (consent not approved, a
    # missing key, a busy model); printing only "no transcript" throws that sentence
    # away and leaves the person with an integer.
    for err in report.errors:
        print(f"error: {err.get('code') or 'error'}: {err.get('message') or '(no sentence)'}", flush=True)

    if not report.said and report.errors:
        said = "; ".join(str(err.get("message") or err.get("code") or "") for err in report.errors)
        print(f"check: fail, the brain refused the instruction: {said}", flush=True)
        return trouble.EXIT_REFUSED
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
    # A transcript and a count are not the same as doing the work, and neither is a
    # pointer that moved. Measured on the benchmark window: two runs exited 0 with
    # a pass against a fixture whose own log was empty, because the run carried
    # `move` lines and no click, so the click list was empty and the loop had nothing to
    # fail on. A run in which no line that changes the screen was carried out has no
    # result to report, and a pass is the one thing it must not be.
    from drishti.engine.commands import MUTATING

    # Whether a line ran is a separate question, answered by the click and `--require`
    # checks below: this gate is about a run that carried nothing that could change the
    # screen at all.
    acted = [
        c
        for c in report.commands
        if str(c.get("line", "")).split()[:1][:1] and str(c.get("line", "")).split()[0] in MUTATING
    ]
    if not acted:
        print(
            "check: fail, nothing was carried out: no line that changes the screen ran, "
            f"so this run has no result ({len(report.commands)} line(s) were carried in all)",
            flush=True,
        )
        return trouble.EXIT_NO_ACTION
    # A transcript and a count are not the same as doing the work. An instruction with
    # two halves - open this, then type that - can come back with a clean transcript, a
    # real element count and no click, while the model only ever reports the first half.
    # `--require type` makes that a red check instead of a green one.
    for verb in args.require:
        carried = [c for c in report.commands if str(c.get("line", "")).split()[:1] == [verb] and c.get("ok")]
        if not carried:
            print(
                f"check: fail, the instruction asked for a {verb!r} line and none was carried out "
                f"({len(report.commands)} lines were carried in all)",
                flush=True,
            )
            return trouble.EXIT_NO_ACTION
    # What a pass here rests on: a transcript came back, the brain reported elements for
    # the turn, every click's pointer reached the point it aimed at, and any verb the
    # caller required was carried out. Whether the screen changed is the brain's change
    # check, not this one, and a bare pass line reads as though the run was verified.
    print(
        "check: pass, a transcript came back, elements were reported and every click's "
        "pointer reached its aim; whether the screen changed is not measured here",
        flush=True,
    )
    return trouble.EXIT_OK


def practice_run(args: argparse.Namespace) -> int:
    """The practice canvas on its own: no brain, no session, no model, no browser if asked.

    This is the one path in the client that opens nothing but our own page. It starts the
    loopback server the first run already uses, opens the practice page, and waits. The
    record it prints is the number worth reporting - install to first completed task - and
    it is on disk as `practice.json` whether this process prints it or not, because a
    windowed build has no stdout and a number nobody can read is not a measurement.

    The status is 0 only when the canvas was actually finished. A practice that ran out of
    time is not a pass with a slow time; it is a run that did not finish, and a runner that
    read it as one would be reporting the wrong thing.
    """
    from drishti.client import practice as practice_mod
    from drishti.client import setup as setupmod
    from drishti.client import trouble

    canvas = practice_mod.Practice()
    server = setupmod.SetupServer(practice=canvas, mode="practice")
    url = server.start() + "practice"
    if sys.stdout is not None:
        print(f"practice: {url}", flush=True)
    if not args.no_open:
        setupmod.open_page(url)
    seconds = args.seconds if args.seconds is not None else 900.0
    deadline = time.monotonic() + seconds
    try:
        while time.monotonic() < deadline and not canvas.done:
            time.sleep(0.05)
    finally:
        record = canvas.record()
        server.stop()
    if args.practice_json:
        print(json.dumps(record, indent=2, sort_keys=True), flush=True)
    else:
        for line in practice_mod.timeline(record):
            print(line, flush=True)
    if canvas.done:
        return trouble.EXIT_OK
    print("practice: not finished; the canvas was never completed", flush=True)
    return trouble.EXIT_PRACTICE_UNFINISHED


def _effective_log(args: Any) -> str:
    """The file the client and its brain write to: `--log` if given, else the machine's."""
    given = str(getattr(args, "log", "") or "")
    return given or _default_log()


def _default_log() -> str:
    """The log path this machine already has, so an installed client always writes one.

    It defaulted to empty, and the brain's stderr went to DEVNULL unless `--log` was
    given - and the Start menu shortcut passes no arguments, so on an installed machine
    every failure was unreportable. The path is the one `client/applog.py` already uses,
    which means the client's own lines and the brain's are in the same file.
    """
    try:
        from drishti.client import applog

        return str(applog.path())
    except Exception:
        return ""


def _log_exit(report: Any) -> None:
    """Why this process ends the way it does, in the log, before it ends.

    A windowed build has no console, so a run that exits non-zero leaves a check with one
    number and nothing to read. On run 50348321028 the packaged client exited 1 with an
    empty stderr and two startup lines in its log, and the question "which line exited
    one" cost a merge and a revert to ask. The report already knows: it carries how the
    session ended, every command that was refused and every error the brain sent. This
    writes that down, once, in the same file the rest of the run writes to.
    """
    from drishti.client import applog

    code = int(getattr(report, "exit_code", 1))
    ended = str(getattr(report, "closed", "") or "with no ending recorded")
    refused = list(getattr(report, "refused", []) or [])
    errors = list(getattr(report, "errors", []) or [])
    commands = list(getattr(report, "commands", []) or [])
    if code == 0:
        applog.write(f"exit {code}: {ended}")
        return
    applog.write(
        f"exit {code}: ended {ended!r}; {len(commands)} command(s), {len(refused)} refused, {len(errors)} error(s)"
    )
    for command in refused[:5]:
        applog.write(f"  refused {str(command.get('line'))[:120]!r}: {str(command.get('error'))[:200]}")
    for error in errors[:5]:
        applog.write(f"  error {str(error)[:200]}")


def _say_missing_key(args: argparse.Namespace) -> None:
    """Say the missing key in the client, where the person actually is.

    The brain already prints it, in the terminal the brain was started in - and the
    person who launched the client is not looking there. Measured on Linux: with no
    key, `--utterance "click Save"` printed twenty-five frame lines and no sentence,
    exited 1, and the window was never touched. A first run that needs a key and says
    nothing is the same experience as a broken app, so the client says it itself
    before the first utterance goes out.

    The configured provider is read from the same config the brain reads. A brain
    started with `--provider` on its own command line is not seen here, which is why
    this is a sentence and not a refusal: it names what the configuration says, and a
    request made with a key the configuration does not know about is still answered.
    """
    if not (args.utterance or args.then or args.check_instruction):
        return
    try:
        from drishti.config import DEFAULT_KEY_ENVS, key_vendor, load_config

        cfg = load_config()
    except Exception:  # a config this cannot read is the brain's to report, not this check's
        return
    vendor = key_vendor(cfg.provider)
    if vendor is None:
        return
    envs = list(cfg.key_envs.get(vendor) or DEFAULT_KEY_ENVS.get(vendor) or [])
    if any(os.environ.get(name) for name in envs):
        return
    if cfg.local_llm.strip():
        return
    env = envs[0] if envs else f"a {vendor} key"
    print(
        f"[drishti] the model {cfg.provider} needs {env}, which is not set, so nothing will be planned: "
        f"set {env}=... before starting the brain, or run a model on this machine with no key (drishti local).",
        flush=True,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """The entry point, and the one place the machine's client lock is given back.

    A real launch ends by exiting, and the process ending drops the lock with the file
    descriptor it was taken on. Nothing else does: `main` returning is not a process
    ending, and anything that drives it in-process - every test that calls it, and a
    launcher that retries - left the lock held for the rest of that process's life. The
    next client started there was told "drishti is already running" when it was the same
    Drishti, which is the exact fault `instance.acquire` documents and had already fixed
    once for a second call in one process.

    So the release is here, in a `finally`, covering every return below it rather than
    the one path that happens to end the session. Tests clean up after themselves too,
    but this is the product answering for itself: `test_main_gives_the_lock_back_when_it_returns`
    starts a second process against the same folder and would fail if this were removed.
    """
    # COM's apartment, before anything can import `comtypes`: it opens an apartment on
    # whichever thread first imports it and registers an `atexit` handler that closes it on
    # the main thread, so a worker that imported first leaves a teardown on a thread that
    # never initialised - `combase.dll` asserts, and the process dies with `0x80000003` and
    # no Python traceback. Doing the import here makes the apartment main-owned and the
    # teardown main-threaded, which is the one pairing COM allows. `sys.coinit_flags` is
    # `comtypes`' own documented knob, read before it defaults to a single-threaded
    # apartment, so the model is ours rather than whatever a plugin left behind.
    if sys.platform == "win32":
        # `sys.coinit_flags` is what `comtypes` passes to `CoInitializeEx` at import, and the
        # value must match the apartment this thread is already in or the call is refused with
        # `RPC_E_CHANGED_MODE` (`0x80010106`) and the import raises. It used to be `0` with the
        # comment "COINIT_APARTMENTTHREADED", which is wrong: `0` is `COINIT_MULTITHREADED`,
        # and the single-threaded apartment - what UI Automation and the clipboard want, and
        # what `client/desktop.py` asks for - is `0x2`. Asking for one model here and the other
        # there is a process that cannot start, whichever of the two runs second.
        #
        # So the model is read, not assumed: whatever this thread already is, `comtypes` is
        # told to join it. A thread with no apartment gets the single-threaded one, which is
        # what the rest of the client expects.
        from drishti.client import comthread

        already = comthread.apartment_state()
        sys.coinit_flags = COINIT_MULTITHREADED if already == "MTA" else COINIT_APARTMENTTHREADED
        if already not in ("none",):
            # Said once, on stderr, because the process that dies inside this import never
            # reaches the exit line: this is the only place the state can be seen from.
            print(
                f"[drishti] this thread was already in the {already} apartment; comtypes will be asked to join it",
                file=sys.stderr,
                flush=True,
            )
        # Which thread opens the apartment is the fact this whole question turns on, and it
        # is not visible from a stack. The watcher records it and the process says so at
        # exit; a job that aborts and one that does not can then be compared by thread name.
        comthread.watch()
        try:
            import comtypes  # noqa: F401 - imported for the side effect, on this thread
        except ImportError:
            # No `uia` extra: the client still runs, and `readiness` says what is missing.
            # Any other failure is not a missing package, and is the defect being hunted -
            # so it propagates rather than being swallowed by the code that works around it.
            pass

    # The element helper, before the lock and before anything else: a frozen client has
    # no `python -m` to run it with, so the child is this same executable with a private
    # flag. It takes no lock, owns no window and speaks only on the pipes it was given.
    from drishti.structure.win_helper import FLAG as _ELEMENT_HELPER_FLAG
    from drishti.structure.win_helper import main as _element_helper

    given = list(sys.argv[1:] if argv is None else argv)
    from drishti.client.panel import WINDOW_FLAG

    if len(given) == 2 and given[0] == WINDOW_FLAG:
        from drishti.client.panel import run_window

        return run_window(given[1])
    if _ELEMENT_HELPER_FLAG in given:
        return _element_helper()
    try:
        return _main_locked(given)
    finally:
        from drishti.client import instance

        instance.release()


def _main_locked(argv: Sequence[str] | None = None) -> int:
    args = parse(argv)
    if args.autostart is not None:
        # Before the lock and before a pill: this is a question about the next sign-in,
        # and answering it must work on a machine where Drishti is already running.
        from drishti.client import autostart as autostart_mod

        if args.autostart == "status":
            print(autostart_mod.sentence(), flush=True)
            return 0
        wanted = args.autostart == "on"
        done = autostart_mod.enable() if wanted else autostart_mod.disable()
        if not done:
            print("[drishti] that could not be changed on this machine", flush=True)
            return 1
        print(autostart_mod.sentence(), flush=True)
        return 0
    if args.check_audio_runtime:
        # This must run inside the packaged executable. No window, brain, device
        # or mic permission is needed just to load the native audio runtime.
        from drishti.voice.mic import check_runtime

        line, ok = check_runtime()
        if args.log:
            Path(args.log).write_text(line + "\n", encoding="utf-8")
        else:
            print(line, flush=True)
        return 0 if ok else 1
    if _already_running():
        if args.setup and not args.no_setup:
            from drishti.client import instance, trouble

            if instance.request_setup():
                return 0
            trouble.say(
                "Drishti is already running, but couldn't reopen Setup. Quit Drishti and open it from Start again."
            )
            return 1
        # A second client would make a second pill, a second chord and a second session
        # against one brain - and its dismissal would stop a brain the first is using.
        # Saying so and stopping is the whole guard: a launch that starts nothing must
        # not look like a launch that started something.
        print("[drishti] drishti is already running; this launch is stopping", flush=True)
        return 0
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
    if getattr(args, "click_table", False):
        return click_table()
    if getattr(args, "click_name", ""):
        return click_by_name(args)
    if args.check_instruction:
        return check_instruction(args)
    if args.practice:
        return practice_run(args)
    from drishti.client import brainhost, firstrun, setup as setupmod, trouble
    from drishti.client.app import Client

    # The first-run page is started before the brain and stops with the client: it
    # reports on the session this client is about to open, so the two share one
    # lifetime. A page opened later would say "not open yet" to the person who
    # followed it in the first ten seconds.
    #
    # It is shown by the program a person installed, and by nothing else. A source
    # run, a test and a check are the same command, and a check that opened a
    # browser and wrote a marker into somebody's profile would be a check with a
    # side effect. This is the rule `brainhost.beside_client` already follows for
    # the brain: frozen means the product, anything else means the tree. `--setup`
    # shows it from a checkout on purpose.
    # What this launch runs as, decided before anything is started: the page says
    # which mode it got, so the answer has to exist before the page does.
    # The main thread keeps the desktop. Claimed here, before anything builds an actor,
    # so `desktop_actor()` builds it on this thread and every call to it is carried out
    # here - which is where every packaged build that could drive the desktop drove it
    # from. The asyncio loop then runs on a thread of its own, below, and this thread
    # serves the desktop while it does. See `client/desktop.py` for why both halves are
    # needed at once.
    from drishti.client.desktop import desktop

    desktop().served_here()
    dispatcher = build_dispatcher(args.mode, args.target_app)
    chosen = mode_for(args, can_drive=getattr(dispatcher, "actor", None) is not None)
    if chosen != args.mode:
        args.mode = chosen
        dispatcher = build_dispatcher(chosen, args.target_app)
        _say_how_it_opens(chosen)

    setup_page: Any = None
    setup_surface: Any = None
    setup_box: dict[str, Any] = {}
    # The icon is the app's face: shown on every run, not only while listening, so a
    # person can always see whether it is ready and press it to set it up. Written but
    # unexecuted on Windows from the box this landed on; the runner step
    # (scripts/ci/icon_entry_check.py) is what tells us whether it appears.
    try:
        from drishti.client import applog

        applog.write(_started_line())
        if not args.log:
            # An installed client has no console, so the one thing a person needs when
            # something breaks is a line in the file that says where the file is.
            applog.write(f"log: {_effective_log(args)}")
    except Exception:  # a log that cannot even be imported must not stop the client
        pass
    # The face line goes to a console only when the run was given a --log file: an
    # installed client has no console, and printing a face there put "[drishti] no model
    # yet" into the middle of the trouble sentence.
    client_box: list[Any] = [None]
    icon = _open_icon(notes=bool(args.log), box=client_box)
    try:
        from drishti.client import applog

        applog.write(f"icon: {'shown' if icon is not None else 'not shown'}")
    except Exception:
        pass
    # The chord is installed before the panel can be dismissed, so a dismissal knows
    # whether there is a way back. `--unattended` keeps its hands off the keyboard.
    listening_box: list[Any] = [None]
    hotkey = (
        None
        if args.unattended
        else _start_hotkey(icon, listening_box, allow_injected=bool(getattr(args, "allow_injected_chord", False)))
    )
    icon.route(on_dismiss=lambda: _dismissed(icon, hotkey))
    # The page reads this to say whether the chord it tells the person to press is real.
    setup_box["hotkey"] = hotkey
    if hotkey is None or not getattr(hotkey, "installed", False):
        if args.log:
            # Only into a log file: a console run prints the sentences a person reads, and a
            # check that holds the entry point to one sentence must not be handed a second.
            # The reason goes with it - the number is the difference between a policy on this
            # machine and a bug of ours - and so does the route that did work, if one did.
            why = str(getattr(hotkey, "error", "") or "")
            reason = f": {why}" if why else ""
            print(
                f"[drishti] the Ctrl Alt Space chord is not installed on this machine{reason}",
                flush=True,
            )
    elif getattr(hotkey, "error", "") and args.log:
        # The chord works, through Windows' own hotkey, and the hook's reason is still worth
        # a line: it is the only place the Windows error code survives for a diagnosis.
        print(f"[drishti] {hotkey.error}; the way in is {hotkey.route}", flush=True)
    # The installer and the Start shortcut explicitly request Setup. Sign-in
    # autostart doesn't. Another Start press asks this client rather than opening
    # a second session, and the first screen permission question uses the same panel.
    setup_lock = threading.Lock()
    stop_setup_watcher: Callable[[], None] | None = None
    setup_closing = threading.Event()

    def open_setup() -> bool:
        nonlocal setup_surface
        with setup_lock:
            if setup_closing.is_set():
                return False
            if setup_surface is not None and getattr(setup_surface, "open_", False):
                return True
            setup_surface = _open_setup_surface(setup_page)
            return setup_surface is not None

    def close_setup() -> None:
        setup_closing.set()
        if stop_setup_watcher is not None:
            stop_setup_watcher()
        with setup_lock:
            if setup_surface is not None:
                setup_surface.close()

    # The brain's own reading, for the page to show while it is not running, and the two
    # signals a person can send from it: another attempt, and quit.
    brain_reading: dict[str, Any] = {"known": True, "running": True, "sentence": "", "details": ""}
    brain_again = threading.Event()
    brain_quit = threading.Event()
    setup_box["brain"] = brain_reading
    setup_box["brain_again"] = brain_again
    setup_box["quit"] = lambda: _ask_quit(brain_quit)

    if not args.no_setup and (args.setup or _is_installed()):
        from drishti.client import instance

        setup_page = _open_setup(args, setup_box)
        if setup_page is not None:
            _register_stopper(setup_page.stop)
            _register_stopper(close_setup)
            stop_setup_watcher = instance.watch_setup_requests(open_setup)
        icon.route(open_setup=open_setup)
        if args.setup and not open_setup():
            trouble.say(
                "Drishti couldn't open Setup. Check that Windows has a default browser, then open Drishti again."
            )

    hosted: brainhost.HostedBrain | None = None
    if not args.no_spawn:
        # Only when nothing answers on loopback and a brain shipped beside this program: the
        # step this removes is "start a brain in a terminal first", and it removes no other
        # caveat. A brain that will not come up keeps the page open rather than taking the
        # eye away - see `_start_the_brain`.
        hosted, gave_up = _start_the_brain(args, icon, setup_page, open_setup, brain_reading, brain_again, brain_quit)
        if gave_up:
            if setup_page is not None:
                close_setup()
                setup_page.stop()
            return trouble.EXIT_NO_BRAIN
        if hosted is not None:
            _register_stopper(hosted.stop)

    _say_missing_key(args)

    client = Client(
        args.url,
        mode=args.mode,
        dispatcher=dispatcher,
        platform=_platform(),
        seconds=lifetime(args, installed=_is_installed()),
        utterance=args.utterance,
        then=args.then,
        desktop_confirmations=not getattr(args, "unattended", False),
        report_windows_focus=True,
        frames=args.frames or None,
        target_app=args.target_app,
        on_consent=lambda asked: _show_consent(setup_page, open_setup),  # False: no surface, so say so
        auto_consent=args.mode in {"dry-run", "guide"},
    )
    setup_box["client"] = client
    # The panel's mode tab and the session are now one path: the press asks the session,
    # and the session's answer is what the panel paints.
    client_box[0] = client
    client.on_mode = icon.set_mode
    client.on_refused = icon.refuse
    # The microphone, once there is a session to send it to. The chord was installed
    # before this line, so a press before now had nothing to send to and dropped the take
    # rather than opening a device nobody was reading from.
    listening_box[0] = _listening(client, icon)
    # Armed before run() and before anything else that can raise: a windowed build
    # that dies on an exception shows a dialog and waits for a person, and the
    # process then outlives a deadline that was only ever armed inside run().
    client.arm_deadline()
    # The loop on a worker thread, the desktop on this one. A desktop line takes as long
    # as the desktop takes; a loop inside that call answers nothing, the session's
    # keepalive included, and the connection closes mid-line. The loop therefore runs
    # where it can always answer, and this thread carries the desktop calls out.
    outcome: dict[str, Any] = {}

    def run_the_loop() -> None:
        try:
            outcome["report"] = asyncio.run(_run_with_setup(client, setup_box))
        except BaseException as exc:  # carried to the main thread and answered there
            outcome["error"] = exc
        finally:
            desktop().stop()  # this thread is serving the desktop; let it finish

    loop_thread = threading.Thread(target=run_the_loop, name="drishti-loop", daemon=True)
    try:
        loop_thread.start()
        desktop().serve_here()
        loop_thread.join(20.0)
        if "error" in outcome:
            raise outcome["error"]
        report = cast("ClientReport", outcome["report"])
    except trouble.BrainTrouble as exc:
        # One sentence a person can act on, and a status a script can read. No type
        # name and no traceback: the person who double-clicked the exe is not reading
        # a stack, and the script only wants the number.
        #
        # On the panel when there is one. The sentence "start it with `drishti serve` and
        # check the address" is written for the person who double-clicked the exe, and a
        # console they never see is not where it belongs - the same shape as a chord Windows
        # refused, and the reason an installed client could fail with nothing on screen but
        # an eye that does nothing.
        if icon is not None:
            # Painted, AND said. The panel alone was the rule while a failure left the panel
            # up for a person to read; this path ends the process, so the panel goes with it
            # and a windowed build has no console behind it. The box is the one surface that
            # waits to be dismissed. Run 51049749027 exited 4 with no dialog, no marker and
            # nothing on screen, because this called the panel and returned.
            _report_failure(icon, exc.sentence, hold=0.0)
        if not trouble.has_stream():
            # A windowed build: the panel was painted and the process is about to take it
            # with it, and there is no console behind it, so the box is the only surface
            # that waits to be dismissed. Run 51049749027 exited 4 with no dialog, no
            # marker and nothing on screen, because this returned after the panel.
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
        if setup_page is not None:
            setup_page.stop()
        icon.close()
        close_setup()
    if setup_page is not None and report.done_titles:
        # A first task that finished is the first run succeeding, which is what the
        # page exists to get to. Nothing else is inferred from it: a session that
        # ended with no task done leaves the marker alone and the page comes back.
        setupmod.mark_seen()
    if args.mode == "dry-run" and report.session:
        # The first run that actually opens a session says what it is, in the product's
        # own word for the state, and says it once. It is said after the session rather
        # than before the connect so that a failed run says only why it failed, and so
        # that a check reading the output of a failure sees one line and not two.
        firstrun.say_planned_once(trouble.say)
    _log_exit(report)
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
