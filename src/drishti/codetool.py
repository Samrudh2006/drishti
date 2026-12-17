"""Changing a file that already exists, and being able to prove what changed.

A screen agent edits code by clicking into an editor and typing, which is slow,
cannot be reviewed, and cannot be undone. This is the direct tool instead: one
change to one existing file, applied exactly once, with the diff it actually
made and a copy of the file as it was.

The rules that make it safe to run:

* **One match, or no edit.** A replacement that could hit two places is refused
  and says how many matches it found. Guessing which one the user meant is how a
  code edit becomes a surprise.
* **The diff is read back from the file**, not assembled from what we meant to
  do, so what the user is shown is what is on disk.
* **The file as it was is kept**, under a backup directory next to it, and undo
  puts it back. A file edit that cannot be undone is a file edit nobody should
  let an assistant make.
* **Text only, and small.** A binary file or an enormous one is refused with a
  reason rather than half-edited.
"""

from __future__ import annotations

import difflib
import json
import re
import shutil
import time
from dataclasses import dataclass
from typing import Literal, Sequence
from pathlib import Path

# A file bigger than this is not a code edit, it is a mistake.
MAX_BYTES = 2_000_000
BACKUPS = ".drishti-backups"

# "rename total to count in app.py" / "replace "x" with "y" in src/a.py"
_RENAME = re.compile(r"\brename\s+(?P<old>[\w.$-]+)\s+to\s+(?P<new>[\w.$-]+)\s+in\s+(?P<path>\S+)", re.IGNORECASE)
_REPLACE = re.compile(
    r"\breplace\s+[\"'](?P<old>[^\"']+)[\"']\s+with\s+[\"'](?P<new>[^\"']+)[\"']\s+in\s+(?P<path>\S+)",
    re.IGNORECASE,
)


# "change app.py so that total handles an empty list"
_GOAL = re.compile(
    r"\b(?:change|fix|update|make|edit)\s+(?P<path>\S+\.(?:py|js|ts|tsx|jsx|go|rs|java|cs|c|cpp|h|md|txt|json|toml|yaml|yml))"
    r"\s+(?:so that|to|such that)\s+(?P<goal>.+)",
    re.IGNORECASE,
)

# "create app.py that parses the csv and prints the totals"
_CREATE = re.compile(
    r"\b(?:create|write|add|make)\s+(?:a\s+)?(?:new\s+)?(?:file\s+)?"
    r"(?P<path>\S+\.(?:py|js|ts|tsx|jsx|go|rs|java|cs|c|cpp|h|md|txt|json|toml|yaml|yml|sh|css|html))"
    r"\s+(?:that|which|to|so that|with)\s+(?P<goal>.+)",
    re.IGNORECASE,
)

_CONTENT = re.compile(r"```[a-zA-Z0-9_+-]*\s*\n(?P<body>.*?)```", re.DOTALL)

_OLD = re.compile(r"```old\s*\n(?P<old>.*?)```", re.DOTALL)
_NEW = re.compile(r"```new\s*\n(?P<new>.*?)```", re.DOTALL)


@dataclass(frozen=True)
class EditRequest:
    """What the instruction asked for: one replacement in one file."""

    path: Path
    old: str
    new: str


@dataclass(frozen=True)
class Edit:
    """What actually happened, read back from the file."""

    path: Path
    old: str
    new: str
    diff: str
    backup: Path | None
    changed: int

    @property
    def summary(self) -> str:
        return f"edited {self.path.name}: {self.changed} change{'' if self.changed == 1 else 's'}"


class EditRefused(Exception):
    """The edit was not made, and this is why. Nothing on disk changed."""


def parse(instruction: str) -> EditRequest | None:
    """The edit an instruction asks for, or None when it asks for something else."""
    text = instruction.strip()
    found = _RENAME.search(text)
    if found is not None:
        return EditRequest(Path(found.group("path")), found.group("old"), found.group("new"))
    found = _REPLACE.search(text)
    if found is not None:
        return EditRequest(Path(found.group("path")), found.group("old"), found.group("new"))
    return None


def parse_goal(instruction: str) -> tuple[Path, str] | None:
    """A change the instruction describes but does not spell out: path and goal."""
    found = _GOAL.search(instruction.strip())
    if found is None:
        return None
    return Path(found.group("path")), found.group("goal").strip()


def prompt(path: Path, content: str, goal: str) -> list[tuple[Literal["system", "user"], str]]:
    """What the model is asked when the replacement has to be written for us.

    The answer shape is fixed so the edit can be checked before it is applied:
    two fenced blocks, the exact text to replace and the text to put there.
    """
    system = (
        "You change one file. Reply with exactly two fenced blocks and nothing else:\n"
        "```old\n<the exact text to replace, copied character for character from the file>\n```\n"
        "```new\n<the text to put in its place>\n```\n"
        "The old text must appear exactly once in the file. Change as little as the request needs."
    )
    user = f"File: {path.name}\nGoal: {goal}\n\nThe file as it is now:\n{content}"
    return [("system", system), ("user", user)]


def proposal(reply: str, content: str) -> EditRequest:
    """Read the model's answer into a request, refusing anything ambiguous."""
    old = _OLD.search(reply)
    new = _NEW.search(reply)
    if old is None or new is None:
        raise EditRefused("the answer did not contain one old block and one new block")
    before = old.group("old")
    after = new.group("new")
    if not before.strip():
        raise EditRefused("the answer asked to replace nothing")
    if before not in content:
        raise EditRefused("the text the answer wants to replace is not in the file")
    if content.count(before) > 1:
        raise EditRefused(f"the text the answer wants to replace appears {content.count(before)} times")
    return EditRequest(path=Path("."), old=before, new=after)


def read(path: Path) -> str:
    """The file's text, refused with a reason when it is not editable text."""
    return _read(path)


def _check_private(path: Path) -> None:
    from drishti.engine.protected import private_file

    if private_file(path):
        raise EditRefused("Drishti cannot read or modify its own configuration and key files")


def _read(path: Path) -> str:
    _check_private(path)
    if not path.exists():
        raise EditRefused(f"{path} does not exist")
    if not path.is_file():
        raise EditRefused(f"{path} is not a file")
    size = path.stat().st_size
    if size > MAX_BYTES:
        raise EditRefused(f"{path} is {size} bytes, too large to edit here")
    raw = path.read_bytes()
    if b"\x00" in raw:
        raise EditRefused(f"{path} is not a text file")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise EditRefused(f"{path} is not utf-8 text: {exc}") from None


def _found(text: str, old: str) -> tuple[str, int]:
    """The instruction's text as it appears in this file, and how often.

    A file with Windows line endings holds `\r\n` where the instruction says
    `\n`, so a two-line search for text that is plainly on disk found nothing and
    the tool said it was not there. The file's own form is returned, so the
    replacement keeps the file's line endings instead of mixing two kinds.
    """
    if old in text:
        return old, text.count(old)
    if "\r\n" in text:
        windows = old.replace("\r\n", "\n").replace("\n", "\r\n")
        if windows in text:
            return windows, text.count(windows)
    return old, 0


def _write(path: Path, text: str) -> None:
    """Write the text as the bytes it is, with no newline translation.

    `write_text` opens in text mode, and on Windows text mode turns every `\n`
    into `\r\n` - including the `\n` of a `\r\n` already in the file, so a file
    with Windows line endings came back with blank lines in it and a diff that
    claimed removals the file never had. The read side of this module is bytes
    (`_read`), so the write side is bytes too, and the diff is of the file.
    """
    _check_private(path)
    path.write_bytes(text.encode("utf-8"))


def apply(request: EditRequest) -> Edit:
    """Make the change once, keep the file as it was, and report the real diff."""
    if not request.old:
        raise EditRefused("nothing to replace")
    if request.old == request.new:
        raise EditRefused("the replacement is the same as the text it replaces")
    before = _read(request.path)
    found, matches = _found(before, request.old)
    if matches == 0:
        raise EditRefused(f"{request.path.name} does not contain {request.old!r}")
    if matches > 1:
        raise EditRefused(f"{request.path.name} contains {request.old!r} {matches} times; not guessing which one")
    # The replacement takes the file's own line endings, so an edit never mixes two.
    replacement = request.new
    if found != request.old and "\r\n" in found:
        replacement = request.new.replace("\r\n", "\n").replace("\n", "\r\n")
    after = before.replace(found, replacement, 1)
    backup = _backup(request.path, before)
    _write(request.path, after)
    # Read it back: the diff is of the file, not of the string we meant to write.
    on_disk = _read(request.path)
    diff = "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            on_disk.splitlines(keepends=True),
            fromfile=f"a/{request.path.name}",
            tofile=f"b/{request.path.name}",
        )
    )
    if not diff:
        raise EditRefused(f"writing {request.path.name} changed nothing")
    return Edit(path=request.path, old=request.old, new=request.new, diff=diff, backup=backup, changed=1)


def parse_create(instruction: str) -> tuple[Path, str] | None:
    """A file the instruction asks for, with the goal it has to meet."""
    found = _CREATE.search(instruction.strip())
    if found is None:
        return None
    return Path(found.group("path")), found.group("goal").strip()


def prompt_create(path: Path, goal: str) -> list[tuple[Literal["system", "user"], str]]:
    """Ask for a whole new file, in one block, so it can be checked before writing."""
    system = (
        "You write one file. Reply with exactly one fenced block containing the file's "
        "contents and nothing else. No explanation, no commentary."
    )
    user = f"File: {path.name}\nWhat it must do: {goal}"
    return [("system", system), ("user", user)]


def content(reply: str) -> str:
    """The file body out of the model's answer, or a refusal saying what was wrong."""
    found = _CONTENT.search(reply or "")
    if found is None:
        raise EditRefused("the answer did not contain one fenced block of file contents")
    body = found.group("body")
    if not body.strip():
        raise EditRefused("the answer asked to write an empty file")
    return body


def proposals(reply: str, content: str) -> list[EditRequest]:
    """Every old/new pair in the answer, in order, each one checked.

    A change with several parts is one change: all of them are checked against the
    file before any of them is made, so a reply whose third pair names text that
    is not there leaves the file untouched instead of half-edited.
    """
    pairs = list(_OLD.finditer(reply))
    news = list(_NEW.finditer(reply))
    if not pairs or len(pairs) != len(news):
        raise EditRefused("the answer needs one new block for every old block")
    out: list[EditRequest] = []
    for old, new in zip(pairs, news, strict=True):
        before, after = old.group("old"), new.group("new")
        if not before.strip():
            raise EditRefused("the answer asked to replace nothing")
        # Checked the same way the change is made: a block the answer wrote with
        # \n has to be found in a file that holds \r\n, or the edit is refused
        # for text that is plainly on disk.
        count = _found(content, before)[1]
        if count == 0:
            raise EditRefused(f"the text {before.strip()[:40]!r} is not in the file")
        if count > 1:
            raise EditRefused(f"the text {before.strip()[:40]!r} appears {count} times")
        out.append(EditRequest(path=Path("."), old=before, new=after))
    return out


def apply_many(requests: Sequence[EditRequest]) -> Edit:
    """Make several replacements in one file as a single change.

    All of them are validated first against the file as it is, then written once:
    one backup, one diff, and nothing on disk if any part is refused.
    """
    if not requests:
        raise EditRefused("nothing to change")
    path = requests[0].path
    before = _read(path)
    working = before
    for request in requests:
        if request.path != path:
            raise EditRefused("one change, one file")
        found, count = _found(working, request.old)
        if count == 0:
            raise EditRefused(f"{request.old.strip()[:40]!r} is not in the file any more")
        if count > 1:
            raise EditRefused(f"{request.old.strip()[:40]!r} appears {count} times")
        replacement = request.new
        if found != request.old and "\r\n" in found:
            replacement = request.new.replace("\r\n", "\n").replace("\n", "\r\n")
        working = working.replace(found, replacement, 1)
    if working == before:
        raise EditRefused("the change left the file exactly as it was")
    backup = _backup(path, before)
    _write(path, working)
    on_disk = _read(path)
    diff = "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            on_disk.splitlines(keepends=True),
            fromfile=f"a/{path.name}",
            tofile=f"b/{path.name}",
        )
    )
    if not diff:
        raise EditRefused(f"writing {path.name} changed nothing")
    return Edit(path=path, old=requests[0].old, new=requests[0].new, diff=diff, backup=backup, changed=len(requests))


def create(path: Path, content: str) -> Edit:
    """A new file, with the same undo rule as an edit.

    Refused when the path already exists: replacing someone's file with a new one
    of the same name is an edit, and an edit is what should be asked for.
    """
    _check_private(path)
    if path.exists():
        raise EditRefused(f"{path} already exists; change it instead of creating it")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not content.strip():
        raise EditRefused("nothing to write")
    _write(path, content)
    on_disk = _read(path)
    diff = "".join(
        difflib.unified_diff([], on_disk.splitlines(keepends=True), fromfile="/dev/null", tofile=f"b/{path.name}")
    )
    return Edit(path=path, old="", new=content, diff=diff, backup=None, changed=1)


def _backup(path: Path, before: str) -> Path:
    folder = path.parent / BACKUPS
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = folder / f"{stamp}-{path.name}"
    n = 1
    while target.exists():
        n += 1
        target = folder / f"{stamp}-{n}-{path.name}"
    # The backup is the same bytes the diff was computed from, so an undo puts
    # back exactly what was there - line endings included.
    target.write_bytes(before.encode("utf-8"))
    return target


# How long a project's own tests get before the answer is "did not finish".
VERIFY_TIMEOUT_S = 180.0


@dataclass(frozen=True)
class Declared:
    """A test command the project itself declares, and where it says so."""

    argv: list[str]
    kind: str
    source: str


@dataclass(frozen=True)
class Verification:
    """What running the project's tests actually said."""

    ok: bool
    summary: str
    executed: int | None
    failures: list[str]
    exit_code: int | None
    command: list[str]
    source: str


def project_root(path: Path) -> Path | None:
    """The nearest folder that looks like a project this file belongs to."""
    for folder in [path.parent, *path.parents]:
        if any((folder / marker).exists() for marker in ("pyproject.toml", "setup.cfg", "pytest.ini", "tox.ini")):
            return folder
        if (folder / ".git").exists():
            return folder
    return None


def declared_test_command(root: Path) -> Declared | None:
    """The test command the project declares, or None when it declares none.

    Only what the repository says counts: a pytest config, a tox file, a Makefile
    with a test target, or a package.json test script. Nothing is invented, and
    nothing comes from model output - a command this tool made up would be a
    command nobody agreed to run on the user's machine.
    """
    import sys

    pyproject = root / "pyproject.toml"
    if pyproject.exists():
        text = pyproject.read_text(encoding="utf-8", errors="replace")
        if "pytest" in text:
            return Declared(
                [sys.executable, "-m", "pytest", "-q", "--tb=line", "-rf", "-p", "no:cacheprovider"],
                "pytest",
                "pyproject.toml",
            )
    for name in ("pytest.ini", "setup.cfg", "tox.ini"):
        candidate = root / name
        if candidate.exists():
            text = candidate.read_text(encoding="utf-8", errors="replace")
            if "pytest" in text:
                return Declared(
                    [sys.executable, "-m", "pytest", "-q", "--tb=line", "-rf", "-p", "no:cacheprovider"], "pytest", name
                )
            if name == "tox.ini":
                return Declared(["tox", "-q"], "tox", name)
    makefile = root / "Makefile"
    if makefile.exists():
        text = makefile.read_text(encoding="utf-8", errors="replace")
        if re.search(r"^test\s*:", text, re.MULTILINE):
            return Declared(["make", "test"], "make", "Makefile")
    package = root / "package.json"
    if package.exists():
        try:
            scripts = json.loads(package.read_text(encoding="utf-8")).get("scripts") or {}
        except (OSError, json.JSONDecodeError):
            scripts = {}
        if isinstance(scripts, dict) and scripts.get("test"):
            return Declared(["npm", "test", "--silent"], "npm", "package.json")
    return None


def _counts(output: str) -> tuple[int | None, list[str]]:
    """How many tests ran, and which ones failed, from the runner's own summary."""
    executed = 0
    seen = False
    failures: list[str] = []
    for line in output.splitlines():
        for match in re.finditer(r"(\d+)\s+(passed|failed|error|errors|skipped|xfailed|xpassed)", line):
            seen = True
            executed += int(match.group(1))
        stripped = line.strip()
        if stripped.startswith("FAILED "):
            failures.append(stripped[len("FAILED ") :].split(" - ")[0].strip())
    return (executed if seen else None), failures


def verify(root: Path, *, timeout_s: float = VERIFY_TIMEOUT_S) -> Verification:
    """Run the project's own tests and report what they said, without a shell.

    The command is argv, never a string handed to a shell, so nothing in a path or
    a config can smuggle in another command. A project that declares no test
    command is not checked, and says so: 'the tests pass' must never be able to
    mean 'no tests ran'.
    """
    import subprocess

    declared = declared_test_command(root)
    if declared is None:
        return Verification(
            ok=False,
            summary="this project declares no test command, so the change was not checked",
            executed=None,
            failures=[],
            exit_code=None,
            command=[],
            source="",
        )
    try:
        run = subprocess.run(  # noqa: S603 - argv from the project's own declaration
            declared.argv,
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
            shell=False,
        )
    except FileNotFoundError:
        return Verification(
            False, f"{declared.argv[0]} is not installed here", None, [], None, declared.argv, declared.source
        )
    except subprocess.TimeoutExpired:
        return Verification(
            False, f"the tests did not finish in {int(timeout_s)}s", None, [], None, declared.argv, declared.source
        )
    output = (run.stdout or "") + (run.stderr or "")
    executed, failures = _counts(output)
    summary = f"exit {run.returncode}"
    if executed is None:
        summary += ", no test count in the output"
    else:
        summary += f", {executed} tests"
    if failures:
        summary += f", failed: {', '.join(failures[:5])}"
    if not output.strip():
        summary += ", the runner printed nothing"
    return Verification(
        ok=run.returncode == 0 and bool(executed),
        summary=summary,
        executed=executed,
        failures=failures,
        exit_code=run.returncode,
        command=declared.argv,
        source=declared.source,
    )


def undo(edit: Edit) -> Path:
    """Put things back as they were, as one unit.

    A change with several parts was made once and is undone once: the file goes
    back to the bytes it had, not to a state halfway through the change. A file
    that was created is removed, because before the change it did not exist.
    """
    if edit.backup is None:
        if not edit.path.exists():
            return edit.path
        if edit.path.read_text(encoding="utf-8") != edit.new:
            raise EditRefused(f"{edit.path.name} has changed since it was created; not removing it")
        edit.path.unlink()
        return edit.path
    if not edit.backup.exists():
        raise EditRefused(f"no backup of {edit.path.name} to restore")
    shutil.copyfile(edit.backup, edit.path)
    return edit.path
