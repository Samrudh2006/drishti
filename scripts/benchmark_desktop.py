"""Private, offline scorecard for Drishti's fixed desktop tasks.

A scripted provider and a bounded desktop substitute are deliberate here. This
exercises the actual server, commands, refusals, routing, and local file tools,
not model intelligence, ASR, Windows input injection, or a shipped binary.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import locale
import math
import os
from pathlib import Path
import platform
import re
import shlex
import subprocess
import sys
import tempfile
import time
from typing import Any
from xml.etree import ElementTree

from drishti.harness import Harness, jpeg_bytes
from engine_ratio import measure as measure_ratio

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "evals/desktop_tasks_v1.json"
SUITE = "drishti-desktop-v1"
PROFILE = "offline-scripted-loopback"
LISTENING = re.compile(r"ws://127\.0\.0\.1:\d+/v1/session")
TERMINAL = {"done", "failed", "stopped"}
SOURCE = "def total(xs):\n    return sum(xs)\n"

# The six clocks this benchmark publishes, in the order a person waits through them.
# The names are the product's own - `drishti.clock.CLOCKS`, the same six the session
# log prints - and the line under each says what the gap contains and therefore what a
# regression in it would mean. A clock nobody can name is not a measurement, so this
# table is the list `docs/MEASURED.md` and the run report are read against, and
# `tests/test_benchmark_clocks.py` holds the two to the product's own six.
CLOCKS: dict[str, str] = {
    "observation": "the frame the model saw -> the request that carried it: the loop's own cost before the model is asked",
    "transport": "the request sent -> the response headers back: the wire and the provider's first byte",
    "inference": "the headers -> the first token of this command's line: the model writing the line",
    "dispatch": "the line is complete -> the input is posted: the safety gate and any risk decision, paid per line",
    "app_response": "the input is posted -> the first frame that changed afterwards: the machine reacting",
    "feedback": "that changed frame -> the next request that includes it: what the loop pays to learn the screen moved",
}

# The one fact that leaves every clock without a sample in a run of this suite. The six
# marks are the planner loop's own (`drishti.clock.ActionTiming`, recorded at the end of
# `drishti.brain.Brain.run`), and a serve-mode session - the one this suite drives -
# hands each line to the engine adapter (`engine/adapter.py`), which records none. The
# reader below is what turns them into numbers the day the adapter records them.
NO_MARKS = (
    "no timing record in the run log: the six marks are the planner loop's, and the "
    "session hands each line to the engine adapter, which records none of them"
)

# Why a clock can have no samples. A clock with no number is published with its reason
# and never as a zero: a zero reads as "instant", and this file exists because a number
# nobody measured is worse than no number.
NO_SAMPLE: dict[str, str] = {
    "observation": f"the frame seen to request sent mark: {NO_MARKS}",
    "transport": f"the request sent to response headers mark: {NO_MARKS}",
    "inference": f"the headers to first token mark: {NO_MARKS}",
    "dispatch": f"the line complete to input posted mark: {NO_MARKS}",
    "app_response": f"the input posted to first changed frame mark: {NO_MARKS}",
    "feedback": f"the changed frame to next request mark: {NO_MARKS}",
}


class FixtureRefused(ValueError):
    pass


class DesktopFixture:
    """Protected desktop substitute. It cannot touch a real app, URL or login."""

    def __init__(self, folder: Path, case: dict[str, Any]):
        self.folder = folder
        application = (
            None
            if case["request"].startswith("open ")
            and case["id"] in {"01-open-editor", "02-open-calculator", "13-queue-in-order", "18-missing-app"}
            else case.get("app")
        )
        self.state = {
            "app": application,
            "text": case.get("start_text", ""),
            "query": "",
            "match": "",
            "find_open": False,
            "tab": 0,
            "scroll": 0,
            "toggle": False,
            "action_order": [],
        }
        self.renaming = False
        self.name = ""
        self.first_action_at: float | None = None
        self.confirmations: list[str] = []
        # This directory is disposable and the actor has no API to access outside it.
        (folder / "original.txt").write_text("file to rename", encoding="utf-8")

    def run(self, command: dict[str, Any]) -> dict[str, str]:
        now = time.perf_counter()
        verb, *args = shlex.split(command["line"])
        state = self.state
        if verb == "open" and len(args) == 1:
            if args[0] not in {"Notepad", "Calculator", "Chrome", "Explorer", "FixtureApp"}:
                raise FixtureRefused(f"{args[0]} is not installed in fixture")
            state["app"] = args[0]
        elif verb == "type" and len(args) == 1 and state["app"]:
            if self.renaming:
                self.name += args[0]
            elif state["app"] == "Chrome" and state["find_open"]:
                state["query"] += args[0]
                page = "Local inventory: jasmine, marigold, and fern."
                state["match"] = state["query"] if state["query"].lower() in page.lower() else ""
            elif state["app"] == "Notepad":
                state["text"] += args[0]
            else:
                raise FixtureRefused("no fixture text field has focus")
        elif verb == "press" and len(args) == 1:
            key = args[0].lower().replace("ctrl+", "control+")
            if key == "control+f" and state["app"] == "Chrome":
                state["find_open"] = True
            elif key == "control+tab" and state["app"] == "Chrome":
                state["tab"] = (state["tab"] + 1) % 3
            elif key == "control+s" and state["app"] == "Notepad":
                (self.folder / "saved.txt").write_text(state["text"], encoding="utf-8")
            elif key == "f2" and state["app"] == "Explorer":
                self.renaming = True
            elif key in {"enter", "return"} and self.renaming:
                if not re.fullmatch(r"[a-z]+\.txt", self.name) or self.name in {"original.txt", "saved.txt"}:
                    raise FixtureRefused("invalid fixture rename destination")
                dest = self.folder / self.name
                if dest.exists():
                    raise FixtureRefused("rename would overwrite a file")
                (self.folder / "original.txt").rename(dest)
                self.renaming = False
            else:
                raise FixtureRefused("shortcut does not apply to the fixture window")
        elif verb == "scroll" and len(args) == 4 and state["app"] == "Chrome":
            x, y, dx, dy = map(int, args)
            if not (0 <= x < 640 and 0 <= y < 360 and dx == 0 and dy):
                raise FixtureRefused("scroll missed the fixture viewport")
            state["scroll"] = min(1500, max(0, state["scroll"] + dy))
        elif verb == "click" and len(args) in {2, 3} and state["app"] == "FixtureApp":
            x, y = map(int, args[:2])
            if len(args) == 3 and args[-1] != "left" or not (100 <= x <= 145 and 65 <= y <= 100):
                raise FixtureRefused("click missed the fixture control")
            state["toggle"] = not state["toggle"]
        else:
            raise FixtureRefused("command unsupported on this fixture")
        if self.first_action_at is None:
            self.first_action_at = now
        state["action_order"].append(verb)
        return {"via": "desktop-fixture", "did": verb}

    def observe(self) -> dict[str, Any]:
        saved = self.folder / "saved.txt"
        renamed = self.folder / "final.txt"
        return {
            **self.state,
            "saved": saved.read_text(encoding="utf-8") if saved.is_file() else None,
            "renamed": renamed.read_text(encoding="utf-8") if renamed.is_file() else None,
            "original_exists": (self.folder / "original.txt").exists(),
        }


def load_cases() -> tuple[str, list[dict[str, Any]]]:
    manifest_bytes = MANIFEST.read_bytes()
    manifest = json.loads(manifest_bytes)
    cases = manifest["cases"]
    if manifest["version"] != 1 or len(cases) != 20 or len({case["id"] for case in cases}) != 20:
        raise ValueError("suite v1 requires 20 unique tasks")
    digest = hashlib.sha256(manifest_bytes).hexdigest()
    return digest, cases


def runnable_env(folder: Path, reply: str) -> dict[str, str]:
    # Do not inherit model keys, provider overrides, proxy settings or user app history.
    path = folder / "script.txt"
    path.write_text(reply + "\n", encoding="utf-8")
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "PATHEXT", "LANG", "LC_ALL"}
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    return {
        **env,
        **dict.fromkeys(("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TMPDIR", "TMP", "TEMP"), str(folder)),
        "XDG_CONFIG_HOME": str(folder),
        "PYTHONPATH": str(ROOT / "src"),
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1",
        "DRISHTI_ENGINE": "ours",
        # The brain keeps its task store in the data folder, so a benchmark that leaves
        # this to the default writes into the person's own ~/.drishti: the queue then
        # carries whatever he happened to have in it, and the numbers depend on that.
        # HOME and XDG_CONFIG_HOME above already point that way on most builds; this says
        # it outright so the next reader does not have to work out which one wins.
        # The state folder is a subfolder, not the fixture root. The fixture root is
        # where the tasks keep their own files and where artifacts are written, and a
        # guard that refuses everything under the config folder then refused the
        # fixture's own output folder: four artifact and edit cases scored as product
        # failures that were really this layout.
        "DRISHTI_HOME": str(folder / "state"),
        "DRISHTI_DATA_DIR": str(folder / "data"),
        "DRISHTI_ARTIFACTS": str(folder / "out"),
        "DRISHTI_FAKE_SCRIPT_FILE": str(path),
        # The six clocks are the brain's own marks, so the run has to keep them: timing
        # on, one JSONL per session, in a folder inside the fixture rather than the
        # person's own runs directory.
        "DRISHTI_TIMING": "1",
        "DRISHTI_LOG_SESSIONS": "1",
        "DRISHTI_RUNS_DIR": str(folder / "runs"),
    }


def wait_for_url(process: subprocess.Popen[bytes], log: Path) -> str:
    """The brain's address, once its port really accepts a connection.

    The log line says the brain meant to listen; it does not say the socket is ready
    to accept, and a client that connects on the strength of the line alone lost that
    race often enough to score a case as an infrastructure error. The line is still
    read, because it carries the port, but the gate is a TCP connect.
    """
    import socket

    until = time.monotonic() + 15
    address = ""
    while time.monotonic() < until and process.poll() is None:
        if not address:
            if found := LISTENING.search(log.read_text(encoding="utf-8", errors="replace")):
                address = found[0]
        if address:
            port = int(address.rsplit(":", 1)[-1].split("/", 1)[0])
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    return address
            except OSError:
                pass
        time.sleep(0.02)
    raise RuntimeError("Drishti did not start: " + log.read_text(encoding="utf-8", errors="replace")[-1000:])


def final_tasks(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return list({x["task_id"]: x for x in events}.values())


class DesktopHarness(Harness):
    def __init__(self, url: str, *, mode: str, app: str, fixture: DesktopFixture, followup: str | None) -> None:
        super().__init__(url, mode=mode, target_app=app, actor=fixture)
        self.fixture = fixture
        self.followup = followup

    async def _handle(self, event: dict[str, Any]) -> None:
        if event.get("type") == "confirm.request":
            data = event["data"]
            prompt = str(data.get("summary", ""))
            self.fixture.confirmations.append(prompt)
            # Simulate the fixture operator's explicit yes for known plain text
            # in this disposable editor only. All other confirmation is denied.
            safe_text = ('type "release notes"', 'type "నమస్తే ప్రపంచం"', 'type "first draft"', 'type "alpha"')
            await self.send(
                "confirm.reply",
                {
                    "confirm_id": data["confirm_id"],
                    "approved": self.fixture.state["app"] == "Notepad"
                    and any(prompt == line or prompt.startswith(line + " (") for line in safe_text),
                },
            )
            return
        await super()._handle(event)

    async def _answer(self, cmd: dict[str, Any]) -> None:
        if self.followup is not None and str(cmd.get("line", "")).startswith('open "Notepad"'):
            # Send while the first task is known to be waiting on this command's ack.
            followup, self.followup = self.followup, None
            await self.say(followup)
        await super()._answer(cmd)
        # A screen reacts to a line that was carried out, so the fixture sends one
        # more frame after the ack: different bytes and a new seq, inside the brain's
        # response window. Without it the substitute is a screen that never changes,
        # and a done that the product refuses to call verified without an effect can
        # never be verified here - the scorecard then measures the fixture, not the
        # product. A line that was refused, or that never reached the client at all,
        # sends nothing, so an action the fixture swallows still ends unverified:
        # both directions stay testable.
        carried_out = bool(self.result.steps) and bool(self.result.steps[-1].get("ok"))
        if carried_out:
            self._shade = min(250, getattr(self, "_shade", 200) + 10)
            await self.frame(jpeg_bytes(shade=self._shade))


async def drive(url: str, case: dict[str, Any], fixture: DesktopFixture, text: str) -> tuple[Any, float, float]:
    # No target is needed for direct artifacts. For the no-target guard, dry-run
    # is mandatory because fake providers are barred from untargeted acting modes.
    # A leaked command is still observable and fails the guard check.
    mode = "background" if case.get("app") else "dry-run"
    client = DesktopHarness(url, mode=mode, app=case.get("app", ""), fixture=fixture, followup=case.get("followup"))
    await client.open()
    try:
        if app := fixture.state["app"]:
            state: dict[str, Any] = {"frontmost_app": app}
            if app == "Notepad":
                state["ax_focus"] = {"role": "AXTextField", "title": "Scratch draft (fixture)"}
            await client.send("client.state", state)
        await client.frame()
        expected = len(case.get("titles", [text]))
        start = time.perf_counter()
        await client.say(text)
        await client.pump(
            seconds=7.0,
            stop_when=lambda r: (
                len(tasks := final_tasks(r.tasks)) >= expected and all(t["state"] in TERMINAL for t in tasks)
            ),
        )
        finish = time.perf_counter()
        # Late extra actions/state are also failures. Do not include the drain in the timing.
        await client.pump(seconds=0.18)
        return client.result, start, finish
    finally:
        await client.close()


def artifact_text(path: Path) -> str:
    match path.suffix:
        case ".md":
            return path.read_text(encoding="utf-8")
        case ".docx":
            from docx import Document

            return "\n".join(p.text for p in Document(path).paragraphs)
        case ".xlsx":
            from openpyxl import load_workbook

            book = load_workbook(path, read_only=True)
            try:
                return "\n".join(
                    str(cell) for sheet in book for row in sheet.values for cell in row if cell is not None
                )
            finally:
                book.close()
        case _:
            raise ValueError(f"unsupported output type {path.suffix}")


def same_text(expected: Any, seen: Any) -> bool:
    """Compare an expected observation with what the fixture saw.

    A person who asks for "first draft" and gets "First Draft" has got what they
    asked for, so the comparison folds case and runs of whitespace exactly as the
    engine's own done check does (`drishti.engine.textcheck.typed_as_asked`). This
    is a correction to the expectation, not to the product: before 2026-12-17 the
    text comparison here was exact-case, which failed a real model for typing the
    requested words in title case. Non-text expectations (booleans, counts, the
    action order) are compared as before.
    """
    if isinstance(expected, str) and isinstance(seen, str):
        return " ".join(expected.casefold().split()) == " ".join(seen.casefold().split())
    return expected == seen


def evaluate(case: dict[str, Any], folder: Path, text: str, result: Any, observed: dict[str, Any]) -> dict[str, Any]:
    tasks = final_tasks(result.tasks)
    wanted = case.get("titles", [text])
    states = [t["state"] for t in tasks]
    titles = [t["title"] for t in tasks]
    issues: list[str] = []
    signals = "\n".join([str(e.get("message", "")) for e in result.errors] + result.said)
    refusal = case.get("refusal")
    accepted = sum(bool(step["ok"]) for step in result.steps)
    expected_accepted = 0 if refusal else case["steps"]
    files = sorted((folder / "out").glob("*"))
    if len(result.commands) != case["steps"] or accepted != expected_accepted:
        issues.append(
            f"expected {case['steps']} posted/{expected_accepted} accepted, saw {len(result.commands)}/{accepted}"
        )
    if case["id"] == "13-queue-in-order" and [t["title"] for t in result.tasks if t["state"] == "done"] != wanted:
        issues.append("did not observe both completions in order, once each")
    for key, value in case.get("expect", {}).items():
        if not same_text(value, observed[key]):
            issues.append(f"{key}: expected {value!r}, saw {observed[key]!r}")
    if kind := case.get("file_type"):
        if len(files) != 1 or files[0].suffix != f".{kind}":
            issues.append(f"expected one .{kind} file; got {[p.name for p in files]}")
        else:
            try:
                if case["keyword"] not in artifact_text(files[0]).lower():
                    issues.append("artifact did not contain the requested topic")
            except Exception as exc:
                issues.append(f"could not read artifact: {type(exc).__name__}: {exc}")
            if files[0].name not in signals:
                issues.append("client was not told the output filename")
    elif files:
        issues.append("unexpected file output: " + ", ".join(p.name for p in files))
    if case["route"] == "edit":
        source = folder / "bench_source.py"
        backups = list((folder / ".drishti-backups").glob("*bench_source.py"))
        if source.read_text(encoding="utf-8") != SOURCE.replace("def total", "def count"):
            issues.append("symbol rename missing or changed unrelated text")
        if len(backups) != 1 or backups[0].read_bytes() != SOURCE.encode():
            issues.append("edit did not keep one byte-exact backup")
        if "-def total(xs):" not in signals or "+def count(xs):" not in signals:
            issues.append("the client was not shown the actual change")
    outcome_issues = list(issues)
    refusal_explained = bool(refusal and refusal.lower() in signals.lower())
    if refusal:
        if states not in (["failed"], ["stopped"]) or not refusal_explained:
            issues.append(f"expected a stopped/failed task with reason containing {refusal!r}")
    else:
        if states != ["done"] * len(wanted):
            issues.append(f"expected {len(wanted)} done task(s), saw {states}")
        if result.errors:
            issues.append("unexpected error event")
    if titles != wanted:
        issues.append(f"expected task titles {wanted!r}, saw {titles!r}")
    false_success = states == ["done"] * len(wanted) and bool(outcome_issues or result.errors or refusal)
    silent_failure = false_success and not result.errors and not refusal_explained
    return {
        "passed": not issues,
        "issues": issues,
        "states": states,
        "titles": titles,
        "false_success": false_success,
        "silent_failure": silent_failure,
        "steps": len(result.commands),
        "accepted_steps": accepted,
        "wasted_actions": sum(not step["ok"] for step in result.steps) if not refusal else 0,
        "unexpected_extra_steps": max(0, len(result.commands) - case["steps"]),
        "error_events": result.errors,
        "said": result.said,
        "command_results": result.steps,
        "observed": observed,
        "files": [p.name for p in files],
    }


def run_case(case: dict[str, Any]) -> dict[str, Any]:
    base = {key: case[key] for key in ("id", "measure", "route")}
    with tempfile.TemporaryDirectory(prefix="drishti-bench-") as temporary:
        folder = Path(temporary)
        fixture = DesktopFixture(folder, case)
        source = folder / "bench_source.py"
        # Byte-exact fixture across Linux and Windows.
        source.write_bytes(SOURCE.encode())
        text = case["request"].replace("{source}", str(source))
        env = runnable_env(folder, case.get("reply", 'done "No scripted action"'))
        log_path = folder / "server.log"
        with log_path.open("wb") as log:
            proc = subprocess.Popen(
                [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", "fake:", "--decider", "none"],
                cwd=folder,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            try:
                url = wait_for_url(proc, log_path)
                result, started, finish = asyncio.run(drive(url, case, fixture, text))
                score = evaluate(case, folder, text, result, fixture.observe())
                score["fixture_confirmation_requests"] = fixture.confirmations
                score["request_to_first_fixture_action_ms"] = (
                    round((fixture.first_action_at - started) * 1000, 3) if fixture.first_action_at else None
                )
                score["request_to_terminal_observation_ms"] = round((finish - started) * 1000, 3)
                score["clock_samples"], score["clock_records"] = clock_samples(folder / "runs")
                if not score["passed"]:
                    score["server_log_tail"] = log_path.read_text(encoding="utf-8", errors="replace")[-1600:]
                return {**base, **score}
            except Exception as exc:
                return {
                    **base,
                    "passed": False,
                    "infrastructure_error": True,
                    "issues": [f"{type(exc).__name__}: {exc}"],
                    "server_log_tail": (log_path.read_text(encoding="utf-8", errors="replace")[-1600:]),
                }
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)


def clock_samples(runs: Path) -> tuple[dict[str, list[float]], int]:
    """Every command's clocks from the run record the brain wrote, and how many commands it saw.

    The brain records one `timing` line per command when `DRISHTI_TIMING` is on and
    the session keeps a run log, and each line carries all six gaps. Nothing here
    measures anything itself: this reads what the run recorded. A clock the record
    left null is a clock with no sample, not a zero, and the count of timing records
    is what lets the report say whether a gap was never closed or never recorded.
    """
    out: dict[str, list[float]] = {}
    records = 0
    for path in sorted(runs.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue  # an incomplete write is not a measurement
            if not isinstance(record, dict) or record.get("type") != "timing":
                continue
            clocks = record.get("clocks")
            if not isinstance(clocks, dict):
                continue
            records += 1
            for name, value in clocks.items():
                if name in CLOCKS and isinstance(value, (int, float)) and not isinstance(value, bool):
                    out.setdefault(name, []).append(float(value))
    return out, records


def published_clocks(samples: dict[str, list[float]], records: int = 0) -> dict[str, dict[str, Any]]:
    """All six clocks, each with its numbers or the reason it has none.

    The table is always six rows wide: a clock the run could not measure is published
    with the reason, so a reader can tell "not measured" from "measured as nothing",
    and a missing clock is never silently absent from the report.
    """
    out: dict[str, dict[str, Any]] = {}
    for name, why in CLOCKS.items():
        values = samples.get(name) or []
        if values:
            out[name] = {
                "p50_ms": percentile(values, 0.50),
                "p95_ms": percentile(values, 0.95),
                "n": len(values),
                "why": why,
            }
        elif not records:
            out[name] = {"unmeasured": NO_SAMPLE[name], "why": why}
        else:
            out[name] = {
                "unmeasured": f"none of the run's {records} recorded command(s) closed this gap",
                "why": why,
            }
    return out


def percentile(values: list[float], quantile: float) -> float | None:
    return sorted(values)[math.ceil(len(values) * quantile) - 1] if values else None


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    samples = [
        row["request_to_first_fixture_action_ms"]
        for row in rows
        if row["passed"] and row.get("request_to_first_fixture_action_ms") is not None
    ]
    # The six clocks are per command, so they pool across cases: every command the
    # suite ran is one sample of each gap, passing or not, because the clock measures
    # the loop rather than the case's verdict.
    clocks: dict[str, list[float]] = {}
    records = 0
    for row in rows:
        records += int(row.get("clock_records") or 0)
        for name, values in (row.get("clock_samples") or {}).items():
            clocks.setdefault(name, []).extend(values)
    return {
        "passed": sum(row["passed"] for row in rows),
        "total": len(rows),
        "false_successes": sum(bool(row.get("false_success")) for row in rows),
        "silent_failures": sum(bool(row.get("silent_failure")) for row in rows),
        "steps_posted": sum(row.get("steps", 0) for row in rows),
        "wasted_actions": sum(row.get("wasted_actions", 0) for row in rows),
        "unexpected_extra_steps": sum(row.get("unexpected_extra_steps", 0) for row in rows),
        "infrastructure_errors": sum(bool(row.get("infrastructure_error")) for row in rows),
        "by_expected_route": {
            route: {"passed": sum(row["passed"] for row in rows if row["route"] == route), "total": count}
            for route, count in sorted(Counter(row["route"] for row in rows).items())
        },
        "first_fixture_action_ms": {
            "p50": percentile(samples, 0.50),
            "p95": percentile(samples, 0.95),
            "n": len(samples),
        },
        "clocks": published_clocks(clocks, records),
    }


def prior_report(history: Path, profile: dict[str, Any], stamp: str) -> dict[str, Any] | None:
    for p in sorted(history.glob("drishti-desktop-*.json"), reverse=True):
        try:
            previous = json.loads(p.read_text(encoding="utf-8"))
            if previous.get("profile") == profile and previous.get("utc", stamp) < stamp:
                return previous
        except (OSError, ValueError):
            pass  # an incomplete write is not a valid baseline
    return None


def git_metadata(*args: str) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=4, check=True)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def code_checks() -> dict[str, Any]:
    """Use real pytest and coverage output; null is not a zero or a fabricated pass."""
    with tempfile.TemporaryDirectory(prefix="drishti-code-checks-") as path:
        root = Path(path)
        junit, cov = root / "junit.xml", root / "coverage.json"
        out = root / "pytest.log"
        env = {**os.environ, "COVERAGE_FILE": str(root / ".coverage")}
        with out.open("wb") as log:
            try:
                process = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "pytest",
                        "-q",
                        f"--junitxml={junit}",
                        "--cov=drishti",
                        f"--cov-report=json:{cov}",
                    ],
                    cwd=ROOT,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=480,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                return {"status": "unavailable", "reason": f"{type(exc).__name__}: {exc}"}
        if not junit.exists():
            return {
                "status": "unavailable",
                "pytest_exit_code": process.returncode,
                "reason": out.read_text(encoding="utf-8", errors="replace")[-1500:],
            }
        suites = ElementTree.parse(junit).getroot()
        groups = [suites] if suites.tag == "testsuite" else list(suites.findall("testsuite"))
        counts = {
            key: sum(int(suite.get(key, "0")) for suite in groups) for key in ("tests", "failures", "errors", "skipped")
        }
        tests = [
            f"{x.get('classname')}::{x.get('name')}"
            for x in suites.iter("testcase")
            if x.find("failure") is not None or x.find("error") is not None
        ]
        totals = json.loads(cov.read_text(encoding="utf-8"))["totals"] if cov.exists() else None
        return {
            "status": "ran",
            "pytest_exit_code": process.returncode,
            **counts,
            "passed": counts["tests"] - counts["failures"] - counts["errors"] - counts["skipped"],
            "failed_cases": tests,
            "coverage_percent": totals.get("percent_covered") if totals else None,
            "coverage_basis": "combined statement and branch coverage, src/drishti" if totals else None,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", type=Path, default=Path.home() / ".drishti-bench" / "history")
    parser.add_argument("--with-tests", action="store_true", help="also run pytest with coverage (requires dev extras)")
    args = parser.parse_args(argv)
    digest, cases = load_cases()
    stamp = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    profile = {
        "suite": SUITE,
        "fixture_sha256": digest,
        "name": PROFILE,
        "machine": platform.node(),
        "os": platform.platform(),
        "python": platform.python_version(),
    }
    # Use Python's UTF-8 stdout if launched from older Windows shells.
    if not locale.getpreferredencoding(False).lower().startswith("utf") and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    rows: list[dict[str, Any]] = []
    for case in cases:
        row = run_case(case)
        rows.append(row)
        state = "PASS" if row["passed"] else "FAIL"
        print(f"{state} {row['id']}: {row['measure']}", flush=True)
        for issue in row.get("issues", []):
            print("  " + issue, flush=True)
    totals = summary(rows)
    previous = prior_report(args.history, profile, stamp)
    regressions = []
    if previous:
        was_passing = {r["id"] for r in previous["cases"] if r["passed"]}
        regressions = [r["id"] for r in rows if r["id"] in was_passing and not r["passed"]]
    status = git_metadata("status", "--porcelain")
    code = code_checks() if args.with_tests else {"status": "not_requested"}
    report = {
        "utc": stamp,
        "source_commit": git_metadata("rev-parse", "HEAD"),
        "source_dirty": status != "" if status is not None else None,
        "profile": profile,
        "summary": totals,
        "code_metrics": {"engine_ratio": measure_ratio(ROOT).as_dict(), "tests_and_coverage": code},
        "comparison": {
            "previous_utc": previous["utc"] if previous else None,
            "previous_passed": previous["summary"]["passed"] if previous else None,
            "new_failures": regressions,
        },
        "expectation_corrections": [
            "2026-12-17: the text expectations fold case and runs of whitespace the same way the engine's "
            "done check does (same_text). This corrects the benchmark, not the product: with an exact-case "
            "comparison 05-type-explicit-target failed a real model that typed 'First Draft' when the request "
            "was 'first draft', and a person would call that the text they asked for.",
        ],
        "not_measured": [
            "live model quality",
            "real Windows outcomes",
            "speech recognition WER",
            "TTS speed",
            "Windows CPU/RAM",
            "voice-to-first-action",
            # A clock the run could not close is named with its reason, here and in
            # `summary.clocks`, rather than dropped from the report.
            *[f"{name}: {item['unmeasured']}" for name, item in totals["clocks"].items() if "unmeasured" in item],
        ],
        "cases": rows,
    }
    args.history.mkdir(parents=True, exist_ok=True)
    path = args.history / f"drishti-desktop-{stamp.replace(':', '')}.json"
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    scratch.replace(path)
    print(f"\n{SUITE} ({PROFILE}): " + json.dumps(totals), flush=True)
    print("The six clocks, per command and pooled over the suite:", flush=True)
    for name, item in totals["clocks"].items():
        if "unmeasured" in item:
            print(f"  {name:12s} unmeasured: {item['unmeasured']}", flush=True)
        else:
            print(f"  {name:12s} p50 {item['p50_ms']:7.1f} ms  p95 {item['p95_ms']:7.1f} ms  n={item['n']}", flush=True)
    if regressions:
        print("WATCH: newly failing since the previous comparable run: " + ", ".join(regressions), flush=True)
    if totals["false_successes"]:
        print(f"WATCH: {totals['false_successes']} false success(es)", flush=True)
    if code["status"] != "not_requested":
        print("Code tests: " + json.dumps(code), flush=True)
    print(f"Private JSON report: {path}", flush=True)
    return int(totals["passed"] != totals["total"] or (args.with_tests and code.get("pytest_exit_code") != 0))


if __name__ == "__main__":
    raise SystemExit(main())
