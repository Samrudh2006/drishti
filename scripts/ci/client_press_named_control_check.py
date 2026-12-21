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


def numbered_table(exe: str, timeout: float = 120.0) -> list[tuple[int, str, str]]:
    """The client's own numbered table: `(number, role, title)` for every row.

    `--click-table` is the client's own reader printing the table it sends, numbers and
    all. `--drishti-elements` answers the same window without a number, so a plan built
    from it names whatever the enumeration happens to give - and run 50614158794 posted
    `press #2` at a text label because the client numbers a window, a label and then a
    button, where the other read listed the button second. The number in the plan has to
    be the number the session's table gives, which is this one.
    """
    process = subprocess.run(  # noqa: S603 - fixed argv
        [exe, "--click-table"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    rows: list[tuple[int, str, str]] = []
    for line in (process.stdout or "").splitlines():
        if not line.startswith("click-table: #"):
            continue
        body = line.split("click-table: #", 1)[1]
        number, _, rest = body.partition(" ")
        role = ""
        if rest.startswith("role="):
            role = rest[5:].split(" ", 1)[0]
        title = ""
        if "title='" in rest:
            title = rest.split("title='", 1)[1].split("'", 1)[0]
        try:
            rows.append((int(number), role, title))
        except ValueError:
            continue
    return rows


def probe_button_rect(exe: str, name: str, timeout: float = 120.0) -> list[int]:
    """The button's box as the element helper reports it, for the point measurement."""
    process = subprocess.run(  # noqa: S603 - fixed argv
        [exe, "--drishti-elements"],
        input=json.dumps({"op": "read", "title": WINDOW}) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    for line in (process.stdout or "").splitlines():
        if not line.strip().startswith("{"):
            continue
        try:
            reply = json.loads(line)
        except json.JSONDecodeError:
            continue
        for element in reply.get("elements") or []:
            if str(element.get("name") or "").strip().lower() == name.lower():
                rect = element.get("rect")
                if isinstance(rect, list) and len(rect) == 4:
                    return [int(v) for v in rect]
    return []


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

        rows = numbered_table(args.exe)
        print(f"the client's numbered table: {rows}", flush=True)
        number = next((n for n, role, title in rows if title.strip().lower() == BUTTON.lower()), 0)
        print(f"the client's table carries {len(rows)} rows", flush=True)
        if not number:
            return _fail([f"the reader's table carries no control called {BUTTON!r}, so a plan cannot name it"])

        # WHERE THE POINT IS, AND WHAT IS UNDER IT. Run 50612731489 posted the press and
        # the window counted nothing; the class in the sink's answer
        # (`WindowsForms10.Window...`) is the form's, not a button's, so the question is
        # whether the point is over the button at all. The class name answers it: a
        # WinForms button starts `WindowsForms10.BUTTON`.
        rect = probe_button_rect(args.exe, BUTTON)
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
        # The client's own stdout, which is where the element press says which box it used
        # and which point it produced. `run_exe` writes it to a file in the run folder, so
        # a line printed by the client is invisible in the job log unless it is printed
        # again here - run 50615521265 added the line and showed none of it.
        # The WHOLE file, not its tail: run 50616121963 printed a tail and the line was
        # not in it, and the question this answers is whether the line exists at all.
        client_out = run_folder / "client.out"
        whole = client_out.read_text(encoding="utf-8", errors="replace") if client_out.exists() else ""
        print(f"client.out is {len(whole)} characters; every line that names an element press:", flush=True)
        rows = [row for row in whole.splitlines() if "element press" in row]
        for row in rows:
            print(f"client: {row}", flush=True)
        if not rows:
            print("client: NO element-press line at all", flush=True)
        # THE CLIENT'S OWN LOG. Run 50736491453 sent `press #2`, the window counted
        # nothing, the client printed nothing, and the job log could not say whether the
        # line arrived, what number the client resolved, or what it did with it. That is
        # the symptom reported as a cause. The client is given a --log path below; its
        # tail goes in the job log whether the check passes or fails, because the next
        # person to read a red here needs the client's answer, not the window's.
        for name in ("client.log", "client.err"):
            path = run_folder / name
            text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
            tail = "\n".join(text.splitlines()[-60:])
            print(f"--- {name}: {len(text)} characters, last 60 lines ---\n{tail}", flush=True)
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
