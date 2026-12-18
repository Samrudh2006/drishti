"""Install to first task, on a runner, with the numbers written down.

He wants a number for "how long until it does something, and what does it cost in RAM".
The honest version of that number cannot come from this repo: it needs a clean Windows
machine, an install, a model download and one real task. The only machine we have that
can be told to do that from here is the windows-installer runner, so this measures there
and every line it writes says so. A runner is not his laptop, and a number that quietly
read as his machine would be worse than no number.

What it does, in the order a person meets it:

* launch the installed client the way the Start menu does - no arguments - and time it
  until the first-run page answers;
* download the model through the page's own endpoint (`api/pull`), which is the button a
  person presses, and time it until the page says the download finished;
* send one instruction through the page's own box (`api/say`) - the "Run it" button, not
  a second process - and time it until the session's record holds a task that ended
  `done` or `planned`;
* sample the client's working set at each of those three points, and keep a screenshot
  at each of them.

The install itself is timed by the step that runs the installer and handed in as
`DRISHTI_INSTALL_SECONDS`, because it happens before this script starts. With it, the
record carries `install_to_first_task_s` - what a person actually waits, install
included - and `launch_to_first_task_s` beside it, so a reader can see the split. Without
it, the install number is null with the reason, never a launch number wearing its name:
the first version of this file called the launch-to-task span `install_to_first_task_s`
and that was wrong by however long the installer took.

The model is the other half of the wait. A run where the weights are already on disk
presses the page's own button and it finishes in a fraction of a second, which is a true
number and a different fact from a download: `model_present_before` says whether the
weights were restored from the cache or pulled on this run, and `pre_pull` carries the
download that filled the cache, with the network it ran on.

The numbers go to `numbers.json` with `"where": "windows-latest runner"` on every
record, and the same table is printed so a log alone is enough. A step that did not
happen writes null rather than an estimate: a phase that timed out is null with the
reason beside it, never a number that flatters.

Windows only: the install, the process sampling and the screen grab are Windows.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

CLIENT = "drishti-client.exe"
BRAIN = "drishti.exe"
PAGE_MARKER = "Ctrl"
WHERE = "windows-latest runner"


def page_url_from_log(text: str) -> str:
    """The first-run URL the client printed, or "" when it printed none."""
    for line in text.splitlines():
        if "first-run page:" in line and "127.0.0.1" in line:
            return line.split("first-run page:", 1)[1].strip()
    return ""


def state_of(payload: dict[str, Any]) -> dict[str, Any]:
    """The `state` object from a page answer, whether it came wrapped or bare."""
    inner = payload.get("state")
    return inner if isinstance(inner, dict) else payload


def pulled(state: dict[str, Any]) -> str:
    """`idle`, `running`, `done` or `failed` for the model download."""
    pull = state_of(state).get("pull") or {}
    return str(pull.get("state") or "idle")


def task_done(state: dict[str, Any]) -> bool:
    """Whether the session's record holds a task that ended done or planned."""
    tasks = (state_of(state).get("task") or {}).get("tasks") or []
    return any(str(task.get("state")) in ("done", "planned") for task in tasks if isinstance(task, dict))


def wait_until(
    ask: Callable[[], dict[str, Any]],
    ready: Callable[[dict[str, Any]], bool],
    *,
    deadline_s: float,
    every_s: float = 2.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[dict[str, Any], float | None]:
    """Poll until `ready` or the deadline. The seconds it took, or None when it did not."""
    started = clock()
    last: dict[str, Any] = {}
    while clock() - started < deadline_s:
        last = ask()
        if ready(last):
            return last, clock() - started
        sleep(every_s)
    return last, None


def working_set_mb(pid: str) -> float | None:
    """One process's working set in MB, or None when it cannot be read."""
    if not pid:
        return None
    finished = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            f"(Get-Process -Id {pid} -ErrorAction SilentlyContinue).WorkingSet64",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    text = (finished.stdout or "").strip()
    if not text.isdigit():
        return None
    return round(int(text) / (1024 * 1024), 1)


def pids() -> dict[str, str]:
    """The client and the brain it started, by image name."""
    found: dict[str, str] = {}
    finished = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=60)
    for line in (finished.stdout or "").splitlines():
        fields = [field.strip('"') for field in line.split('","')]
        if len(fields) > 1 and fields[0].lower() in (CLIENT, BRAIN):
            found.setdefault(fields[0].lower(), fields[1])
    return found


def grab(path: Path) -> None:
    from PIL import ImageGrab

    path.parent.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab().save(path)


def post(url: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
    import urllib.request

    request = urllib.request.Request(
        url.rstrip("/") + "/" + path,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as answer:  # noqa: S310 - a loopback URL we just read
        return json.loads(answer.read() or b"{}")


def get(url: str) -> dict[str, Any]:
    import urllib.request

    with urllib.request.urlopen(url.rstrip("/") + "/api/state", timeout=30) as answer:  # noqa: S310
        return json.loads(answer.read() or b"{}")


def seconds_from_env(name: str) -> float | None:
    """A duration another step measured and handed over, or None when it is absent.

    The install happens in a step before this script runs, so its time can only arrive
    this way. A value that is not a number is None: a broken hand-off must not become a
    duration nobody measured.
    """
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return round(value, 1) if value >= 0 else None


def measure(
    out: Path,
    instruction: str,
    *,
    exe: Path | None = None,
    page_timeout: float = 60.0,
    pull_timeout: float = 3600.0,
    task_timeout: float = 600.0,
    install_s: float | None = None,
    pull_attempts: int = 3,
) -> dict[str, Any]:
    """The three phases, timed and sampled. Returns the record it wrote."""
    if exe is None:
        exe = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Drishti" / CLIENT
    out.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {
        "where": WHERE,
        "note": "measured on a GitHub windows-latest runner, not on a person's laptop",
        "client": str(exe),
        "instruction": instruction,
        "phases": {},
        "ram_mb": {},
        "screenshots": [],
        # Which machine, which network, and whether the weights were already here. The
        # first-task number is meaningless without all three.
        "install_s": install_s,
        "install_from": "the installer step, DRISHTI_INSTALL_SECONDS" if install_s is not None else "not handed over",
        "model_present_before": (os.environ.get("DRISHTI_MODEL_PRESENT") or "unknown").strip(),
        "pre_pull": {
            "download_s": seconds_from_env("DRISHTI_MODEL_DOWNLOAD_SECONDS"),
            "from_cache": (os.environ.get("DRISHTI_MODEL_FROM_CACHE") or "").strip() == "true",
            "network": (os.environ.get("DRISHTI_PRE_PULL_NETWORK") or "").strip(),
        },
    }
    if not exe.is_file():
        record["error"] = f"the installed client is not at {exe}"
        return record

    log = out / "client.log"
    log.unlink(missing_ok=True)
    started = time.monotonic()
    client = subprocess.Popen([str(exe), "--log", str(log), "--seconds", "3600"])  # no arguments: a double-click
    try:

        def read_state() -> dict[str, Any]:
            return state_of(get(url)) if url else {}

        def find_url() -> str:
            return page_url_from_log(log.read_text(encoding="utf-8", errors="replace")) if log.is_file() else ""

        url = ""
        deadline = time.monotonic() + page_timeout
        while time.monotonic() < deadline and not url:
            url = find_url()
            if url:
                break
            if client.poll() is not None:
                record["error"] = f"the client exited {client.returncode} before it served a page"
                return record
            time.sleep(1.0)
        if not url:
            record["error"] = f"no first-run page answered within {page_timeout:.0f} s"
            return record
        record["phases"]["launch_to_page_s"] = round(time.monotonic() - started, 1)
        record["ram_mb"]["after_page"] = working_set_mb(pids().get(CLIENT, ""))
        grab(out / "1-page.png")
        record["screenshots"].append(str(out / "1-page.png"))

        # The model, through the page's own button. When the weights are already on disk
        # this finishes in a fraction of a second, and that is the number a person with
        # the model already downloaded sees - which is why the record says whether they
        # were here. A pull that fails is tried again: Ollama skips the blobs it already
        # has, so a second attempt resumes rather than starting over.
        downloaded = 0.0
        state: dict[str, Any] = {}
        attempts = 0
        for attempt in range(max(1, pull_attempts)):
            attempts = attempt + 1
            post(url, "api/pull", {})
            state, took = wait_until(read_state, lambda s: pulled(s) in ("done", "failed"), deadline_s=pull_timeout)
            if took is not None:
                downloaded += took
            if pulled(state) == "done":
                break
            if pulled(state) != "failed":
                break  # a timeout: another attempt would wait out the same deadline
            if attempt + 1 < max(1, pull_attempts):
                time.sleep(5.0)
        record["ram_mb"]["during_pull"] = working_set_mb(pids().get(CLIENT, ""))
        grab(out / "2-model.png")
        record["screenshots"].append(str(out / "2-model.png"))
        record["phases"]["model_download_s"] = round(downloaded, 1) if pulled(state) == "done" else None
        record["pull"] = (state.get("pull") or {}) if isinstance(state, dict) else {}
        record["pull_attempts"] = attempts
        if pulled(state) != "done":
            record["error"] = (
                f"the model download did not finish ({pulled(state) or 'no state'}) after {attempts} attempt(s)"
            )
            return record

        # One task, through the page's own box.
        post(url, "api/say", {"text": instruction})
        state, took = wait_until(read_state, task_done, deadline_s=task_timeout, every_s=3.0)
        record["phases"]["first_task_s"] = None if took is None else round(took, 1)
        record["ram_mb"]["after_first_task"] = working_set_mb(pids().get(CLIENT, ""))
        record["ram_mb"]["brain"] = working_set_mb(pids().get(BRAIN, ""))
        grab(out / "3-task.png")
        record["screenshots"].append(str(out / "3-task.png"))
        record["task"] = (state.get("task") or {}) if isinstance(state, dict) else {}
        record["complete"] = bool(state.get("complete")) if isinstance(state, dict) else False
        if not task_done(state):
            record["error"] = f"no task finished within {task_timeout:.0f} s"
        # Two numbers, and they are different: from the client starting, and from the
        # install. The second exists only when the installer's own duration was handed
        # over - a launch number wearing the install's name is what this file did first.
        launch_to_task = round(time.monotonic() - started, 1)
        record["phases"]["launch_to_first_task_s"] = launch_to_task
        record["phases"]["install_to_first_task_s"] = (
            None if install_s is None else round(install_s + launch_to_task, 1)
        )
        return record
    finally:
        for image in (CLIENT, BRAIN):
            subprocess.run(["taskkill", "/IM", image, "/T", "/F"], capture_output=True, timeout=60)


def summary(record: dict[str, Any]) -> str:
    """The same numbers as the JSON, as lines a log reader can scan."""
    lines = [f"where: {record.get('where')}"]
    model = record.get("pre_pull") or {}
    if record.get("model_present_before") == "cache":
        lines.append("model: restored from the cache, so the button finished without a download")
    elif model.get("download_s") is not None:
        lines.append(
            f"model: pulled before the measurement in {model['download_s']} s"
            + (f" on {model['network']}" if model.get("network") else "")
        )
    lines.append(
        f"install: {'not handed over' if record.get('install_s') is None else str(record['install_s']) + ' s'}"
        + f" ({record.get('install_from')})"
    )
    if record.get("error"):
        lines.append(f"FAIL: {record['error']}")
    for name, value in (record.get("phases") or {}).items():
        lines.append(f"  {name}: {'not measured' if value is None else str(value) + ' s'}")
    for name, value in (record.get("ram_mb") or {}).items():
        lines.append(f"  working set, {name}: {'not read' if value is None else str(value) + ' MB'}")
    lines.append(f"  the run's own record says complete: {record.get('complete')}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="first-task", help="folder for numbers.json and the screenshots")
    parser.add_argument("--exe", default="", help="the client to measure; the installed one by default")
    parser.add_argument("--instruction", default="open Notepad and type hello", help="the first task")
    parser.add_argument("--page-timeout", type=float, default=60.0)
    parser.add_argument("--pull-timeout", type=float, default=3600.0)
    parser.add_argument(
        "--pull-attempts",
        type=int,
        default=3,
        help="how many times to press the page's button when the download fails (it resumes)",
    )
    parser.add_argument(
        "--install-seconds",
        type=float,
        default=None,
        help="the installer's own duration; DRISHTI_INSTALL_SECONDS by default",
    )
    parser.add_argument("--task-timeout", type=float, default=600.0)
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        print("SKIP: the install, the process sampling and the screen grab are Windows")
        return 0
    out = Path(args.out)
    record = measure(
        out,
        args.instruction,
        exe=Path(args.exe) if args.exe else None,
        page_timeout=args.page_timeout,
        pull_timeout=args.pull_timeout,
        task_timeout=args.task_timeout,
        install_s=args.install_seconds
        if args.install_seconds is not None
        else seconds_from_env("DRISHTI_INSTALL_SECONDS"),
        pull_attempts=args.pull_attempts,
    )
    out.mkdir(parents=True, exist_ok=True)
    (out / "numbers.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(summary(record))
    print(f"numbers: {out / 'numbers.json'}")
    return 0 if not record.get("error") else 1


if __name__ == "__main__":
    sys.exit(main())
