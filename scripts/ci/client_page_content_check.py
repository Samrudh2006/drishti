"""Read a real browser page's element table, and say which of three things is wrong.

No our-engine Windows job has ever printed an element table that contains page content,
so nobody knows whether Drishti can do a browser task at all. Three candidates, and the
table itself tells them apart:

1. **the page's accessibility tree is not built yet** - the read comes back with the
   window and its chrome, and nothing inside the page;
2. **`uia_win.MAX_DEPTH` cuts it off** - the page's own nodes are there at the top of the
   tree but nothing below the document node, because the walk stopped at its depth;
3. **the reader is reading a different window** - the table describes something that is
   not this page at all.

The page carries a word nothing else on the desktop contains and a button with a known
name, so "the word is in the table" is a fact about page content rather than about a
window title.

Two ways to get the window, and they answer different questions:

* `--how probe` (the default) starts Chrome itself with `--force-renderer-accessibility`,
  which is not a flag the product passes. It answers "can this machine's reader see a
  page at all", and it cannot answer whether the product's own launch does.
* `--how task` opens the page the way a task does - the product's own `open chrome <uri>`
  line, through its own desktop actor, with no accessibility flag of ours - and then asks
  the same table for the marker and for the button by its accessible name, and clicks that
  name. If the tree is only there when this probe forces it, that is the finding.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import NoReturn

# What this probe's exit code means. Three outcomes, three codes, because two of them
# used to share one: a table that supports a candidate is a finding the job exists to
# print, and "there was no browser" is the probe failing to run. Both exited 1, so the
# step could not tell them apart and failed on both - a red on every head from #40 on.
OK = 0
FINDING = 1
COULD_NOT_RUN = 2

MARKER = "drishti-page-marker"
BUTTON = "Drishti Page Button"
TITLE = "Drishti Page Probe"
# A title no window on the machine has: a read of it starts the helper and looks the
# window up, and walks no tree, which is the floor the walk figures are measured against.
FLOOR_TITLE = "no window is called this - the page probe's floor"

PAGE = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{TITLE}</title></head>
<body>
<h1 id="heading">{MARKER}</h1>
<p>This paragraph exists so the page has text a reader can find.</p>
<button id="go" onclick="document.getElementById('heading').textContent='{MARKER} pressed'">{BUTTON}</button>
</body></html>
"""

CHROME_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)


def could_not_run(reason: str) -> NoReturn:
    """Exit with the code that means "the probe could not run", never with a finding's 1."""
    print(f"the page probe could not run: {reason}", file=sys.stderr, flush=True)
    raise SystemExit(COULD_NOT_RUN)


def code_for(verdict: str) -> int:
    """0 when the marker is in the table, 1 when the table supports a candidate."""
    return OK if verdict.startswith("page content is in the table") else FINDING


def browser() -> str:
    for path in CHROME_PATHS:
        if Path(path).exists():
            return path
    found = os.environ.get("CHROME_PATH", "")
    if found and Path(found).exists():
        return found
    could_not_run("no Chrome or Edge on this machine")


def ask(exe: str, request: dict[str, object], timeout: float = 120.0) -> dict:
    """One request to one freshly started element helper, and the reply it wrote."""
    process = subprocess.Popen(  # noqa: S603 - fixed argv
        [exe, "--drishti-elements"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        out, err = process.communicate(json.dumps(request) + "\n", timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        could_not_run("the element helper did not answer within its deadline")
    line = next((row for row in (out or "").splitlines() if row.strip().startswith("{")), "")
    if not line:
        could_not_run(f"the element helper answered nothing; stderr: {(err or '')[-600:]}")
    try:
        return json.loads(line)
    except ValueError as broken:
        could_not_run(f"the element helper answered something that is not JSON: {broken}")


def read_table(exe: str, title: str, timeout: float = 120.0, max_depth: int | None = None) -> dict:
    request: dict[str, object] = {"op": "read", "title": title}
    if max_depth is not None:
        # The helper reads the depth out of the request (win_helper.py: `depth =
        # int(request.get("max_depth") or MAX_DEPTH)`), so the same page can be walked
        # twice at two caps in one run without touching the product.
        request["max_depth"] = max_depth
    return ask(exe, request, timeout=timeout)


def classify(reply: dict) -> tuple[str, str]:
    """Which of the three candidates the table supports, with the number that says so."""
    elements = reply.get("elements") or []
    names = [str(element.get("name") or "") for element in elements]
    roles = [str(element.get("role") or "") for element in elements]
    text = " ".join(names)
    if MARKER in text:
        return "page content is in the table", f"{len(elements)} elements, the marker is there"
    if not elements:
        return "candidate 1 or 3: no elements at all", "the read came back empty"
    page_nodes = [
        role for role in roles if role in {"document", "pane", "group", "text", "button", "hyperlink", "edit"}
    ]
    has_document = "document" in roles
    if has_document and not any(name.strip() for name in names if name.strip()):
        return (
            "candidate 2: the walk stops at the document node",
            f"{len(elements)} elements, a document node is there and nothing inside it carries a name",
        )
    depths = [int(element.get("depth") or 0) for element in elements]
    deepest = max(depths) if depths else 0
    if has_document and deepest >= 8 and not page_nodes:
        return (
            "candidate 2: the walk stops at its depth cap",
            f"{len(elements)} elements, document node present, deepest element at depth {deepest}",
        )
    if BUTTON in text:
        return "page content is partly there", "the button is named but the marker is not"
    if not has_document:
        return (
            "candidate 3: this is not the page's window",
            f"{len(elements)} elements, none of them a document node: {roles[:8]}",
        )
    if has_document and deepest >= 8:
        return (
            "candidate 2: the walk stops at its depth cap",
            f"{len(elements)} elements, document node present, deepest element at depth {deepest}, "
            "and no marker above it",
        )
    return "candidate 1: the page tree is not built yet", f"{len(elements)} elements, none carries the marker"


def walk_cost(exe: str, title: str = TITLE, depths: tuple[int, ...] = (8, 16)) -> None:
    """The same page walked at each depth, timed, with what each one found.

    The depth cap was raised to 16 because the page's own text sits at 8 and deeper.
    Raising it costs whatever a deeper walk costs, and that number had never been
    measured: this prints it, twice per depth, with the element count and how many of
    them sit at each level so the 42-of-8 and the 48-of-16 can be compared rather than
    guessed at.
    """
    for depth in depths:
        for attempt in (1, 2):
            started = time.perf_counter()
            reply = read_table(exe, title, max_depth=depth)
            took_ms = (time.perf_counter() - started) * 1000.0
            elements = reply.get("elements") or []
            levels: dict[int, int] = {}
            for element in elements:
                level = int(element.get("depth") or 0)
                levels[level] = levels.get(level, 0) + 1
            histogram = " ".join(f"{level}:{count}" for level, count in sorted(levels.items()))
            print(
                f"walk cost: max_depth={depth} attempt={attempt} {took_ms:.0f} ms, "
                f"{len(elements)} elements, deepest={max(levels) if levels else 0}, per depth [{histogram}]",
                flush=True,
            )


def floor_cost(exe: str, when: str) -> None:
    """What a read costs before it reads anything, so the walk can be told from the start.

    Every figure `walk_cost` prints is one `read_table` call, and a `read_table` call
    starts a packaged `drishti-client.exe` for the read. That exe is a onefile build:
    the bootloader unpacks the archive before any of our code runs, so a walk figure is
    a page read plus a process start, and the two are only separable if the start is
    measured on its own. The product pays that start once per session rather than once
    per read (docs/STRUCTURE-AND-SKILLS.md: one process per line, "not a process per
    read, which would pay interpreter and COM startup on every" read), so the number a
    person waits on a page is the walk and the start is what a person waits when they
    launch the client. Two marks, neither of which walks a tree:

    - a ping, which starts the helper and asks it its version: the start alone;
    - a read of a title nothing is called, which also enumerates the top-level windows
      and matches them: the start plus the window lookup, no tree walked.

    Both are printed `when` this runs, before and after the walks, because a cold file
    cache on the first read of the job would otherwise be read as the walk's cost.
    """
    started = time.perf_counter()
    reply = ask(exe, {"op": "ping"})
    ping_ms = (time.perf_counter() - started) * 1000.0
    if not reply.get("ok"):
        could_not_run(f"the element helper could not answer a ping: {reply.get('message')}")
    print(f"floor cost: ping {when} {ping_ms:.0f} ms, the helper said {reply.get('v')}", flush=True)
    started = time.perf_counter()
    reply = ask(exe, {"op": "read", "title": FLOOR_TITLE})
    missing_ms = (time.perf_counter() - started) * 1000.0
    elements = reply.get("elements") or []
    print(
        f"floor cost: a title nothing is called {when} {missing_ms:.0f} ms, "
        f"{len(elements)} elements, ok={reply.get('ok')} kind={reply.get('kind')}",
        flush=True,
    )


def names_of(reply: dict) -> list[str]:
    """Every name in a table, so a word can be asked for without caring where it sat."""
    return [str(element.get("name") or "") for element in (reply.get("elements") or [])]


def opened_by_task(page: Path) -> None:
    """Open the page the way a task does: the product's own line, its own actor.

    Not `subprocess.Popen([chrome, ...])`: the question this answers is what the product
    gets when it opens a page, so the product has to be the thing that opens it. The actor
    is the same object the engine hands a plan line to, and `open chrome <uri>` is the line
    a person's "open chrome and go to this page" becomes.
    """
    from drishti.actor import DesktopActor

    uri = page.resolve().as_uri()
    actor = DesktopActor()
    actor.run({"line": f"open chrome {uri}"})
    for note in actor.notes:
        print(f"task open: {note}", flush=True)
    print(f"task open: window={actor.window} title={actor.title!r} for {uri}", flush=True)


def clicked_by_name(exe: str, name: str, seconds: float = 20.0) -> tuple[bool, bool, str]:
    """Is the name in the reader's table, and does the product's own click land on it.

    Both answers come from the packaged client, not from this script: `--click-table` is
    the reader's table and `--click-name` is the matcher and the click, so a green here is
    the product finding the button rather than the probe finding a string.
    """
    table = subprocess.run(  # noqa: S603 - fixed argv
        [exe, "--seconds", str(seconds), "--click-table"],
        capture_output=True,
        text=True,
        timeout=seconds + 60,
    )
    rows = [row for row in (table.stdout or "").splitlines() if row.startswith("click-table: #")]
    # The first row names the window this read was of. Without it a miss reads as "the
    # button is not on the page" when the truth is "this read was of another window".
    if rows:
        print(f"the window the press read: {rows[0]}", flush=True)
    named = [row for row in rows if name in row]
    for row in named:
        print(f"button in the table: {row}", flush=True)
    clicked = subprocess.run(  # noqa: S603 - fixed argv
        [exe, "--seconds", str(seconds), "--click-name", name],
        capture_output=True,
        text=True,
        timeout=seconds + 60,
    )
    said = (clicked.stdout or "") + (clicked.stderr or "")
    print(said, flush=True)
    return bool(named), clicked.returncode == 0 and "check: pass" in said, said


def task_opened(exe: str, page: Path, attempts: int = 12, pause: float = 3.0) -> int:
    """The measurement the todo owes: a task opens the page, then the table is read.

    Polled rather than read once, because a page opened by another process reaches the
    accessibility tree a moment after its window appears, and one early read would report
    the harness's timing as the product's failure. Every attempt prints its count, so a
    marker that only appears on the ninth is visible as exactly that.
    """
    opened_by_task(page)
    reply: dict = {}
    marker = False
    for attempt in range(1, attempts + 1):
        time.sleep(pause)
        reply = read_table(exe, TITLE, max_depth=16)
        marker = any(MARKER in name for name in names_of(reply))
        print(
            f"task-opened read {attempt}/{attempts}: ok={reply.get('ok')} "
            f"{len(reply.get('elements') or [])} elements, marker={marker}",
            flush=True,
        )
        if marker:
            break
    print(f"the read: ok={reply.get('ok')} kind={reply.get('kind')} message={reply.get('message')}", flush=True)
    for element in reply.get("elements") or []:
        print(
            f"  n={element.get('n')} role={element.get('role')} "
            f"name={str(element.get('name') or '')[:60]!r} depth={element.get('depth')}",
            flush=True,
        )
    verdict, because = classify(reply)
    print(f"VERDICT: {verdict} - {because}", flush=True)
    in_table, clicked, _said = clicked_by_name(exe, BUTTON)
    print(f"TASK-OPENED: marker={marker} button_in_table={in_table} button_clicked_by_name={clicked}", flush=True)
    if marker and in_table and clicked:
        print("TASK-OPENED: a task opened this page and the product read and pressed its button", flush=True)
        return OK
    if marker:
        # The table has the page and the press went somewhere else. Saying "the open did
        # not give the reader the page" here would be false: what failed is which window
        # the press read, and the row printed above names it.
        print(
            "TASK-OPENED: the page's text and its button are in the table of the window a task "
            f"opened, and the press did not reach them (button_in_table={in_table} "
            f"clicked_by_name={clicked}): the press read a different window than the read did",
            flush=True,
        )
        return FINDING
    print("TASK-OPENED: the product's own open did not give the reader this page's content", flush=True)
    return FINDING


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", default="dist/drishti-client.exe")
    parser.add_argument("--seconds", type=float, default=8.0)
    parser.add_argument(
        "--how",
        choices=("probe", "task"),
        default="probe",
        help="who opens the page: this probe with a forced accessibility flag, or the product's own open line",
    )
    args = parser.parse_args(argv)

    folder = Path("page-probe")
    folder.mkdir(exist_ok=True)
    page = folder / "page.html"
    page.write_text(PAGE, encoding="utf-8")
    exe = browser()
    print(f"browser: {exe}", flush=True)
    if args.how == "task":
        return task_opened(args.exe, page)
    window = subprocess.Popen(  # noqa: S603 - fixed argv
        [exe, "--new-window", "--force-renderer-accessibility", f"--app=file:///{page.resolve().as_posix()}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(args.seconds)
        reply = read_table(args.exe, TITLE)
        print(f"the read: ok={reply.get('ok')} kind={reply.get('kind')} message={reply.get('message')}", flush=True)
        elements = reply.get("elements") or []
        print(f"elements: {len(elements)}", flush=True)
        for element in elements:
            print(
                f"  n={element.get('n')} role={element.get('role')} "
                f"name={str(element.get('name') or '')[:60]!r} depth={element.get('depth')}",
                flush=True,
            )
        verdict, because = classify(reply)
        print(f"VERDICT: {verdict} - {because}", flush=True)
        floor_cost(args.exe, "before")
        walk_cost(args.exe)
        floor_cost(args.exe, "after")
        return code_for(verdict)
    finally:
        window.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
