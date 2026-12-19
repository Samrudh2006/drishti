"""Install to first task, on a runner, with the numbers written down.

He wants a number for "how long until it does something, and what does it cost in RAM".
The honest version of that number cannot come from this repo: it needs a clean Windows
machine, an install, a model download and one real task. The only machine we have that
can be told to do that from here is the windows-installer runner, so this measures there
and every line it writes says so. A runner is not his laptop, and a number that quietly
read as his machine would be worse than no number.

It opens the installed setup panel, uses the same endpoints as its controls, and
starts with a fresh Drishti profile and no API keys. Ollama is already running and
the model is already downloaded. When setup detects it automatically the harness
uses it directly. Otherwise it chooses Use this model, quits and starts the client again. It sends one real task through the setup
page and answers only the screen-consent prompt in this isolated test session. A
plan is not an action, so a run only counts when the task says done and Windows
UI Automation independently reads the requested text in a new Notepad window.

The installer step hands over its own duration in DRISHTI_INSTALL_SECONDS. Only
successful timings include it. Model acquisition time, if known, is separate.
This does not test the physical click on the pill or prove the panel pixels.

The numbers go to `numbers.json` with `"where": "windows-latest runner"` on every
record, and the same table is printed so a log alone is enough. A step that did not
happen writes null rather than an estimate: a phase that timed out is null with the
reason beside it, never a number that flatters.

Windows only: the install, the process sampling and the screen grab are Windows.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from pathlib import Path
from typing import Any, Callable
from urllib.error import URLError

CLIENT = "drishti-client.exe"
BRAIN = "drishti.exe"
INSTRUCTION = "open Notepad and type hello"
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


def matching_task(state: dict[str, Any], instruction: str = INSTRUCTION) -> dict[str, Any]:
    tasks = (state_of(state).get("task") or {}).get("tasks") or []
    for task in reversed(tasks):
        if isinstance(task, dict) and str(task.get("title", "")).strip().casefold() == instruction.casefold():
            return task
    return {}


def task_done(state: dict[str, Any], instruction: str = INSTRUCTION) -> bool:
    """A plan, or an unrelated completed task, is not the requested action."""
    return matching_task(state, instruction).get("state") == "done"


def task_failure(state: dict[str, Any], instruction: str) -> str:
    report = state_of(state).get("task") or {}
    errors = report.get("errors") or []
    if errors:
        return str(errors[-1])
    if report.get("status") == "unread":
        return "the setup page could not read the client's task report"
    status = matching_task(state, instruction).get("state")
    if status in ("failed", "stopped", "error", "planned"):
        said = report.get("said") or []
        return f"the task ended {status}" + (f": {said[-1]}" if said else "")
    return ""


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


def start_page(exe: Path, log: Path, env: dict[str, str], timeout: float) -> tuple[Any, str]:
    """Open the installed panel and wait for HTTP, not merely a line in a log."""
    client = subprocess.Popen([str(exe), "--setup", "--log", str(log)], env=env)
    deadline = time.monotonic() + timeout
    url = ""
    try:
        while time.monotonic() < deadline:
            if client.poll() is not None:
                raise RuntimeError(f"the client exited {client.returncode} before setup answered")
            if log.is_file() and not url:
                url = page_url_from_log(log.read_text(encoding="utf-8", errors="replace"))
            if url:
                try:
                    get(url)
                    return client, url
                except (URLError, TimeoutError):
                    pass
            time.sleep(0.5)
        raise RuntimeError(f"no first-run page answered within {timeout:.0f} s")
    except BaseException:
        cleanup(client)
        raise


def cleanup(client: Any) -> None:
    if client is not None and client.poll() is None:
        subprocess.run(["taskkill", "/PID", str(client.pid), "/T", "/F"], capture_output=True, timeout=15)
        client.wait(timeout=15)


def fresh_env(profile: Path) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().endswith(("_API_KEY", "_API_TOKEN")) and not key.upper().startswith("DRISHTI_")
    }
    env.update(DRISHTI_HOME=str(profile / "config"), DRISHTI_STATE_DIR=str(profile / "state"))
    return env


def notepad_pids() -> set[int]:
    result = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq notepad.exe", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        check=True,
        timeout=8,
    )
    return {
        int(row[1])
        for row in csv.reader(result.stdout.splitlines())
        if len(row) >= 2 and row[0].lower() == "notepad.exe" and row[1].isdigit()
    }


def notepad_has_hello(before: set[int]) -> bool:
    """Independent read-back, with its own deadline if Windows accessibility hangs."""
    try:
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--read-notepad", ",".join(map(str, sorted(before)))],
            capture_output=True,
            text=True,
            timeout=8,
        )
        return result.returncode == 0 and result.stdout.strip() == "Notepad contains hello"
    except subprocess.TimeoutExpired:
        return False


def _read_notepad(before: set[int]) -> bool:
    import uiautomation as auto

    fresh = notepad_pids() - before
    if not fresh:
        return False

    def contains(control: Any, depth: int = 0) -> bool:
        if depth > 8:
            return False
        if control.ControlTypeName in ("EditControl", "DocumentControl"):
            try:
                if str(control.GetValuePattern().Value).strip() == "hello":
                    return True
            except Exception:
                pass
            try:
                if str(control.GetTextPattern().DocumentRange.GetText(24)).strip() == "hello":
                    return True
            except Exception:
                pass
        return any(contains(child, depth + 1) for child in control.GetChildren())

    for window in auto.GetRootControl().GetChildren():
        try:
            if window.ProcessId in fresh and contains(window):
                return True
        except Exception:
            continue
    return False


def measure(
    out: Path,
    instruction: str,
    *,
    exe: Path | None = None,
    page_timeout: float = 60.0,
    task_timeout: float = 600.0,
    install_s: float | None = None,
) -> dict[str, Any]:
    """Measure the preinstalled-model path. Failure never publishes a task duration."""
    if exe is None:
        exe = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Drishti" / CLIENT
    out.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {
        "where": WHERE,
        "note": "measured on a GitHub windows-latest runner, not on a person's laptop",
        "client": str(exe),
        "instruction": instruction,
        "phases": {"first_task_s": None, "launch_to_first_task_s": None, "install_to_first_task_s": None},
        "ram_mb": {},
        "screenshots": [],
        "complete": False,
        "install_s": install_s,
        "install_from": "the installer step, DRISHTI_INSTALL_SECONDS" if install_s is not None else "not handed over",
        "model_present_before": (os.environ.get("DRISHTI_MODEL_PRESENT") or "unknown").strip(),
        "pre_pull": {
            "download_s": seconds_from_env("DRISHTI_MODEL_DOWNLOAD_SECONDS"),
            "from_cache": (os.environ.get("DRISHTI_MODEL_FROM_CACHE") or "").strip() == "true",
            "network": (os.environ.get("DRISHTI_PRE_PULL_NETWORK") or "").strip(),
        },
    }

    def fail(reason: str) -> dict[str, Any]:
        record["error"] = reason
        return record

    def shot(name: str) -> None:
        path = out / name
        try:
            grab(path)
        except Exception as exc:
            record.setdefault("capture_errors", []).append(f"{name}: {type(exc).__name__}: {exc}")
        else:
            record["screenshots"].append(str(path))

    if not exe.is_file():
        return fail(f"the installed client is not at {exe}")
    if instruction != INSTRUCTION:
        return fail(f"only the independently verified first task can be timed: {INSTRUCTION}")
    expected = (os.environ.get("DRISHTI_MODEL_TAG") or "").strip()
    with TemporaryDirectory(prefix="drishti-first-task-") as work:
        env = fresh_env(Path(work))
        started = time.monotonic()
        stage = "open setup"
        client = None
        try:
            log = out / "client.log"
            log.unlink(missing_ok=True)
            client, url = start_page(exe, log, env, page_timeout)
            record["phases"]["launch_to_page_s"] = round(time.monotonic() - started, 1)
            record["ram_mb"]["after_page"] = working_set_mb(pids().get(CLIENT, ""))
            shot("1-page.png")

            stage = "find and select the downloaded model"
            model_started = time.monotonic()
            state = state_of(post(url, "api/check", {}))
            model = state.get("model") or {}
            auto = bool(model.get("ready"))
            chosen = str(model.get("source" if auto else "offer") or "")
            if not chosen.startswith("ollama:") or (expected and chosen != f"ollama:{expected}"):
                return fail(f"fresh setup did not find the expected Ollama model (found: {chosen or 'none'})")
            record["model"] = chosen
            record["model_setup"] = "auto_detected" if auto else "selected_and_restarted"
            if not auto:
                choice = post(url, "api/use-local", {"spec": chosen})
                if not choice.get("saved"):
                    return fail(f"setup could not save the model: {choice.get('error') or 'no reason returned'}")
                for _ in range(20):
                    if post(url, "api/quit", {}).get("accepted"):
                        break
                    time.sleep(0.5)
                else:
                    return fail("setup did not accept Quit Drishti")
                client.wait(timeout=30)
                if client.returncode != 0:
                    return fail(f"the installed client exited {client.returncode} instead of quitting cleanly")
                client = None
                stage = "reopen Drishti with the saved model"
                log = out / "client-after-model.log"
                log.unlink(missing_ok=True)
                client, url = start_page(exe, log, env, page_timeout)
                state = state_of(get(url))
                model = state.get("model") or {}
            if (
                not model.get("ready")
                or model.get("kind") != "local"
                or model.get("source") != chosen
                or state.get("mode") != "drive"
            ):
                return fail("the installed app was not in Drive with the expected local model")
            record["phases"]["model_setup_s"] = round(time.monotonic() - model_started, 1)
            shot("2-model.png")

            stage = "send the task"
            before = notepad_pids()
            task_started = time.monotonic()
            for _ in range(10):
                sent = post(url, "api/say", {"text": instruction})
                if sent.get("accepted"):
                    break
                if "not open yet" not in str(sent.get("error")):
                    break
                time.sleep(1)
            if not sent.get("accepted"):
                return fail(f"setup did not send the task: {sent.get('error') or 'no reason returned'}")

            stage = "wait for the task and its screen permission prompt"
            answered: set[str] = set()

            def read_state() -> dict[str, Any]:
                current = state_of(get(url))
                consent = current.get("consent") or {}
                question = str(consent.get("consent_id") or "")
                if consent.get("needed") and question and question not in answered:
                    if not post(url, "api/consent", {"approved": True}).get("answered"):
                        raise RuntimeError("setup did not accept the screen permission answer")
                    answered.add(question)
                return current

            state, _ = wait_until(
                read_state,
                lambda s: bool(task_failure(s, instruction)) or task_done(s, instruction),
                deadline_s=task_timeout,
            )
            record["task"] = state.get("task") or {}
            record["screen_consent_answered"] = bool(answered)
            if reason := task_failure(state, instruction):
                shot("3-task.png")
                return fail(reason)
            if not task_done(state, instruction):
                shot("3-task.png")
                return fail(f"no matching task finished within {task_timeout:.0f} s")
            stage = "verify the result in Notepad"
            if not notepad_has_hello(before):
                shot("3-task.png")
                return fail(
                    "Drishti reported done, but Windows did not independently show hello in a new Notepad window"
                )
            finished = time.monotonic()
            shot("3-task.png")
            record["complete"] = True
            record["notepad_verified"] = True
            record["phases"]["first_task_s"] = round(finished - task_started, 1)
            elapsed = round(finished - started, 1)
            record["phases"]["launch_to_first_task_s"] = elapsed
            record["phases"]["install_to_first_task_s"] = None if install_s is None else round(install_s + elapsed, 1)
            record["ram_mb"]["after_first_task"] = working_set_mb(pids().get(CLIENT, ""))
            record["ram_mb"]["brain"] = working_set_mb(pids().get(BRAIN, ""))
            return record
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
            return fail(f"{stage}: {exc}")
        finally:
            try:
                cleanup(client)
            except (OSError, subprocess.SubprocessError) as exc:
                record["cleanup_error"] = str(exc)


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
    given = list(sys.argv[1:] if argv is None else argv)
    if len(given) == 2 and given[0] == "--read-notepad":
        if _read_notepad({int(pid) for pid in given[1].split(",") if pid}):
            print("Notepad contains hello")
            return 0
        return 1
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="first-task", help="folder for numbers.json and the screenshots")
    parser.add_argument("--exe", default="", help="the client to measure; the installed one by default")
    parser.add_argument("--instruction", default=INSTRUCTION, help="the first task")
    parser.add_argument("--page-timeout", type=float, default=60.0)
    parser.add_argument(
        "--install-seconds",
        type=float,
        default=None,
        help="the installer's own duration; DRISHTI_INSTALL_SECONDS by default",
    )
    parser.add_argument("--task-timeout", type=float, default=600.0)
    args = parser.parse_args(given)
    if sys.platform != "win32":
        print("SKIP: the install, the process sampling and the screen grab are Windows")
        return 0
    out = Path(args.out)
    record = measure(
        out,
        args.instruction,
        exe=Path(args.exe) if args.exe else None,
        page_timeout=args.page_timeout,
        task_timeout=args.task_timeout,
        install_s=args.install_seconds
        if args.install_seconds is not None
        else seconds_from_env("DRISHTI_INSTALL_SECONDS"),
    )
    out.mkdir(parents=True, exist_ok=True)
    (out / "numbers.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(summary(record))
    print(f"numbers: {out / 'numbers.json'}")
    return 0 if not record.get("error") else 1


if __name__ == "__main__":
    sys.exit(main())
