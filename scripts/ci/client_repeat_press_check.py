"""Presses per attempt, counted by the window, over ten attempts at the same task.

The complaint this measures is a count, not a story: on the benchmark window a model wrote
the same press six times and the loop sent it six times, because the control looked the
same, the frame did not change, and nothing told the model the press had gone out. On a
real form six presses is six submissions. The loop now refuses a press it already ran in
this task when nothing changed, and `tests/test_engine_loop.py` pins the three cases
(same line twice with no change runs once; with a change in between it runs twice; a
different line on the same control is allowed).

What no run has printed is the number that rule exists to move: **presses per attempt**,
counted by the control itself rather than by anything the client says about its own work.
So this probe does the same task ten times against the probe window from
`client_screen_check.py`, whose button writes its own press count to a file beside its
state, and each attempt's plan is the six identical press lines the model wrote. The
number this prints is presses from the window's own count divided by attempts.

It is a measurement and not a gate: it exits 0 with the numbers it found, and 2 only when
the probe could not run at all. A number this exists to report cannot be allowed to
disappear behind a red step, and it must not go green because a threshold was set to
whatever today's number happened to be.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import client_press_named_control_check as press  # noqa: E402
import client_screen_check as csc  # noqa: E402

WINDOW = press.WINDOW
BUTTON = press.BUTTON
QUIET_BUTTON = "Press me quietly"

OK = 0
COULD_NOT_RUN = 2


def could_not_run(reason: str) -> None:
    """Exit with the code that means "the probe could not run", never a finding's 1."""
    print(f"the repeat-press probe could not run: {reason}", file=sys.stderr, flush=True)
    raise SystemExit(COULD_NOT_RUN)


def probe_handle(state: Path) -> int:
    """The probe button's own handle, which the window writes beside its state."""
    path = state.with_suffix(".handle")
    if not path.exists():
        could_not_run(f"the probe wrote no handle to {path}")
    try:
        return int(str(path.read_text(encoding="utf-8")).strip() or "0")
    except ValueError:
        could_not_run(f"the probe's handle file is not a number: {path}")


def plan_text(number: int, presses: int) -> str:
    """The plan the model wrote on the benchmark window: the same press line, six times."""
    return "\n".join([f"press #{number}"] * presses) + '\ndone "pressed the control"\n'


def cross_turn_plan(number: int, turns: int) -> str:
    """One reply per turn, alternating a press and a sentence, which the fake provider splits.

    `fake:` reads DRISHTI_FAKE_SCRIPT_FILE and treats `---` as the boundary between
    turns (`engine/provider/fake.py`), so this is the only way to make the planner press
    on one turn and again on the next with nothing between them. That is the case the
    bug actually was: a press that worked was reported unverified, so the next turn
    pressed the same control again.
    """
    replies = []
    for _ in range(turns):
        replies.append(f"press #{number}")
        replies.append('say "pressed the control"')
    replies.append('done "pressed the control"')
    return "\n---\n".join(replies) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", default="dist/drishti-client.exe")
    parser.add_argument("--port", type=int, default=8810)
    parser.add_argument("--attempts", type=int, default=10)
    parser.add_argument("--presses", type=int, default=6, help="identical plan lines per attempt")
    parser.add_argument(
        "--mode",
        choices=("one-turn", "cross-turn"),
        default="one-turn",
        help="one-turn: the six identical lines in a single turn; cross-turn: one press per turn",
    )
    parser.add_argument("--turns", type=int, default=6, help="press turns the cross-turn plan offers")
    parser.add_argument(
        "--control",
        choices=("visible", "quiet"),
        default="visible",
        help=(
            "visible: the probe's button, which changes the screen when pressed, so a repeat is a "
            "person pressing a stepper; quiet: the probe's other button, which counts and changes "
            "nothing, which is the shape the six-submissions complaint was"
        ),
    )
    args = parser.parse_args(argv)

    folder = Path(tempfile.mkdtemp(prefix="repeat-press-"))
    probe = csc.build_click_probe(folder)
    print(f"press probe built: {probe}", flush=True)
    state = folder / "repeat-probe"
    app = csc._start_probe(probe, state)
    brain = None
    try:
        if csc._probe_rect(state) is None:
            could_not_run("the probe never opened a window, so nothing could be pressed")
        rows = press.numbered_table(args.exe)
        wanted = BUTTON if args.control == "visible" else QUIET_BUTTON
        number = next((n for n, _role, title in rows if title.strip().lower() == wanted.lower()), 0)
        print(f"the client's numbered table: {rows}", flush=True)
        if not number:
            could_not_run(f"the reader's table carries no control called {wanted!r}")

        total = 0
        counted: list[int] = []
        for attempt in range(1, args.attempts + 1):
            print(f"attempt {attempt}: {press.bring_to_front(probe_handle(state))}", flush=True)
            time.sleep(0.5)
            before = press.count_in(state) if args.control == "visible" else csc._quiet_count(state)
            plan = folder / f"plan-repeat-{attempt}.txt"
            plan.write_text(
                plan_text(number, args.presses) if args.mode == "one-turn" else cross_turn_plan(number, args.turns),
                encoding="utf-8",
            )
            # A fresh port per attempt: a port the last brain has only just let go of
            # refuses the next bind, and that would read as a brain that never answered.
            port = args.port + attempt
            brain, _handle = csc.wes.start_brain(
                port, folder / f"brain-repeat-{attempt}.log", plan, provider=csc.wes.PROVIDER
            )
            host = csc.wes.wait_for_port(port, brain)
            if host is None:
                print(csc.tail(folder / f"brain-repeat-{attempt}.log", 3000), flush=True)
                could_not_run(f"the brain for attempt {attempt} never answered")
            run_folder = folder / f"run-{attempt}"
            run_folder.mkdir(exist_ok=True)
            code, _shot = csc.run_exe(
                args.exe,
                f"ws://{host}:{port}/v1/session",
                run_folder,
                target=WINDOW,
                utterance="press the button that counts its presses",
            )
            deadline = time.monotonic() + 5.0
            count = press.count_in if args.control == "visible" else csc._quiet_count
            after = count(state)
            while time.monotonic() < deadline and after == before:
                time.sleep(0.1)
                after = count(state)
            counted.append(after - before)
            total += after - before
            brain_text = (folder / f"brain-repeat-{attempt}.log").read_text(encoding="utf-8", errors="replace")
            handed = brain_text.count("line handed to the sink: verb=press")
            ended = next(
                (line.strip() for line in brain_text.splitlines() if "engine: loop ended" in line), "no loop-ended line"
            )
            offered = args.presses if args.mode == "one-turn" else args.turns
            print(
                f"attempt {attempt}: the window counted {after - before} press(es) on the {args.control} control "
                f"for a plan offering "
                f"{offered} press line(s) in {args.mode} mode; the loop handed {handed} press line(s) to the sink; "
                f"client exited {code}",
                flush=True,
            )
            print(f"attempt {attempt}: {ended[:300]}", flush=True)
            brain.terminate()
            brain.wait(timeout=30)
            brain = None

        print(
            f"presses per attempt: {total / args.attempts:.2f} over {args.attempts} attempts ({args.mode})",
            flush=True,
        )
        print(f"presses per attempt, every attempt: {counted}", flush=True)
        return OK
    finally:
        if brain is not None:
            brain.terminate()
        app.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
