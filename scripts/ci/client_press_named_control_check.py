"""Press a control by its element number, from a plan, and let the window count the press.

The by-name press is already proved three ways (`client_click_by_name_check.py`), but that
path is the client resolving a name the script handed it. What no run has proved is the
planner's own element lane: a plan line that names a control (`press #N`), carried by the
packaged client, landing on the control the table named. That is the line the engine tells
the model to prefer, and nothing has ever watched it work end to end.

So: the probe window from `client_screen_check.py` (a WinForms form titled
`drishti-click-probe` with one button, `Press me`, which writes its own press count to a
file beside its state), the packaged client reading that window's element table, and a
scripted plan that is one line - `press #N` for the number the reader gave the button.
The brain is in the loop; the client's `--click-name` path is not used anywhere here.

The count is read from the window's own file, not from the client's answer about itself,
and the check fails when it does not move: a press that lands nowhere cannot pass.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import client_screen_check as csc  # noqa: E402

WINDOW = "drishti-click-probe"
BUTTON = "Press me"


def read_table(exe: str, title: str, timeout: float = 120.0) -> dict:
    """The element table the packaged client's reader gives for `title`."""
    process = subprocess.Popen(  # noqa: S603 - fixed argv
        [exe, "--drishti-elements"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    request = json.dumps({"op": "read", "title": title})
    try:
        out, err = process.communicate(request + "\n", timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        raise SystemExit("the element helper did not answer within its deadline") from None
    line = next((row for row in (out or "").splitlines() if row.strip().startswith("{")), "")
    if not line:
        raise SystemExit(f"the element helper answered nothing; stderr: {(err or '')[-600:]}")
    reply = json.loads(line)
    if not reply.get("ok"):
        raise SystemExit(f"the element helper refused the read: {reply.get('message') or reply}")
    return reply


def control_named(reply: dict, name: str) -> tuple[int, dict]:
    """The number the reader gave the control called `name`, and the element itself."""
    for index, element in enumerate(reply.get("elements") or [], 1):
        shown = str(element.get("name") or "")
        if shown.strip().lower() == name.strip().lower():
            return int(element.get("n") or index), dict(element)
    return 0, {}


def plan_text(number: int) -> str:
    """One element line and a done: the plan this check exists for."""
    return f'press #{number}\ndone "pressed the named control"\n'


def bring_to_front(handle: int) -> str:
    """Put the probe's window in front, and say what Windows answered.

    The session's element table is the FRONT window's table, so the window the plan
    numbers must be the window in front when the client connects. The `--drishti-elements`
    read names its window explicitly, which is why it can find the button while the
    session's #2 was something else in the same form - the press was then posted to the
    form and the button never counted it (run 50613443935).
    """
    if not handle:
        return "no window handle to raise"
    try:
        import ctypes

        user32 = ctypes.windll.user32
        root = user32.GetAncestor(handle, 2)  # GA_ROOT
        user32.ShowWindow(root, 9)  # SW_RESTORE
        raised = bool(user32.SetForegroundWindow(root))
        return f"raised hwnd={root:#x}: {raised}"
    except Exception as exc:  # pragma: no cover - a Windows call
        return f"could not raise the probe window: {type(exc).__name__}: {exc}"


def count_in(state: Path) -> int:
    path = state.with_suffix(".count")
    if not path.exists():
        return 0
    try:
        return int(str(path.read_text(encoding="utf-8")).strip() or "0")
    except ValueError:
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", default="dist/drishti-client.exe")
    parser.add_argument("--port", type=int, default=8796)
    args = parser.parse_args(argv)

    folder = Path(tempfile.mkdtemp(prefix="press-named-"))
    problems: list[str] = []

    probe = csc.build_click_probe(folder)
    print(f"press probe built: {probe}", flush=True)
    state = folder / "press-probe"
    app = csc._start_probe(probe, state)
    brain = None
    try:
        rect = csc._probe_rect(state)
        if rect is None:
            return _fail(["the probe never opened a window, so nothing could be pressed"])

        reply = read_table(args.exe, WINDOW)
        number, control = control_named(reply, BUTTON)
        shown = [(e.get("n"), e.get("role"), e.get("name")) for e in reply.get("elements") or []]
        print(f"the reader gave {len(shown)} elements: {shown}", flush=True)
        if not number:
            return _fail([f"the reader's table carries no control called {BUTTON!r}, so a plan cannot name it"])

        # WHERE THE POINT IS, AND WHAT IS UNDER IT. Run 50612731489 posted the press and
        # the window counted nothing; the class in the sink's answer
        # (`WindowsForms10.Window...`) is the form's, not a button's, so the question is
        # whether the point is over the button at all. The class name answers it: a
        # WinForms button starts `WindowsForms10.BUTTON`.
        rect = control.get("rect") or []
        if len(rect) == 4:
            cx, cy = int(rect[0]) + int(rect[2]) // 2, int(rect[1]) + int(rect[3]) // 2
            under, klass, pid = csc.window_at_point(cx, cy)
            handle_path = state.with_suffix(".handle")
            button_handle = 0
            if handle_path.exists():
                try:
                    button_handle = int(str(handle_path.read_text(encoding="utf-8")).strip() or "0")
                except ValueError:
                    button_handle = 0
            print(
                f"the control's rect is {rect}, its centre ({cx},{cy}); the window at that point is "
                f"hwnd={under:#x} class={klass!r} pid={pid}; the probe's button is hwnd={button_handle:#x}",
                flush=True,
            )
            if "BUTTON" not in klass.upper():
                problems.append(
                    f"the element's centre ({cx},{cy}) is not over a button: the window there is "
                    f"class={klass!r}, so a press at that point cannot reach the control the plan named"
                )

        handle_path = state.with_suffix(".handle")
        button_handle = 0
        if handle_path.exists():
            try:
                button_handle = int(str(handle_path.read_text(encoding="utf-8")).strip() or "0")
            except ValueError:
                button_handle = 0
        print(f"the probe's window: {bring_to_front(button_handle)}", flush=True)
        time.sleep(1.0)

        before = count_in(state)
        plan = folder / "plan-press.txt"
        plan.write_text(plan_text(number), encoding="utf-8")
        print(f"the plan is: {plan_text(number).splitlines()}", flush=True)

        brain, _handle = csc.wes.start_brain(args.port, folder / "brain-press.log", plan, provider=csc.wes.PROVIDER)
        host = csc.wes.wait_for_port(args.port, brain)
        if host is None:
            print(csc.tail(folder / "brain-press.log", 3000), flush=True)
            return _fail(["the brain for the press run never answered"])
        address = f"ws://{host}:{args.port}/v1/session"
        run_folder = folder / "press-run"
        run_folder.mkdir(exist_ok=True)
        # The app the client acts in is the probe, not the default Notepad: run 50612116569
        # carried the plan into Notepad's table and the engine refused it with "element 2 is
        # not in the table this turn was shown" - the right refusal for the wrong window.
        code, _shot = csc.run_exe(args.exe, address, run_folder, target=WINDOW)
        print(f"client exited with {code}", flush=True)
        time.sleep(2.0)
        after = count_in(state)
        print(f"the window counted {after} press(es); it had counted {before} before the run", flush=True)
        if after <= before:
            problems.append(
                f"the window's own count did not move ({before} -> {after}): the plan line "
                f"`press #{number}` did not reach the control it named"
            )
        if after != before + 1:
            problems.append(f"the window counted {after - before} presses for one plan line, not one")
        if problems:
            print(csc.tail(folder / "brain-press.log", 3000), flush=True)
    finally:
        if brain is not None:
            brain.terminate()
        app.terminate()
    return _fail(problems) if problems else 0


def _fail(problems: list[str]) -> int:
    for problem in problems:
        print(f"FAIL: {problem}", flush=True)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
