"""Run the 40-task desktop harness on a Windows machine and write one row per run.

    python -m evals.desktop.run --style all --reps 1 --out results/desktop.jsonl
    python -m evals.desktop.run --dry-run            # validate the task file, run nothing
    python -m evals.desktop.run --selfcheck          # prove every filesystem checker can fail

How a task runs: reset the starting state, hand the instruction to the shipped client,
wait for it to finish or hit the timeout, then run the task's checker against the
machine. A pass is the checker's, never the agent's word.

The client is launched with CLIENT_CMD. It is a template because the exact flags belong
to the client, not to this file: {instruction} is substituted and the process is expected
to exit when the task ends. On the runner this is the same `drishti` client the session
tests start, in background mode; if the flag names change, this constant is the only
place to change.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import shutil
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).parent
DESKTOP = pathlib.Path(os.path.expanduser("~")) / "Desktop"

CLIENT_CMD = [sys.executable, "-m", "drishti", "client", "--url", "{brain}",
              "--utterance", "{instruction}", "--mode", "drive", "--exit-when-done"]
BRAIN_URL = "ws://127.0.0.1:8765"

# Everything the tasks create. Reset removes it, so a run never inherits the last one's
# leftovers; a leftover file is the difference between a real pass and a free one.
CREATED = ["notes.txt", "journal.txt", "hello.txt", "name.txt", "undo.txt", "done.txt",
           "date.txt", "empty.txt", "draft.txt", "backup.txt"]
CREATED_DIRS = ["work"]
CREATED_GLOBS = ["work*.zip", "*.png", "*.jpg"]
KILL_ON_RESET = ["notepad.exe", "CalculatorApp.exe", "mspaint.exe", "Taskmgr.exe"]


def reset() -> None:
    for name in CREATED:
        (DESKTOP / name).unlink(missing_ok=True)
    for name in CREATED_DIRS:
        shutil.rmtree(DESKTOP / name, ignore_errors=True)
    for pattern in CREATED_GLOBS:
        for hit in DESKTOP.glob(pattern):
            hit.unlink(missing_ok=True)
    for exe in KILL_ON_RESET:
        subprocess.run(["taskkill", "/f", "/im", exe], capture_output=True)
    subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $null"], capture_output=True)


def drive(instruction: str, timeout: float) -> tuple[bool, float, str]:
    """Hand one instruction to the client. Returns (finished, seconds, detail)."""
    started = time.perf_counter()
    command = [part.format(brain=BRAIN_URL, instruction=instruction) for part in CLIENT_CMD]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, time.perf_counter() - started, "timeout"
    return True, time.perf_counter() - started, (done.stderr or done.stdout or "")[-400:]


def wilson(passed: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if total == 0:
        return (0.0, 0.0)
    p = passed / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    spread = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return (max(0.0, centre - spread), min(1.0, centre + spread))


def _clean_desktop() -> None:
    """The state every task starts from: nothing the tasks create is present."""
    for name in CREATED:
        (DESKTOP / name).unlink(missing_ok=True)
    for name in CREATED_DIRS:
        shutil.rmtree(DESKTOP / name, ignore_errors=True)
    for pattern in CREATED_GLOBS:
        for hit in DESKTOP.glob(pattern):
            hit.unlink(missing_ok=True)


def _build(spec: dict, wanted: bool) -> None:
    """Put the desktop into the state a checker must pass on, or must fail on."""
    try:
        from . import check as checker
    except ImportError:
        import check as checker

    kind = spec["kind"]
    path = spec.get("path")

    def write(rel: str, text: str) -> None:
        target = pathlib.Path(checker._path(rel))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    if kind == "file_exists":
        if wanted:
            write(path, "")
    elif kind == "dir_exists":
        if wanted:
            pathlib.Path(checker._path(path)).mkdir(parents=True, exist_ok=True)
    elif kind == "file_text_equals":
        if wanted:
            write(path, spec["equals"])
    elif kind == "file_text_contains":
        write(path, spec["text"] if wanted else "nothing of the sort")
    elif kind == "file_text_matches":
        write(path, "18-12-2026" if wanted else "no date here")
    elif kind == "file_gone":
        # Two things are being asserted: the file is gone, and the other one is there.
        if spec.get("and_exists") and wanted:
            write(spec["and_exists"], "")
        if not wanted:
            write(path, "")
    elif kind == "zip_exists":
        import zipfile

        target = pathlib.Path(checker._path(spec["glob"].replace("*", "selfcheck")))
        target.parent.mkdir(parents=True, exist_ok=True)
        if wanted:
            with zipfile.ZipFile(target, "w") as archive:
                archive.writestr("x.txt", "x")
        else:
            target.write_text("not an archive", encoding="utf-8")
    else:
        raise SystemExit(f"no self-check builder for {kind!r}")


SELF_CHECKABLE = ("file_exists", "dir_exists", "file_text_equals", "file_text_contains",
                  "file_text_matches", "file_gone", "zip_exists")


def selfcheck(tasks: list[dict]) -> int:
    """Prove every checker in both directions, each on an empty desktop.

    A checker that cannot fail is not a measurement, so each one is handed the state it
    forbids (it must fail) and the state it wants (it must pass), with the desktop
    cleaned before both halves. A checker that needs Windows is reported as not
    self-checkable here rather than counted as a pass.
    """
    try:
        from . import check as checker
    except ImportError:
        import check as checker

    failures = 0
    proved = 0
    skipped = 0
    for task in tasks:
        spec = task["check"]
        kind = spec["kind"]
        if kind not in SELF_CHECKABLE:
            skipped += 1
            continue
        for wanted, label in ((False, "forbidden"), (True, "wanted")):
            _clean_desktop()
            _build(spec, wanted)
            try:
                passed, detail = checker.check(spec)
            except checker.CheckerUnavailable as exc:
                print(f"{task['id']} {kind}: skipped, {exc}")
                skipped += 1
                break
            if wanted and not passed:
                print(f"{task['id']} {kind}: FAILED, did not pass on the state it wants ({detail})")
                failures += 1
            if not wanted and passed:
                print(f"{task['id']} {kind}: FAILED, passed on the state it forbids ({detail})")
                failures += 1
            if wanted:
                proved += 1
        _clean_desktop()
    print(f"selfcheck: {proved} checkers proved in both directions, {skipped} not self-checkable here, {failures} failures")
    return 1 if failures else 0


def selfcheck_windows() -> int:
    """Prove the Windows checkers in both directions, with real state on the runner.

    Starts Notepad, sets the clipboard and the volume, and asserts that each checker
    fails on the state it forbids and passes on the state it wants. This is the second
    gate, after --selfcheck, and it runs only on Windows.
    """
    try:
        from . import check as checker
    except ImportError:
        import check as checker

    if checker.user32 is None:
        print("not Windows: the Windows self-check does not apply here")
        return 0

    failures = 0

    def prove(label: str, spec_forbidden: dict, spec_wanted: dict, setup) -> None:
        nonlocal failures
        setup()
        time.sleep(1.5)
        passed, detail = checker.check(spec_forbidden)
        if passed:
            print(f"{label}: FAILED, passed on the state it forbids ({detail})")
            failures += 1
        passed, detail = checker.check(spec_wanted)
        if not passed:
            print(f"{label}: FAILED, did not pass on the state it wants ({detail})")
            failures += 1

    def start_notepad():
        subprocess.Popen(["notepad.exe"])

    prove("window_title_contains", {"kind": "window_title_contains", "text": "Nothing Has This Title"},
          {"kind": "window_title_contains", "text": "Notepad"}, start_notepad)

    def set_clipboard():
        subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value 'harness clipboard proof'"], capture_output=True)

    prove("clipboard_contains", {"kind": "clipboard_contains", "text": "not on the clipboard"},
          {"kind": "clipboard_contains", "text": "harness clipboard proof"}, set_clipboard)

    def set_volume():
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        "$w=New-Object -ComObject WScript.Shell; 1..50 | %{ $w.SendKeys([char]174) }"], capture_output=True)

    prove("volume_near", {"kind": "volume_near", "percent": 100, "tolerance": 3},
          {"kind": "volume_near", "percent": 0, "tolerance": 3}, set_volume)

    subprocess.run(["taskkill", "/f", "/im", "notepad.exe"], capture_output=True)
    print(f"windows selfcheck: {failures} failures")
    return 1 if failures else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default=str(HERE / "tasks.json"))
    ap.add_argument("--style", default="all", choices=["all", "english", "tenglish", "telugu"])
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--form", default="as-written", choices=["as-written", "latin"],
                    help="hand the planner the instruction as written, or romanised to Latin first")
    ap.add_argument("--romaniser", default="drishti.voice.romanise",
                    help="module with romanise(text) -> (text, stats), used by --form latin")
    ap.add_argument("--timeout", type=float, default=90.0)
    ap.add_argument("--out", default=str(HERE / "results" / "desktop.jsonl"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--selfcheck-windows", action="store_true")
    args = ap.parse_args()

    book = json.loads(pathlib.Path(args.tasks).read_text(encoding="utf-8"))
    tasks = book["tasks"]
    styles = ["english", "tenglish", "telugu"] if args.style == "all" else [args.style]

    if args.selfcheck:
        return selfcheck(tasks)

    if args.selfcheck_windows:
        return selfcheck_windows()

    if args.dry_run:
        print(f"{len(tasks)} tasks, {len(styles)} styles, {args.reps} repetition(s), {len(tasks)*len(styles)*args.reps} runs")
        for task in tasks:
            print(f"  {task['id']} [{task['group']:8}] {task['check']['kind']:24} {task['instruction']['english']}")
        return 0

    try:
        from . import check as checker
    except ImportError:
        import check as checker

    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    started_at = time.strftime("%Y-%m-%dT%H:%M:%S")
    rows = []
    for rep in range(1, args.reps + 1):
        for task in tasks:
            for style in styles:
                instruction = task["instruction"][style]
                if args.form == "latin":
                    module, _, name = args.romaniser.rpartition(".")
                    import importlib
                    instruction = importlib.import_module(module).__dict__[name](instruction)[0]
                reset()
                finished, seconds, detail = drive(instruction, args.timeout)
                passed, why = checker.check(task["check"])
                row = dict(rep=rep, task=task["id"], group=task["group"], style=style,
                           form=args.form, instruction=instruction, finished=finished, seconds=round(seconds, 1),
                           passed=bool(passed), check=task["check"], detail=why, client=detail)
                rows.append(row)
                with out.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                print(f"{task['id']} {style:8} {'PASS' if passed else 'fail'} {seconds:5.1f}s {why}", flush=True)

    total = len(rows)
    passed = sum(1 for r in rows if r["passed"])
    low, high = wilson(passed, total)
    summary = dict(tasks=len(tasks), styles=styles, reps=args.reps, runs=total, passed=passed,
                   success_rate=round(passed / total, 4) if total else None,
                   wilson_95=[round(low, 4), round(high, 4)],
                   median_seconds=sorted(r["seconds"] for r in rows)[total // 2] if total else None,
                   by_style={s: round(sum(1 for r in rows if r["style"] == s and r["passed"]) /
                                      max(1, sum(1 for r in rows if r["style"] == s)), 4) for s in styles},
                   form=args.form, started_at=started_at, finished_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
                   machine=os.environ.get("RUNNER_OS", os.name), client=" ".join(CLIENT_CMD))
    (out.parent / "desktop-summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
