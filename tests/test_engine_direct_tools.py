"""A task whose result is a file is built, not clicked out on screen.

Driving an app to produce a document is slow and fragile. These tests say the
engine writes the file itself, says where it went, and never sends a command to
the client for that task.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
LISTENING = re.compile(r"ws://127\.0\.0\.1:(\d+)/v1/session")


def start(tmp_path: Path, out_dir: Path) -> tuple[subprocess.Popen[bytes], Path, Any]:
    log = tmp_path / "brain.log"
    plan = tmp_path / "plan.txt"
    plan.write_text('open "Notepad"\ndone "opened"\n', encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_ARTIFACTS"] = str(out_dir)
    env["DRISHTI_FAKE_SCRIPT_FILE"] = str(plan)
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    handle = log.open("wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", "fake:"],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    return proc, log, handle


def url_from(log: Path, seconds: float = 45.0) -> str | None:
    """The brain's address once its port accepts a connection, not just its log line."""
    from tests.brainport import ready_url

    return ready_url(log, seconds)


def say(url: str, utterance: str, seconds: float = 30.0) -> Any:
    from drishti.harness import Harness

    async def run() -> Any:
        harness = Harness(url, mode="background", platform="windows", target_app="Notepad")
        await harness.open()
        try:
            await harness.frame()
            await harness.say(utterance)
            await harness.pump(
                seconds=seconds,
                stop_when=lambda r: bool(r.tasks) and r.tasks[-1].get("state") in ("done", "stopped", "failed"),
            )
        finally:
            await harness.close()
        return harness.result

    return asyncio.run(run())


def test_a_document_task_is_written_not_clicked(tmp_path: Path) -> None:
    out = tmp_path / "out"
    proc, log, handle = start(tmp_path, out)
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        result = say(url, "write a report about tea as a docx")
        states = [str(task.get("state")) for task in result.tasks]
        assert "done" in states, f"the task did not finish: {result.states} {result.errors}"
        assert result.commands == [], f"the screen was driven for a file task: {result.commands}"
        written = list(out.glob("*.docx"))
        assert len(written) == 1, f"expected one document in {out}: {list(out.iterdir())}"
        assert written[0].stat().st_size > 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()


def test_a_real_session_edits_a_real_file_and_shows_the_diff(tmp_path: Path) -> None:
    """One instruction, one existing file changed, and the diff it shows is the disk."""
    out = tmp_path / "out"
    source = tmp_path / "app.py"
    source.write_text("def total(xs):\n    return sum(xs)\n", encoding="utf-8")
    proc, log, handle = start(tmp_path, out)
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        result = say(url, f"rename total to count in {source}")
        states = [str(task.get("state")) for task in result.tasks]
        assert "done" in states, f"the edit task did not finish: {result.states} {result.errors}"
        on_disk = source.read_text(encoding="utf-8")
        assert "def count(xs):" in on_disk, on_disk
        assert "def total(xs):" not in on_disk, on_disk
        shown = "\n".join(result.said)
        assert "-def total(xs):" in shown and "+def count(xs):" in shown, shown
        # The lines the user was shown are the lines on disk, both ways.
        for line in shown.splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                assert line[1:] in on_disk.splitlines(), f"shown as added, not on disk: {line!r}"
            if line.startswith("-") and not line.startswith("---"):
                assert line[1:] not in on_disk.splitlines(), f"shown as removed, still on disk: {line!r}"
        backups = list((tmp_path / ".drishti-backups").glob("*app.py"))
        assert len(backups) == 1, f"the file as it was was not kept: {list(tmp_path.iterdir())}"
        assert backups[0].read_text(encoding="utf-8") == "def total(xs):\n    return sum(xs)\n"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()


def test_the_replacement_can_be_written_for_us(tmp_path: Path) -> None:
    """An instruction that describes the change, not the text: the model writes it.

    The answer goes through the same checks as a stated replacement - the old
    text must be in the file exactly once - and the diff and the backup are made
    the same way. The provider here is the scripted one, so this proves the path,
    not a model's judgement.
    """
    out = tmp_path / "out"
    source = tmp_path / "app.py"
    source.write_text("def total(xs):\n    return sum(xs)\n", encoding="utf-8")
    reply = "```old\n    return sum(xs)\n```\n```new\n    return sum(xs) if xs else 0\n```\n"
    log = tmp_path / "brain.log"
    plan = tmp_path / "plan.txt"
    plan.write_text(reply, encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_ARTIFACTS"] = str(out)
    env["DRISHTI_FAKE_SCRIPT_FILE"] = str(plan)
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    handle = log.open("wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", "fake:"],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        result = say(url, f"change {source} so that total handles an empty list")
        states = [str(task.get("state")) for task in result.tasks]
        on_disk = source.read_text(encoding="utf-8")
        assert "if xs else 0" in on_disk, f"states={states} said={result.said} errors={result.errors} disk={on_disk!r}"
        shown = "\n".join(result.said)
        assert "-    return sum(xs)" in shown and "+    return sum(xs) if xs else 0" in shown, shown
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()


def test_one_instruction_can_change_more_than_one_place(tmp_path: Path) -> None:
    """The model's answer names two places; both change, or neither does."""
    out = tmp_path / "out"
    source = tmp_path / "app.py"
    source.write_text("def total(xs):\n    return sum(xs)\n", encoding="utf-8")
    reply = (
        "```old\ndef total(xs):\n```\n```new\ndef total(values):\n```\n"
        "```old\n    return sum(xs)\n```\n```new\n    return sum(values)\n```\n"
    )
    log = tmp_path / "brain.log"
    plan = tmp_path / "plan.txt"
    plan.write_text(reply + "\n---\n" + reply + "\n", encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_ARTIFACTS"] = str(out)
    env["DRISHTI_FAKE_SCRIPT_FILE"] = str(plan)
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    handle = log.open("wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", "fake:"],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        result = say(url, f"change {source} so that total reads better")
        on_disk = source.read_text(encoding="utf-8")
        assert on_disk == "def total(values):\n    return sum(values)\n", (
            f"states={result.states} said={result.said} errors={result.errors} disk={on_disk!r}"
        )
        backups = list((tmp_path / ".drishti-backups").glob("*app.py"))
        assert len(backups) == 1, f"one change means one backup: {list(tmp_path.iterdir())}"
        assert backups[0].read_text(encoding="utf-8") == "def total(xs):\n    return sum(xs)\n"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()


def _serve(tmp_path: Path, out: Path, script: str) -> tuple[subprocess.Popen[bytes], Path, Any]:
    log = tmp_path / "brain.log"
    plan = tmp_path / "plan.txt"
    plan.write_text(script, encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_ARTIFACTS"] = str(out)
    env["DRISHTI_FAKE_SCRIPT_FILE"] = str(plan)
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    handle = log.open("wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", "fake:"],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    return proc, log, handle


def _stop(proc: subprocess.Popen[bytes], handle: Any) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
    handle.close()


def test_a_new_file_is_created_from_the_model_answer(tmp_path: Path) -> None:
    out = tmp_path / "out"
    target = tmp_path / "greet.py"
    script = "```python\nprint('hello')\n```\n---\n```python\nprint('hello')\n```\n"
    proc, log, handle = _serve(tmp_path, out, script)
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        result = say(url, f"create {target} that prints hello")
        assert target.exists(), f"states={result.states} said={result.said} errors={result.errors}"
        assert target.read_text(encoding="utf-8") == "print('hello')\n"
        assert any("created greet.py" in line for line in result.said), result.said
    finally:
        _stop(proc, handle)


def test_creating_a_file_that_exists_is_refused_and_named(tmp_path: Path) -> None:
    out = tmp_path / "out"
    target = tmp_path / "greet.py"
    target.write_text("keep me\n", encoding="utf-8")
    proc, log, handle = _serve(tmp_path, out, "```python\nprint('hello')\n```\n")
    try:
        url = url_from(log)
        assert url is not None
        result = say(url, f"create {target} that prints hello")
        assert target.read_text(encoding="utf-8") == "keep me\n", "an existing file was replaced"
        said = " ".join(result.said)
        assert "already exists" in said and "greet.py" in said, said
    finally:
        _stop(proc, handle)


def _project(tmp_path: Path, body: str) -> Path:
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\ntestpaths = ['tests']\n", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_app.py").write_text(body, encoding="utf-8")
    return tmp_path


def test_an_edit_runs_the_projects_own_tests_and_reports_the_count(tmp_path: Path) -> None:
    project = _project(tmp_path, "from app import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n")
    source = project / "app.py"
    source.write_text("def total(xs):\n    return sum(xs)\n", encoding="utf-8")
    out = tmp_path / "out"
    script = "```old\n    return sum(xs)\n```\n```new\n    return sum(values)\n```\n"
    proc, log, handle = _serve(tmp_path, out, script)
    try:
        url = url_from(log)
        assert url is not None
        result = say(url, f"change {source} so that the argument is named values")
        said = " ".join(result.said)
        assert "tests (pyproject.toml)" in said, said
        assert "1 tests" in said, said
    finally:
        _stop(proc, handle)


def test_failing_tests_after_an_edit_are_said_and_named(tmp_path: Path) -> None:
    project = _project(tmp_path, "def test_wrong():\n    assert 1 + 1 == 3\n")
    source = project / "app.py"
    source.write_text("value = 1\n", encoding="utf-8")
    out = tmp_path / "out"
    script = "```old\nvalue = 1\n```\n```new\nvalue = 2\n```\n"
    proc, log, handle = _serve(tmp_path, out, script)
    try:
        url = url_from(log)
        assert url is not None
        result = say(url, f"change {source} so that the value is two")
        said = " ".join(result.said)
        assert "tests (pyproject.toml)" in said, said
        assert "test_wrong" in said, said
        # The change stays and the file is still on disk: he decides what next.
        assert "value = 2" in source.read_text(encoding="utf-8")
    finally:
        _stop(proc, handle)


def test_a_model_written_edit_lands_in_a_file_with_windows_line_endings(tmp_path: Path) -> None:
    """The lane that failed on the runner, on the file the runner writes.

    Windows writes `\\r\\n`, and a model's answer carries `\\n`. The engine's
    model-edit lane checks the answer's old block against the file before it makes
    the change, and that check compared line endings raw, so the edit was refused
    for text the disk plainly had. This test writes the fixture as bytes, the way
    Windows would, and drives the same lane through a real brain.

    The real proof is the Windows runner: this box can produce the bytes, not the
    platform.
    """
    out = tmp_path / "out"
    source = tmp_path / "app.py"
    source.write_bytes(b"def total(xs):\r\n    return sum(xs)\r\n")
    reply = "```old\n    return sum(xs)\n```\n```new\n    return sum(xs) if xs else 0\n```\n"
    plan = tmp_path / "plan.txt"
    plan.write_text(reply, encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_ARTIFACTS"] = str(out)
    env["DRISHTI_FAKE_SCRIPT_FILE"] = str(plan)
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    log = tmp_path / "brain.log"
    handle = log.open("wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", "fake:"],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        result = say(url, f"change {source} so that total handles an empty list")
        on_disk = source.read_bytes()
        assert b"if xs else 0" in on_disk, f"states={result.states} said={result.said} errors={result.errors} disk={on_disk!r}"
        # The file keeps its own line endings: the edit does not mix two kinds.
        assert b"\r\n" in on_disk and b"\n" not in on_disk.replace(b"\r\n", b""), on_disk
        assert any("not edited" in line for line in result.said) is False, result.said
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()


def test_the_prefix_takes_a_refused_instruction_as_a_task_and_the_edit_happens(tmp_path: Path) -> None:
    """"do it: <instruction>" reaches the same edit path, and the file is the proof.

    The refusal is only survivable if the way out actually acts, so this runs the whole
    path - the classifier's escape hatch, the session's admission, the engine's edit -
    and asserts the file on disk, not the lane it took.
    """
    out = tmp_path / "out"
    source = tmp_path / "app.py"
    source.write_text("def total(xs):\n    return sum(xs)\n", encoding="utf-8")
    reply = "```old\n    return sum(xs)\n```\n```new\n    return sum(xs) if xs else 0\n```\n"
    log = tmp_path / "brain.log"
    plan = tmp_path / "plan.txt"
    plan.write_text(reply, encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_ARTIFACTS"] = str(out)
    env["DRISHTI_FAKE_SCRIPT_FILE"] = str(plan)
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    handle = log.open("wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", "fake:"],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        instruction = f"change {source} so that total handles an empty list"
        result = say(url, f"do it: {instruction}")
        on_disk = source.read_text(encoding="utf-8")
        assert "if xs else 0" in on_disk, (
            f"the prefixed instruction did not reach the edit: states={[str(t.get('state')) for t in result.tasks]}"
            f" said={result.said} errors={result.errors} disk={on_disk!r}"
        )
        # The prefix is a way of insisting, not part of what the person asked for: the
        # task must carry the instruction and not the words that forced it.
        titles = [str(t.get("title") or "") for t in result.tasks]
        assert titles and titles[0] == instruction, f"the task carries the prefix: {titles}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()
