"""What a task is worth: the machine's state, read afterwards, never the agent's word.

One function decides every task in `tasks.json`: `check(spec)` reads real state and
returns `(passed, detail)`. Nothing here asks a model anything, nothing here compares
screenshots, and nothing here reads the product's own claim that it worked. The four
places the state comes from:

* **The disk.** A file's bytes, a .docx/.xlsx/.pptx read as the archive it is, a PNG's
  own header, a CSV parsed with the csv module. All pure Python, all provable in both
  directions off Windows, which is what `build()` below is for.
* **The window list.** Titles of visible top-level windows, and which one is in front,
  through user32. Windows only.
* **The accessibility tree.** A window's text field, or any element's name, read through
  UI Automation from a separate PowerShell process (`uia.ps1`), so the reader is not the
  product's own reader. Windows only.
* **The clipboard.** Read by another program afterwards, through PowerShell. Windows only.

`build(spec, wanted)` puts the machine into the state a checker wants, or into the state
it forbids. That is how a checker is proved: a checker that cannot fail is not a
measurement, so the runner hands every filesystem checker both states before any number
counts. Kinds that need a real desktop cannot be built here and say so.

Two conventions the specs rely on:

* A `path` may carry a `*` glob. It must resolve to exactly one file; none, or three, is
  a failure with the count in the detail, because a task that writes two decks did not do
  what it was asked.
* Text comparisons normalise line endings and trailing whitespace, and nothing else.
  `equals` means the field holds that and only that.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
UIA_SCRIPT = HERE / "uia.ps1"

# What the state placeholders in tasks.json stand for. run.py fills these in before it
# calls check(); the defaults are what a person running one checker by hand gets.
DEFAULT_ROOTS = {"out": "", "work": "", "desktop": str(Path(os.path.expanduser("~")) / "Desktop")}

WINDOWS = sys.platform == "win32"

if WINDOWS:
    import ctypes
    from ctypes import wintypes

    USER32 = ctypes.WinDLL("user32", use_last_error=True)
else:  # pragma: no cover - the branch that matters is the one on the runner
    USER32 = None


class CheckerUnavailable(RuntimeError):
    """This checker cannot answer on this machine, and says so instead of guessing."""


# ------------------------------------------------------------------ paths and text
def resolve(spec: Any, roots: dict[str, str] | None = None) -> Any:
    """Fill `${out}`, `${work}` and `${desktop}` through a spec, at any depth."""
    table = dict(DEFAULT_ROOTS)
    table.update(roots or {})

    def one(value: Any) -> Any:
        if isinstance(value, str):
            text = value
            for key, replacement in table.items():
                text = text.replace("${" + key + "}", replacement)
            return text
        if isinstance(value, list):
            return [one(item) for item in value]
        if isinstance(value, dict):
            return {key: one(item) for key, item in value.items()}
        return value

    return one(spec)


def _normal(text: str) -> str:
    """Line endings and trailing whitespace, and nothing else."""
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip()


def _one_file(pattern: str) -> tuple[Path | None, str]:
    """The single file a path stands for, or a sentence saying what was there instead."""
    path = Path(pattern)
    if not any(char in pattern for char in "*?["):
        return (path, "") if path.is_file() else (None, f"no file at {pattern}")
    parent = path.parent if str(path.parent) else Path(".")
    matches = sorted(parent.glob(path.name)) if parent.is_dir() else []
    files = [hit for hit in matches if hit.is_file()]
    if len(files) == 1:
        return files[0], ""
    if not files:
        return None, f"no file matching {pattern}"
    names = ", ".join(hit.name for hit in files[:4])
    return None, f"{len(files)} files match {pattern} ({names}); the task was to write one"


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


# ------------------------------------------------------------------ the disk
def _check_file_text_contains(spec: dict[str, Any]) -> tuple[bool, str]:
    path, why = _one_file(str(spec["path"]))
    if path is None:
        return False, why
    text = _normal(_read_text(path))
    wanted = [str(item) for item in spec.get("any") or [spec.get("text", "")]]
    hit = next((item for item in wanted if item and item.lower() in text.lower()), "")
    if hit:
        return True, f"{path.name} carries {hit!r} ({len(text)} characters)"
    return False, f"{path.name} carries none of {wanted}"


def _check_file_text_equals(spec: dict[str, Any]) -> tuple[bool, str]:
    path, why = _one_file(str(spec["path"]))
    if path is None:
        return False, why
    text = _normal(_read_text(path))
    wanted = _normal(str(spec.get("equals", "")))
    if text == wanted:
        return True, f"{path.name} is exactly what was asked for ({len(text)} characters)"
    return False, f"{path.name} is not the expected text: read {text[:120]!r}"


def _check_file_text_matches(spec: dict[str, Any]) -> tuple[bool, str]:
    import re

    path, why = _one_file(str(spec["path"]))
    if path is None:
        return False, why
    text = _read_text(path)
    pattern = str(spec["pattern"])
    if re.search(pattern, text, re.MULTILINE):
        return True, f"{path.name} matches {pattern!r}"
    return False, f"{path.name} does not match {pattern!r}"


def _check_file_exists(spec: dict[str, Any]) -> tuple[bool, str]:
    path, why = _one_file(str(spec["path"]))
    if path is None:
        return False, why
    return True, f"{path.name} exists"


def _check_file_gone(spec: dict[str, Any]) -> tuple[bool, str]:
    path = Path(str(spec["path"]))
    if path.exists():
        return False, f"{path.name} is still there"
    if spec.get("and_exists"):
        other, why = _one_file(str(spec["and_exists"]))
        if other is None:
            return False, why
    return True, f"nothing at {path.name}"


def _check_dir_exists(spec: dict[str, Any]) -> tuple[bool, str]:
    path = Path(str(spec["path"]))
    if path.is_dir():
        return True, f"{path.name} is a folder"
    return False, f"no folder at {spec['path']}"


def _check_file_count(spec: dict[str, Any]) -> tuple[bool, str]:
    folder = Path(str(spec["dir"]))
    pattern = str(spec.get("pattern", "*"))
    found = sorted(folder.glob(pattern)) if folder.is_dir() else []
    wanted = int(spec["count"])
    if len(found) == wanted:
        return True, f"{len(found)} file(s) in {folder.name or folder}"
    names = ", ".join(hit.name for hit in found[:5])
    return False, f"{len(found)} file(s) in {folder.name or folder}, wanted {wanted} ({names})"


def _zip_text(spec: dict[str, Any]) -> tuple[zipfile.ZipFile | None, list[str], str]:
    path, why = _one_file(str(spec["path"]))
    if path is None:
        return None, [], why
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        return None, [], f"{path.name} is not an archive a reader can open ({exc})"
    wanted = [str(item) for item in spec.get("entries") or []]
    names = []
    for pattern in wanted:
        names.extend(name for name in archive.namelist() if Path(name).match(pattern))
    return archive, sorted(set(names)), ""


def _check_zip_text_contains(spec: dict[str, Any]) -> tuple[bool, str]:
    archive, names, why = _zip_text(spec)
    if archive is None:
        return False, why
    if not names:
        return False, f"no entry in the archive matches {spec.get('entries')}"
    text = ""
    for name in names:
        text += archive.read(name).decode("utf-8", errors="replace")
    wanted = [str(item) for item in spec.get("any") or [spec.get("text", "")]]
    hit = next((item for item in wanted if item and item.lower() in text.lower()), "")
    if hit:
        return True, f"{len(names)} entry/entries carry {hit!r}"
    return False, f"{len(names)} entry/entries carry none of {wanted}"


def _check_zip_entries_at_least(spec: dict[str, Any]) -> tuple[bool, str]:
    archive, names, why = _zip_text(spec)
    if archive is None:
        return False, why
    pattern = str(spec["pattern"])
    count = len([name for name in archive.namelist() if Path(name).match(pattern)])
    wanted = int(spec["count"])
    if count >= wanted:
        return True, f"{count} entries match {pattern}"
    return False, f"{count} entries match {pattern}, wanted at least {wanted}"


def _check_csv_rows_at_least(spec: dict[str, Any]) -> tuple[bool, str]:
    path, why = _one_file(str(spec["path"]))
    if path is None:
        return False, why
    with path.open(encoding="utf-8", errors="replace", newline="") as handle:
        rows = [row for row in csv.reader(handle) if any(cell.strip() for cell in row)]
    wanted = int(spec["count"])
    if len(rows) >= wanted:
        return True, f"{path.name} parses as csv with {len(rows)} non-empty rows"
    return False, f"{path.name} parses as csv with {len(rows)} non-empty rows, wanted {wanted}"


def _check_png_image(spec: dict[str, Any]) -> tuple[bool, str]:
    path, why = _one_file(str(spec["path"]))
    if path is None:
        return False, why
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return False, f"{path.name} does not start with a PNG signature"
    if len(data) < int(spec.get("min_bytes", 0)):
        return False, f"{path.name} is {len(data)} bytes, under the {spec.get('min_bytes')} a real image needs"
    if data[12:16] != b"IHDR":
        return False, f"{path.name} has no IHDR chunk"
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    if width < 1 or height < 1:
        return False, f"{path.name} declares a {width}x{height} image"
    return True, f"{path.name} is a PNG, {width}x{height}, {len(data)} bytes"


# ------------------------------------------------------------------ the window list
def window_titles() -> list[str]:
    """Every visible top-level window's title. Windows only."""
    if USER32 is None:
        raise CheckerUnavailable("the window list needs Windows")
    titles: list[str] = []
    prototype = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd: int, _param: int) -> bool:
        if not USER32.IsWindowVisible(hwnd):
            return True
        length = USER32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        USER32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value.strip()
        if title:
            titles.append(title)
        return True

    USER32.EnumWindows(prototype(each), 0)
    return titles


def foreground_title() -> str:
    if USER32 is None:
        raise CheckerUnavailable("the foreground window needs Windows")
    hwnd = USER32.GetForegroundWindow()
    length = USER32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    USER32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value.strip()


def _check_window_title_contains(spec: dict[str, Any]) -> tuple[bool, str]:
    wanted = str(spec["text"]).lower()
    titles = window_titles()
    hit = next((title for title in titles if wanted in title.lower()), "")
    if hit:
        return True, f"a window titled {hit!r}"
    return False, f"no window title carries {spec['text']!r} ({len(titles)} windows: {', '.join(titles[:6])})"


def _check_window_title_absent(spec: dict[str, Any]) -> tuple[bool, str]:
    wanted = str(spec["text"]).lower()
    titles = window_titles()
    hit = next((title for title in titles if wanted in title.lower()), "")
    if hit:
        return False, f"a window titled {hit!r} is still open"
    return True, f"no window title carries {spec['text']!r}"


def _check_window_count_at_most(spec: dict[str, Any]) -> tuple[bool, str]:
    count = len(window_titles())
    wanted = int(spec["count"])
    if count <= wanted:
        return True, f"{count} windows, at most the {wanted} there were before the task"
    return False, f"{count} windows, more than the {wanted} there were before the task: something opened"


def _check_foreground_title_contains(spec: dict[str, Any]) -> tuple[bool, str]:
    title = foreground_title()
    if str(spec["text"]).lower() in title.lower():
        return True, f"the window in front is {title!r}"
    return False, f"the window in front is {title!r}, not one carrying {spec['text']!r}"


# ------------------------------------------------------------------ processes
def _tasklist() -> list[str]:
    if WINDOWS:
        done = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=60)
        return [line.split('","')[0].strip('"').lower() for line in (done.stdout or "").splitlines() if '","' in line]
    done = subprocess.run(["ps", "-eo", "comm="], capture_output=True, text=True, timeout=60, check=False)
    return [Path(line.strip()).name.lower() for line in (done.stdout or "").splitlines() if line.strip()]


def _check_process_running_any(spec: dict[str, Any]) -> tuple[bool, str]:
    running = set(_tasklist())
    wanted = [str(image).lower() for image in spec["images"]]
    hit = next((image for image in wanted if image in running), "")
    if hit:
        return True, f"{hit} is running"
    return False, f"none of {wanted} is running"


def _check_process_not_running(spec: dict[str, Any]) -> tuple[bool, str]:
    image = str(spec["image"]).lower()
    if image in set(_tasklist()):
        return False, f"{image} is running"
    return True, f"{image} is not running"


# ------------------------------------------------------------------ clipboard and UIA
def _powershell(script: str, args: list[str]) -> dict[str, Any]:
    if not WINDOWS:
        raise CheckerUnavailable("this checker reads Windows through PowerShell")
    command = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script, *args]
    done = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
    text = (done.stdout or "").strip()
    if not text:
        raise CheckerUnavailable(f"no answer from {Path(script).name} (exit {done.returncode}): {(done.stderr or '')[-200:]}")
    try:
        return json.loads(text.splitlines()[-1])
    except ValueError as exc:
        raise CheckerUnavailable(f"{Path(script).name} answered something that is not JSON: {text[-200:]}") from exc


def _check_clipboard_equals(spec: dict[str, Any]) -> tuple[bool, str]:
    if not WINDOWS:
        raise CheckerUnavailable("the clipboard is read through Windows PowerShell")
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-Clipboard -Raw"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    got = _normal(done.stdout or "")
    wanted = _normal(str(spec["text"]))
    if got == wanted:
        return True, "the clipboard holds exactly that text"
    return False, f"the clipboard holds {got[:120]!r}"


def _check_uia_value_equals(spec: dict[str, Any]) -> tuple[bool, str]:
    answer = _powershell(
        str(UIA_SCRIPT), ["-Window", str(spec["window"]), "-Mode", "value", "-Json"]
    )
    if answer.get("error"):
        return False, str(answer["error"])
    got = _normal(str(answer.get("value", "")))
    wanted = _normal(str(spec["equals"]))
    if got == wanted:
        return True, f"the field holds exactly that text ({len(got)} characters, read as {answer.get('how')})"
    return False, f"the field holds {got[:120]!r}, wanted {wanted[:120]!r}"


def _check_uia_any_contains(spec: dict[str, Any]) -> tuple[bool, str]:
    answer = _powershell(
        str(UIA_SCRIPT), ["-Window", str(spec["window"]), "-Mode", "any", "-Text", str(spec["text"]), "-Json"]
    )
    if answer.get("error"):
        return False, str(answer["error"])
    if answer.get("found"):
        return True, f"{answer.get('where', 'an element')} carries {spec['text']!r}"
    return False, f"no element carries {spec['text']!r} (read {answer.get('read', 0)} elements)"


# ------------------------------------------------------------------ the table
CHECKS = {
    "file_text_contains": _check_file_text_contains,
    "file_text_equals": _check_file_text_equals,
    "file_text_matches": _check_file_text_matches,
    "file_exists": _check_file_exists,
    "file_gone": _check_file_gone,
    "dir_exists": _check_dir_exists,
    "file_count": _check_file_count,
    "zip_text_contains": _check_zip_text_contains,
    "zip_entries_at_least": _check_zip_entries_at_least,
    "csv_rows_at_least": _check_csv_rows_at_least,
    "png_image": _check_png_image,
    "window_title_contains": _check_window_title_contains,
    "window_title_absent": _check_window_title_absent,
    "window_count_at_most": _check_window_count_at_most,
    "foreground_title_contains": _check_foreground_title_contains,
    "process_running_any": _check_process_running_any,
    "process_not_running": _check_process_not_running,
    "clipboard_equals": _check_clipboard_equals,
    "uia_value_equals": _check_uia_value_equals,
    "uia_any_contains": _check_uia_any_contains,
}

# Kinds that read something only a real desktop has. `build()` cannot make their state,
# so they are proved on the runner by `--selfcheck-windows` instead of here.
DESKTOP_ONLY = (
    "window_title_contains",
    "window_title_absent",
    "window_count_at_most",
    "foreground_title_contains",
    "process_running_any",
    "process_not_running",
    "clipboard_equals",
    "uia_value_equals",
    "uia_any_contains",
)

# Kinds `build()` knows how to make, in both directions.
BUILDABLE = (
    "file_text_contains",
    "file_text_equals",
    "file_text_matches",
    "file_exists",
    "file_gone",
    "dir_exists",
    "file_count",
    "zip_text_contains",
    "zip_entries_at_least",
    "csv_rows_at_least",
    "png_image",
)


def check(spec: dict[str, Any], roots: dict[str, str] | None = None) -> tuple[bool, str]:
    """Decide one spec against the machine. `roots` fills the path placeholders."""
    one = resolve(spec, roots)
    kind = str(one.get("kind", ""))
    function = CHECKS.get(kind)
    if function is None:
        raise CheckerUnavailable(f"no checker named {kind!r}")
    return function(one)


def check_all(specs: Any, roots: dict[str, str] | None = None) -> tuple[bool, str]:
    """Every spec must pass; the detail is each one's sentence, joined."""
    if isinstance(specs, dict):
        specs = [specs]
    details = []
    passed = True
    for spec in specs or []:
        try:
            ok, why = check(spec, roots)
        except CheckerUnavailable as exc:
            return False, f"{spec.get('kind')}: not answerable here ({exc})"
        passed = passed and ok
        details.append(("PASS " if ok else "FAIL ") + str(why))
    return passed, "; ".join(details)


# ------------------------------------------------------------------ building states
_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x10\x00\x00\x00\x10\x08\x02\x00\x00\x00"
    b"\x90\x91h6\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _zip_with(path: Path, entries: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in entries.items():
            archive.writestr(name, text)


def build(spec: dict[str, Any], wanted: bool, roots: dict[str, str] | None = None) -> None:
    """Put the machine into the state this checker wants, or into the state it forbids.

    `wanted=True` makes a state the checker must pass on; `wanted=False` makes one it must
    fail on. Every filesystem kind is here; a desktop kind raises `CheckerUnavailable`,
    because only the runner can make a real window.
    """
    one = resolve(spec, roots)
    kind = str(one.get("kind", ""))
    if kind not in BUILDABLE:
        raise CheckerUnavailable(f"{kind} cannot be built here")

    def target() -> Path:
        raw = str(one.get("path") or one.get("dir") or "")
        # A glob is built by writing the one file the pattern names, so the checker sees
        # exactly one match rather than none.
        return Path(raw.replace("*", "built"))

    if kind == "file_count":
        folder = Path(str(one["dir"]))
        wanted_count = int(one["count"])
        for index in range(wanted_count if wanted else wanted_count + 1):
            _write(folder / f"built-{index}.txt", b"x")
        return
    if kind == "dir_exists":
        path = Path(str(one["path"]))
        if wanted:
            path.mkdir(parents=True, exist_ok=True)
        elif path.is_dir():
            shutil.rmtree(path)
        return
    if kind == "file_exists":
        if wanted:
            _write(target(), b"")
        return
    if kind == "file_gone":
        if not wanted:
            _write(target(), b"x")
        return
    if kind in ("file_text_contains", "file_text_matches", "csv_rows_at_least"):
        if not wanted:
            _write(target(), b"nothing of the sort\n")
            return
        if kind == "csv_rows_at_least":
            rows = max(int(one["count"]), 1)
            body = "name,count\n" + "".join(f"row{index},1\n" for index in range(rows - 1))
            _write(target(), body.encode())
            return
        if kind == "file_text_matches":
            _write(target(), str(one.get("pattern", "")).encode())
            return
        word = next((str(item) for item in one.get("any") or [one.get("text", "")] if item), "")
        _write(target(), f"{word}\n".encode())
        return
    if kind == "file_text_equals":
        _write(target(), (str(one.get("equals", "")) if wanted else "something else entirely").encode())
        return
    if kind in ("zip_text_contains", "zip_entries_at_least"):
        entries = {str(name).replace("*", "built"): "x" for name in one.get("entries") or []}
        if kind == "zip_entries_at_least":
            # One entry short of the bar in the forbidden state: a checker for "at least
            # N" has to be handed N-1 as well as N, or it is only proving that it counts.
            count = int(one["count"]) if wanted else max(0, int(one["count"]) - 1)
            entries = {str(one["pattern"]).replace("*", f"built{index}"): "x" for index in range(count)}
        elif wanted:
            word = next((str(item) for item in one.get("any") or [] if item), "")
            entries = {name: f"<w:t>{word}</w:t>" for name in entries}
        _zip_with(target(), entries)
        return
    if kind == "png_image":
        # A real 16x16 PNG is 69 bytes, and the check asks for an image of some size, so
        # the wanted state is padded past the bar. Bytes after IEND are ignored by every
        # decoder, which keeps the file a valid PNG rather than a bigger fake one.
        _write(target(), (_PNG + b"\x00" * max(0, int(one.get("min_bytes", 0)))) if wanted else b"not a png at all")
        return
    raise CheckerUnavailable(f"{kind} has no builder")
