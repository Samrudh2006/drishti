"""Run the 40-task desktop harness and write one row per run.

    python -m evals.desktop.run --style all --reps 1 --out results/desktop.jsonl
    python -m evals.desktop.run --dry-run            # validate the book, run nothing
    python -m evals.desktop.run --selfcheck          # prove every filesystem checker can fail
    python -m evals.desktop.run --selfcheck-windows  # prove the desktop checkers on this machine
    python -m evals.desktop.run --human --style english   # a person does the same tasks

How a task runs: reset the desktop, put the task's own starting state in place, take a
baseline of the window list, hand the instruction to the shipped client, wait for the
task to end or the deadline to pass, then run the task's checker against the machine. A
pass is the checker's, never the agent's word, and the row keeps both - the check's
sentence and what the client itself said - so a reader can see the difference.

The client is the thing a person installs: `drishti-client.exe`, started the way the
Start menu starts it, driven through its own first-run page (`api/say`, `api/state`).
That page is how the product already measures install-to-first-task, so the harness
drives the same door rather than a second one built for testing. `--client-cmd` runs
`python -m drishti client` instead, for a machine with no built exe; `--brain-url` then
says where its brain is.

Three spoken styles, one meaning: the same request said in plain English, in the
romanised Telugu-English this user actually talks in, and in Telugu script. `--form
latin` additionally romanises the Telugu script before it is handed over, which is the
two-dispatch question about the planner rather than an argument about which is right.

What a run does not prove is in `RESULTS.md`: this is a runner or a person's machine,
not a person's laptop; the instruction is typed, not spoken, so no recogniser is in the
number; and the fixture pages are ours, so the browser tasks measure control identity
and the loop rather than the open web.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
ROOT = HERE.parents[1]

CLIENT_EXE = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs" / "Drishti" / "drishti-client.exe"
BROWSERS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)
TERMINAL = ("done", "unverified", "stopped", "abandoned", "failed", "planned")
RUNNING = ("queued", "active")


# --------------------------------------------------------------------- the fixture
PAGES = {
    "links": (
        "<!doctype html><html><head><meta charset='utf-8'><title>Harness links</title></head>"
        "<body style='font:20px sans-serif;padding:40px'>"
        "<h1>Harness links</h1><p><a href='page2.html' id='two'>Go to page two</a></p>"
        "</body></html>"
    ),
    "page2": (
        "<!doctype html><html><head><meta charset='utf-8'><title>Page two</title></head>"
        "<body style='font:20px sans-serif;padding:40px'><h1>Page two</h1></body></html>"
    ),
    "hop": (
        "<!doctype html><html><head><meta charset='utf-8'><title>Harness links</title>"
        "<script>setTimeout(function(){location.href='page2.html';}, 1200);</script></head>"
        "<body style='font:20px sans-serif;padding:40px'><h1>Harness links</h1>"
        "<p>this page moves to page two on its own</p></body></html>"
    ),
    "form": (
        "<!doctype html><html><head><meta charset='utf-8'><title>Harness form</title></head>"
        "<body style='font:20px sans-serif;padding:40px'><h1>Search</h1>"
        "<form id='f'><input id='q' name='q' aria-label='Search' style='font:18px sans-serif'>"
        "<button type='submit'>Search</button></form>"
        "<script>document.getElementById('f').onsubmit=function(e){e.preventDefault();"
        "document.title='Results for '+document.getElementById('q').value;return false;};</script>"
        "</body></html>"
    ),
    "buttons": (
        "<!doctype html><html><head><meta charset='utf-8'><title>Harness buttons</title></head>"
        "<body style='font:20px sans-serif;padding:40px'><h1>Three controls, one word</h1>"
        "<p><button onclick=\"document.title='Saved by Save'\">Save</button> "
        "<button onclick=\"document.title='Saved by Save as'\">Save as</button> "
        "<button onclick=\"document.title='Saved by Save all'\">Save all</button></p>"
        "</body></html>"
    ),
}


def browser() -> str:
    for candidate in BROWSERS:
        if Path(candidate).is_file():
            return candidate
    return "chrome.exe"


# --------------------------------------------------------------------- the client
class Client:
    """The installed client, driven through its own first-run page."""

    def __init__(
        self,
        exe: Path | None,
        log: Path,
        home: Path,
        seconds: float = 7200.0,
        command: list[str] | None = None,
    ) -> None:
        self.exe = exe
        self.command = command
        self.log = log
        self.home = home
        self.seconds = seconds
        self.process: subprocess.Popen[bytes] | None = None
        self.url = ""

    def start(self, page_timeout: float) -> str:
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.log.unlink(missing_ok=True)
        if self.command:
            argv = [*self.command, "--log", str(self.log), "--seconds", str(self.seconds)]
        else:
            if self.exe is None or not Path(self.exe).is_file():
                raise SystemExit(f"the client is not at {self.exe}; pass --client-exe or --client-cmd")
            argv = [str(self.exe), "--log", str(self.log), "--seconds", str(self.seconds)]
        # A fresh home per run: the person's own notes, queue and settings are not part of
        # the measurement, and the first-run page is only served by a first run. A key in
        # the environment still reaches the brain, because the client passes it on.
        self.home.mkdir(parents=True, exist_ok=True)
        environment = dict(os.environ)
        environment["DRISHTI_HOME"] = str(self.home)
        environment["DRISHTI_DATA_DIR"] = str(self.home / "data")
        self.process = subprocess.Popen(
            argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=environment
        )
        deadline = time.monotonic() + page_timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise SystemExit(f"the client exited {self.process.returncode} before it served a page")
            self.url = page_url_from_log(self.log)
            if self.url:
                return self.url
            time.sleep(0.5)
        raise SystemExit(f"no first-run page answered within {page_timeout:.0f} s")

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.process.kill()

    def state(self) -> dict[str, Any]:
        return state_of(get(self.url))

    def pull_model(self, timeout: float) -> tuple[bool, float, str]:
        """Press the page's own download button and wait for it. Returns (ready, seconds, why)."""
        started = time.perf_counter()
        self.post("api/pull", {})
        deadline = started + timeout
        while time.perf_counter() < deadline:
            pull = self.state().get("pull") or {}
            state = str(pull.get("state") or "idle")
            if state == "done":
                return True, round(time.perf_counter() - started, 1), ""
            if state == "failed":
                return False, round(time.perf_counter() - started, 1), str(pull.get("error") or "the download failed")
            time.sleep(3.0)
        return False, round(time.perf_counter() - started, 1), f"the model download did not finish in {timeout:.0f} s"

    def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        return post(self.url, path, body)

    def say(self, text: str, timeout: float) -> dict[str, Any]:
        """Hand one instruction over, and wait until the task it made has ended."""
        before = last_key(self.state())
        started = time.perf_counter()
        answer = self.post("api/say", {"text": text})
        if not answer.get("accepted"):
            return {"finished": False, "seconds": round(time.perf_counter() - started, 1),
                    "state": answer.get("state") or {}, "why": str(answer.get("error") or "not accepted")}
        seen_running = False
        deadline = started + timeout
        while time.perf_counter() < deadline:
            state = self.state()
            key = last_key(state)
            if key and key[1] in RUNNING:
                seen_running = True
            elif key and (seen_running or key != before) and key[1] in TERMINAL:
                return {"finished": True, "seconds": round(time.perf_counter() - started, 1), "state": state, "why": ""}
            time.sleep(0.4)
        return {"finished": False, "seconds": round(time.perf_counter() - started, 1), "state": self.state(),
                "why": f"no task ended within {timeout:.0f} s"}


def page_url_from_log(log: Path) -> str:
    if not log.is_file():
        return ""
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        if "first-run page:" in line and "127.0.0.1" in line:
            return line.split("first-run page:", 1)[1].strip()
    return ""


def state_of(payload: dict[str, Any]) -> dict[str, Any]:
    inner = payload.get("state")
    return inner if isinstance(inner, dict) else payload


def last_key(state: dict[str, Any]) -> tuple[str, str] | None:
    tasks = (state.get("task") or {}).get("tasks") or []
    if not tasks:
        return None
    last = tasks[-1] if isinstance(tasks[-1], dict) else {}
    return (str(last.get("title", "")), str(last.get("state", "")))


def get(url: str) -> dict[str, Any]:
    with urllib.request.urlopen(url.rstrip("/") + "/api/state", timeout=30) as answer:  # noqa: S310 - loopback
        return json.loads(answer.read() or b"{}")


def post(url: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        url.rstrip("/") + "/" + path,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310 - loopback
        return json.loads(answer.read() or b"{}")


# --------------------------------------------------------------------- the desktop
def roots_for(out: Path, work: Path) -> dict[str, str]:
    desktop = Path(os.path.expanduser("~")) / "Desktop"
    return {"out": str(out), "work": str(work), "desktop": str(desktop)}


def reset(book: dict[str, Any], roots: dict[str, str]) -> None:
    """The state every task starts from, taken from the book's own reset block."""
    from . import check as checker

    for image in book.get("reset", {}).get("kill", []):
        subprocess.run(["taskkill", "/f", "/im", str(image)], capture_output=True, check=False)
    for raw in book.get("reset", {}).get("remove", []):
        path = Path(str(checker.resolve(raw, roots)))
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
    Path(roots["out"]).mkdir(parents=True, exist_ok=True)
    Path(roots["work"]).mkdir(parents=True, exist_ok=True)


def apply_setup(steps: list[dict[str, Any]], roots: dict[str, str]) -> None:
    """Put the task's starting state in place with the operating system, not the product."""
    from . import check as checker

    for raw in steps or []:
        step = checker.resolve(raw, roots)
        kind = str(step.get("kind", ""))
        if kind == "open":
            subprocess.Popen([str(step["app"])], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(float(step.get("wait", 2.0)))
        elif kind == "write":
            path = Path(str(step["path"]))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(str(step["text"]), encoding="utf-8")
        elif kind == "page":
            name = str(step["name"])
            target = Path(roots["work"]) / f"{name}.html"
            target.write_text(PAGES[name], encoding="utf-8")
        elif kind == "browse":
            page = Path(roots["work"]) / f"{step['page']}.html"
            args = [browser(), "--no-first-run", "--no-default-browser-check", page.as_uri()]
            if step.get("new_tab"):
                args = [browser(), "--no-first-run", page.as_uri()]
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(float(step.get("wait", 4.0)))
        elif kind == "uia_type":
            if sys.platform == "win32":
                checker._powershell(  # noqa: SLF001 - the same reader the checker uses
                    str(checker.UIA_SCRIPT),
                    ["-Window", str(step["window"]), "-Mode", "type", "-Text", str(step["text"]), "-Json"],
                )
            time.sleep(0.8)
        else:
            raise SystemExit(f"no setup step named {kind!r}")


def baseline_windows() -> int:
    from . import check as checker

    try:
        return len(checker.window_titles())
    except checker.CheckerUnavailable:
        return 0


# --------------------------------------------------------------------- the run
def wilson(passed: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if total == 0:
        return (0.0, 0.0)
    p = passed / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    spread = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return (max(0.0, centre - spread), min(1.0, centre + spread))


def machine() -> dict[str, Any]:
    """What a reader needs to judge the numbers, and nothing that identifies a person."""
    screen = ""
    if sys.platform == "win32":
        try:
            import ctypes

            user32 = ctypes.windll.user32
            screen = f"{user32.GetSystemMetrics(0)}x{user32.GetSystemMetrics(1)}"
        except Exception:
            screen = "unreadable"
    commit = ""
    try:
        commit = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=20, check=False,
        ).stdout.strip()
    except Exception:
        commit = ""
    return {
        "platform": platform.platform(),
        "processor": platform.processor() or platform.machine(),
        "cores": os.cpu_count(),
        "ram_gb": round(ram_gb(), 1) if ram_gb() else None,
        "screen": screen,
        "python": platform.python_version(),
        "commit": commit,
        "where": "a Windows runner" if os.environ.get("RUNNER_OS") else "this machine",
    }


def ram_gb() -> float | None:
    try:
        if sys.platform == "win32":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("length", ctypes.c_ulong), ("memory_load", ctypes.c_ulong),
                    ("total", ctypes.c_ulonglong), ("available", ctypes.c_ulonglong),
                    ("total_page", ctypes.c_ulonglong), ("available_page", ctypes.c_ulonglong),
                    ("total_virtual", ctypes.c_ulonglong), ("available_virtual", ctypes.c_ulonglong),
                    ("available_extended", ctypes.c_ulonglong),
                ]

            status = MemoryStatus()
            status.length = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return status.total / (1024**3)
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / (1024**3)
    except Exception:
        return None


def selfcheck(tasks: list[dict[str, Any]], roots: dict[str, str]) -> int:
    """Prove every filesystem checker in both directions, each on a clean folder.

    A checker that cannot fail is not a measurement, so each one is handed the state it
    forbids (it must fail) and the state it wants (it must pass). A desktop checker is
    reported as not provable here rather than counted as a pass; `--selfcheck-windows`
    is where those are proved.
    """
    from . import check as checker

    failures = 0
    proved = 0
    skipped = 0
    for task in tasks:
        for spec in specs_of(task):
            kind = str(spec.get("kind", ""))
            if kind in checker.DESKTOP_ONLY:
                skipped += 1
                continue
            if kind not in checker.BUILDABLE:
                print(f"{task['id']} {kind}: no builder, not proved")
                skipped += 1
                continue
            for wanted, _label in ((False, "forbidden"), (True, "wanted")):
                reset({"reset": {"kill": [], "remove": ["${out}", "${work}"]}}, roots)
                checker.build(spec, wanted, roots)
                try:
                    passed, detail = checker.check(spec, roots)
                except checker.CheckerUnavailable as exc:
                    print(f"{task['id']} {kind}: not answerable here ({exc})")
                    skipped += 1
                    break
                if wanted and not passed:
                    print(f"{task['id']} {kind}: FAILED, did not pass on the state it wants ({detail})")
                    failures += 1
                if not wanted and passed:
                    print(f"{task['id']} {kind}: FAILED, passed on the state it forbids ({detail})")
                    failures += 1
            else:
                proved += 1
    print(f"selfcheck: {proved} checkers proved in both directions, {skipped} not provable here, {failures} failures")
    return 1 if failures else 0


def selfcheck_windows() -> int:
    """Prove the desktop checkers in both directions, with real state on this machine."""
    from . import check as checker

    if sys.platform != "win32":
        print("not Windows: the desktop self-check does not apply here")
        return 0

    failures = 0

    def prove(label: str, forbidden: dict[str, Any], wanted: dict[str, Any], setup) -> None:
        nonlocal failures
        setup()
        time.sleep(2.5)
        passed, detail = checker.check(forbidden)
        if passed:
            print(f"{label}: FAILED, passed on the state it forbids ({detail})")
            failures += 1
        passed, detail = checker.check(wanted)
        if not passed:
            print(f"{label}: FAILED, did not pass on the state it wants ({detail})")
            failures += 1

    def notepad() -> None:
        subprocess.run(["taskkill", "/f", "/im", "notepad.exe"], capture_output=True, check=False)
        subprocess.Popen(["notepad.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    prove(
        "window_title_contains",
        {"kind": "window_title_contains", "text": "Nothing Has This Title"},
        {"kind": "window_title_contains", "text": "Notepad"},
        notepad,
    )
    prove(
        "window_title_absent",
        {"kind": "window_title_absent", "text": "Notepad"},
        {"kind": "window_title_absent", "text": "Nothing Has This Title"},
        notepad,
    )
    prove(
        "process_running_any",
        {"kind": "process_running_any", "images": ["notepad-typo.exe"]},
        {"kind": "process_running_any", "images": ["notepad.exe"]},
        notepad,
    )

    def typed() -> None:
        notepad()
        time.sleep(2.0)
        checker._powershell(  # noqa: SLF001
            str(checker.UIA_SCRIPT), ["-Window", "Notepad", "-Mode", "type", "-Text", "harness uia proof", "-Json"]
        )

    prove(
        "uia_value_equals",
        {"kind": "uia_value_equals", "window": "Notepad", "equals": "something nobody typed"},
        {"kind": "uia_value_equals", "window": "Notepad", "equals": "harness uia proof"},
        typed,
    )

    def calculator() -> None:
        subprocess.Popen(["calc.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    prove(
        "uia_any_contains",
        {"kind": "uia_any_contains", "window": "Calculator", "text": "987654"},
        {"kind": "uia_any_contains", "window": "Calculator", "text": "0"},
        calculator,
    )

    def clipboard() -> None:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value 'harness clipboard proof'"],
            capture_output=True, check=False,
        )

    prove(
        "clipboard_equals",
        {"kind": "clipboard_equals", "text": "not on the clipboard"},
        {"kind": "clipboard_equals", "text": "harness clipboard proof"},
        clipboard,
    )

    def two_windows() -> None:
        notepad()
        time.sleep(1.5)
        subprocess.Popen(["calc.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    prove(
        "foreground_title_contains",
        {"kind": "foreground_title_contains", "text": "Notepad"},
        {"kind": "foreground_title_contains", "text": "Calculator"},
        two_windows,
    )

    for image in ("notepad.exe", "CalculatorApp.exe", "Calculator.exe"):
        subprocess.run(["taskkill", "/f", "/im", image], capture_output=True, check=False)
    print(f"windows selfcheck: {failures} failures")
    return 1 if failures else 0


def specs_of(task: dict[str, Any]) -> list[dict[str, Any]]:
    check = task.get("check")
    if isinstance(check, dict):
        return [check]
    return [spec for spec in check or [] if isinstance(spec, dict)]


def instruction_for(
    task: dict[str, Any], style: str, form: str, romaniser: str = "drishti.voice.romanise"
) -> str:
    text = str(task["instruction"][style])
    if form == "latin":
        import importlib

        module, _, name = romaniser.rpartition(".")
        text = importlib.import_module(module).__dict__[name](text)[0]
    return text


def headline(summary: dict[str, Any]) -> str:
    """The line a person quotes: how much of it worked, and the commonest reason it did not.

    One sentence, because a harness that reports a verdict and nothing else leaves the
    reader to work out what to do next. Counted from the rows rather than from the task
    list, so a run that was cut short says what it actually ran.
    """
    ran = [row for row in summary["rows"] if not row.get("skipped")]
    passed = [row for row in ran if row.get("passed")]
    instructions = len(ran)
    if not instructions:
        return "no task ran, so this run says nothing about the product"
    commonest = ""
    counts: dict[str, int] = {}
    for row in ran:
        if row.get("passed"):
            continue
        reason = _reason(row)
        counts[reason] = counts.get(reason, 0) + 1
    if counts:
        reason, count = max(counts.items(), key=lambda item: (item[1], item[0]))
        commonest = f"; the commonest failure is {reason!r} ({count} of {len(ran) - len(passed)})"
    return f"{len(passed)} of {instructions} instructions completed{commonest}"


def _reason(row: dict[str, Any]) -> str:
    """A failure in the fewest words that still say what to fix.

    The check's own sentence, cut at the first clause: the detail carries what was read,
    which belongs in the improvement list rather than in a count.
    """
    detail = str(row.get("detail") or "").strip()
    if not detail:
        return "failed with no sentence"
    head = detail.split(". ")[0].strip()
    return head[:90]


def improvements(summary: dict[str, Any]) -> list[dict[str, Any]]:
    """The failures as a ranked work list, most tasks unblocked first.

    Grouped by task family and ranked by how many tasks in the family fail, because the
    most valuable fix is the one that unblocks the most tasks - not the one that is most
    interesting. Each entry carries the task, the check that failed, what the check read,
    and what would have to change, so a red run is a list of work rather than a verdict.
    """
    families: dict[str, dict[str, Any]] = {}
    for row in summary["rows"]:
        if row.get("passed") or row.get("skipped"):
            continue
        family = str(row.get("group") or "ungrouped")
        entry = families.setdefault(
            family, {"family": family, "tasks": [], "reasons": {}, "example": row}
        )
        entry["tasks"].append(str(row.get("task") or "?"))
        reason = _reason(row)
        entry["reasons"][reason] = entry["reasons"].get(reason, 0) + 1
    ranked = sorted(
        families.values(),
        key=lambda entry: (len(entry["tasks"]), entry["family"]),
        reverse=True,
    )
    out: list[dict[str, Any]] = []
    for entry in ranked:
        reason, count = max(entry["reasons"].items(), key=lambda item: (item[1], item[0]))
        row = entry["example"]
        out.append(
            {
                "family": entry["family"],
                "tasks": sorted(entry["tasks"]),
                "count": len(entry["tasks"]),
                "check": str(row.get("detail") or "")[:300],
                "reason": reason,
                "reason_count": count,
                "what_would_change": _what_would_change(row),
            }
        )
    return out


def _what_would_change(row: dict[str, Any]) -> str:
    """The next step, from what the row already carries: the errors, else the check."""
    errors = [str(item.get("message") or item) for item in (row.get("errors") or []) if item]
    if errors:
        return f"the run's own error says: {errors[0][:200]}"
    specs = row.get("check") or []
    if specs:
        first = specs[0]
        return (
            f"the check {first.get('kind', '?')} on {first.get('path', first.get('what', '?'))} "
            "did not hold on what the run left behind"
        )
    return "the task did not finish, so the step to change is the one before the check"


def report_markdown(summary: dict[str, Any]) -> str:
    """The results table as markdown, so a results file can be generated rather than typed."""
    lines = [
        "| what | value |",
        "| --- | --- |",
        f"| runs | {summary['runs']} |",
        f"| passed | {summary['passed']} |",
        f"| success | {summary['success_rate']} |",
        f"| 95% interval (Wilson) | {summary['wilson_95'][0]} to {summary['wilson_95'][1]} |",
        f"| median wall time | {summary['median_seconds']} s |",
        f"| machine | {summary['machine']['platform']}, {summary['machine']['cores']} cores, "
        f"{summary['machine']['screen']} |",
        f"| commit | {summary['machine']['commit']} |",
        f"| started | {summary['started_at']} |",
        f"| finished | {summary['finished_at']} |",
        "",
        "| style | passed | runs | rate |",
        "| --- | --- | --- | --- |",
    ]
    for style, rate in summary["by_style"].items():
        runs = summary["runs_by_style"].get(style, 0)
        passed = summary["passed_by_style"].get(style, 0)
        lines.append(f"| {style} | {passed} | {runs} | {rate} |")
    lines.append("")
    lines.append("| group | passed | runs |")
    lines.append("| --- | --- | --- |")
    for group, counts in summary["by_group"].items():
        lines.append(f"| {group} | {counts['passed']} | {counts['runs']} |")
    lines.insert(0, headline(summary))
    lines.insert(1, "")
    work = improvements(summary)
    if work:
        lines.append("")
        lines.append("## What to fix first")
        lines.append("")
        for entry in work:
            lines.append(
                f"1. **{entry['family']}** - {entry['count']} task(s) fail, {entry['reason_count']} of them on "
                f"{entry['reason']!r}: {', '.join(entry['tasks'][:6])}"
                + (" ..." if len(entry["tasks"]) > 6 else "")
            )
            lines.append(f"   - what the check read: {entry['check']}")
            lines.append(f"   - what would have to change: {entry['what_would_change']}")
    # A row that was skipped has no verdict at all - it never ran - so it belongs in
    # neither the failures table nor the count. Before this it was read as a failure and
    # then crashed the report on a missing sentence, which is the worst of both.
    failures = [row for row in summary["rows"] if not row.get("skipped") and not row.get("passed", True)]
    if failures:
        lines.append("")
        lines.append("| task | style | the sentence it failed on |")
        lines.append("| --- | --- | --- |")
        for row in failures:
            lines.append(f"| {row['task']} | {row['style']} | {row['detail'].replace('|', '/')[:200]} |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="the 40-task desktop harness")
    parser.add_argument("--tasks", default=str(HERE / "tasks.json"))
    parser.add_argument("--style", default="all", choices=["all", "english", "tenglish", "telugu"])
    parser.add_argument("--reps", type=int, default=1)
    parser.add_argument("--form", default="as-written", choices=["as-written", "latin"])
    # Kept from the version this replaces: which module does the romanising is a question
    # the harness may want to ask differently (a stand-in, a newer romaniser), and hard-
    # wiring it here would have dropped that without saying so.
    parser.add_argument("--romaniser", default="drishti.voice.romanise",
                        help="module with romanise(text) -> (text, stats), used by --form latin")
    parser.add_argument("--timeout", type=float, default=120.0, help="seconds a task may take")
    parser.add_argument("--out", default=str(HERE / "results" / "desktop.jsonl"))
    parser.add_argument("--report", default="", help="write the markdown summary here as well")
    parser.add_argument("--only", default="", help="run one task id, or a comma-separated list")
    parser.add_argument("--offline", action="store_true", help="skip tasks marked as needing the network")
    parser.add_argument("--client-exe", default=str(CLIENT_EXE))
    parser.add_argument("--client-cmd", default="", help="drive this command instead, e.g. 'python -m drishti client'")
    parser.add_argument("--brain-url", default="ws://127.0.0.1:8765/v1/session")
    parser.add_argument("--page-timeout", type=float, default=90.0)
    parser.add_argument("--pull-model", action="store_true", help="press the page's download button first")
    parser.add_argument("--model-timeout", type=float, default=3600.0)
    parser.add_argument("--home", default="", help="a fresh state folder for the client (default: beside --out)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--selfcheck", action="store_true")
    parser.add_argument("--selfcheck-windows", action="store_true")
    parser.add_argument("--human", action="store_true", help="a person does the tasks; Enter ends each one")
    args = parser.parse_args()

    book = json.loads(Path(args.tasks).read_text(encoding="utf-8"))
    tasks = book["tasks"]
    if args.only:
        wanted = {part.strip() for part in args.only.split(",") if part.strip()}
        tasks = [task for task in tasks if task["id"] in wanted]
        if not tasks:
            raise SystemExit(f"no task in the book is named {args.only}")
    styles = ["english", "tenglish", "telugu"] if args.style == "all" else [args.style]

    out = Path(args.out)
    run_root = out.parent / "scratch"
    roots = roots_for(run_root / "out", run_root / "work")

    if args.selfcheck:
        return selfcheck(tasks, roots)
    if args.selfcheck_windows:
        return selfcheck_windows()

    planned = [(task, style) for task in tasks for style in styles]
    if args.dry_run:
        print(f"{len(tasks)} tasks, {len(styles)} styles, {args.reps} repetition(s), {len(planned) * args.reps} runs")
        for task in tasks:
            kinds = ", ".join(str(spec.get("kind")) for spec in specs_of(task))
            print(f"  {task['id']:28} [{task['group']:8}] {task['route']:8} {kinds}")
        return 0

    if not args.human and sys.platform != "win32":
        print("the harness drives a real Windows desktop; on another platform only --dry-run and --selfcheck apply")
        return 2

    out.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    started_at = time.strftime("%Y-%m-%dT%H:%M:%S")
    client: Client | None = None
    model: dict[str, Any] = {"ready": None, "seconds": None, "why": "not asked for"}
    try:
        if not args.human:
            command = args.client_cmd.split() if args.client_cmd else None
            if command:
                command = [*command, "--url", args.brain_url, "--mode", "drive"]
            home = Path(args.home) if args.home else out.parent / "home"
            client = Client(Path(args.client_exe), out.parent / "client.log", home, command=command)
            print(f"client: {args.client_cmd or args.client_exe}")
            print(f"page: {client.start(args.page_timeout)}")
            if args.pull_model:
                ready, took, why = client.pull_model(args.model_timeout)
                model = {"ready": ready, "seconds": took, "why": why}
                print(f"model: {'ready' if ready else 'not ready'} in {took} s {why}")
                if not ready:
                    print("the model never became ready, so every task would fail on the session, not on the task")
            reset(book, roots)
            time.sleep(2.0)

        for rep in range(1, args.reps + 1):
            for task, style in planned:
                if args.offline and task.get("needs") == "network":
                    rows.append({"rep": rep, "task": task["id"], "group": task["group"], "route": task["route"],
                                 "style": style, "skipped": "needs the network and --offline was asked for"})
                    print(f"{task['id']:28} {style:8} skip  needs the network")
                    continue
                text = instruction_for(task, style, args.form, args.romaniser)
                reset(book, roots)
                apply_setup(task.get("setup") or [], roots)
                baseline = baseline_windows()
                specs = []
                for spec in specs_of(task):
                    spec = json.loads(json.dumps(spec))
                    if spec.get("count") == "baseline":
                        spec["count"] = baseline
                    specs.append(spec)

                if args.human:
                    print(f"\n=== {task['id']} ({style}) ===\n    {text}\n")
                    began = time.perf_counter()
                    input("    do it, then press Enter: ")
                    seconds = round(time.perf_counter() - began, 1)
                    record = {"finished": True, "state": {}, "why": ""}
                    who = "a person"
                else:
                    assert client is not None
                    record = client.say(text, args.timeout)
                    seconds = record["seconds"]
                    who = "the client"

                passed, detail = True, ""
                if record["finished"]:
                    from . import check as checker

                    passed, detail = checker.check_all(specs, roots)
                else:
                    detail = f"the task never finished: {record['why']}"
                    passed = False
                state = record.get("state") or {}
                row = {
                    "rep": rep, "task": task["id"], "group": task["group"], "route": task["route"],
                    "style": style, "form": args.form, "instruction": text, "driver": who,
                    "finished": record["finished"], "seconds": seconds, "passed": bool(passed),
                    "detail": detail, "check": specs,
                    "said": (state.get("task") or {}).get("said") or [],
                    "errors": (state.get("task") or {}).get("errors") or [],
                }
                rows.append(row)
                with out.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                print(f"{task['id']:28} {style:8} {'PASS' if passed else 'fail'} {seconds:6.1f}s {detail}", flush=True)
    finally:
        if client is not None:
            client.stop()

    counted = [row for row in rows if not row.get("skipped")]
    passed = sum(1 for row in counted if row["passed"])
    low, high = wilson(passed, len(counted))
    summary = {
        "tasks": len(tasks), "styles": styles, "reps": args.reps, "runs": len(counted),
        "skipped": len(rows) - len(counted), "passed": passed,
        "success_rate": round(passed / len(counted), 4) if counted else None,
        "wilson_95": [round(low, 4), round(high, 4)],
        "median_seconds": sorted(row["seconds"] for row in counted)[len(counted) // 2] if counted else None,
        "by_style": {style: round(sum(1 for row in counted if row["style"] == style and row["passed"])
                                  / max(1, sum(1 for row in counted if row["style"] == style)), 4) for style in styles},
        "runs_by_style": {style: sum(1 for row in counted if row["style"] == style) for style in styles},
        "passed_by_style": {style: sum(1 for row in counted if row["style"] == style and row["passed"])
                            for style in styles},
        "by_group": {
            group: {
                "passed": sum(1 for row in counted if row["group"] == group and row["passed"]),
                "runs": sum(1 for row in counted if row["group"] == group),
            }
            for group in sorted({row["group"] for row in counted})
        },
        "form": args.form, "driver": "a person" if args.human else "the shipped client",
        "model": model,
        "started_at": started_at, "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "machine": machine(), "rows": rows,
    }
    (out.parent / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    table = report_markdown(summary)
    print("\n" + table)
    if args.report:
        Path(args.report).write_text(table + "\n", encoding="utf-8")
        print(f"report: {args.report}")
    return 0 if passed == len(counted) else 1


if __name__ == "__main__":
    raise SystemExit(main())
