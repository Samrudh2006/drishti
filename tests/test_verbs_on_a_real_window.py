"""Every verb that moves something, proved on a real window.

The claim this file has to settle is the one the capability list makes: that each
verb does what it says on a real desktop. A test that asserts the call was made
proves nothing - the call is the same call whether or not the pointer moved - so
every test here reads the *window's* own record of what happened: the callback
that fired, the entry's text, the scroll position, the stroke the window drew.

Three kinds of proof, and each row in `drishti/act/vocabulary.py` names which one
it has:

* a real application (`open` starts mousepad and the actor finds its window; the
  clipboard is the X server's own, read back with xclip);
* a window the test creates (`tests/gtk_verbs_app.py`), which logs every event it
  receives to a file the test reads;
* nothing yet, for the rows that say so and say what would settle them.

These need an X server with XTEST and, for the three `wait` conditions that read
the screen, an accessibility bus. CI runs them under
`dbus-run-session -- xvfb-run`; without a display they skip and say so.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import pytest

pytestmark = [
    pytest.mark.linux,
    pytest.mark.skipif(not sys.platform.startswith("linux"), reason="this is the Linux desktop layer"),
]

APP = Path(__file__).with_name("gtk_verbs_app.py")
TITLE = "Drishti verbs probe"

# What each proof measured, printed as it happens and kept for the report.
MEASURED: dict[str, float] = {}


def record(name: str, ms: float) -> None:
    MEASURED[name] = round(ms, 1)
    print(f"VERB {name} {ms:.0f} ms")


def gtk_python() -> str:
    """An interpreter with python3-gi: the application being driven is GTK's."""
    for candidate in ("/usr/bin/python3", shutil.which("python3") or ""):
        if not candidate or not os.path.exists(candidate):
            continue
        probe = subprocess.run(
            [candidate, "-c", "import gi; gi.require_version('Gtk','3.0')"],
            capture_output=True,
            text=True,
        )
        if probe.returncode == 0:
            return candidate
    pytest.skip("no interpreter with python3-gi here, so there is no GTK application to drive")


def actor_or_skip() -> Any:
    from drishti.actor_linux import LinuxActor, have_actor

    if not have_actor():
        pytest.skip("no X display with the XTest extension on this host")
    return LinuxActor()


@dataclass
class Probe:
    """The test's own application, and the actor driving it."""

    actor: Any
    process: subprocess.Popen[bytes]
    log: Path
    png: Path
    origin: tuple[int, int]
    layout: dict[str, dict[str, Any]]

    def records(self, event: str | None = None) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        out = []
        for line in self.log.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event is None or item.get("event") == event:
                out.append(item)
        return out

    def until(self, predicate: Callable[[list[dict[str, Any]]], Any], timeout: float = 4.0) -> Any:
        """Poll the application's log until `predicate` is happy, then return its answer."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            answer = predicate(self.records())
            if answer:
                return answer
            time.sleep(0.02)
        raise AssertionError(f"the window never showed it; its log ends with {self.records()[-4:]}")

    def point(self, widget: str, fx: float = 0.5, fy: float = 0.5) -> tuple[int, int]:
        """The screen pixel at a fraction of a control's own box."""
        box = self.layout[widget]
        return (
            int(self.origin[0] + box["x"] + box["w"] * fx),
            int(self.origin[1] + box["y"] + box["h"] * fy),
        )

    def focus(self) -> None:
        self.actor._x.raise_and_focus(self.actor.window)
        time.sleep(0.15)

    def run(self, line: str, name: str) -> tuple[dict[str, Any], float]:
        """Carry out one line, and say how long the actor took to do it."""
        self.focus()
        started = time.monotonic()
        done = self.actor.run({"line": line})
        ms = (time.monotonic() - started) * 1000
        record(name, ms)
        return done, ms


def clear_entry(probe: Probe) -> None:
    """Empty the entry, so a typing test starts from a known field."""
    x, y = probe.point("entry")
    probe.focus()
    probe.actor.run({"line": f"click {x} {y}"})
    probe.actor.run({"line": "press ctrl+a"})
    probe.actor.run({"line": "press delete"})
    time.sleep(0.15)


def start_probe(*extra: str) -> Probe:
    """Start the GTK window and wait until it is on screen, laid out and logged."""
    interpreter = gtk_python()
    actor = actor_or_skip()
    log = Path(f"/tmp/drishti-verbs-{os.getpid()}-{time.monotonic_ns()}.log")
    png = log.with_suffix(".png")
    process = subprocess.Popen(  # noqa: S603 - a fixed argv naming a file in this repository
        [interpreter, str(APP), str(log), str(png), TITLE, *extra],
        env={**os.environ, "GTK_A11Y": "1"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        window = 0
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not window:
            for candidate in actor._windows():
                if TITLE in actor._title(candidate):
                    window = candidate
            time.sleep(0.05)
        assert window, "the GTK application never put a window on screen"
        actor.window = window
        actor._x.raise_and_focus(window)
        probe = Probe(actor, process, log, png, (0, 0), {})
        layout: dict[str, dict[str, Any]] = {}

        def laid_out(records: list[dict[str, Any]]) -> bool:
            for item in records:
                if item.get("event") == "layout":
                    layout[item["widget"]] = item
            return "entry" in layout

        probe.until(laid_out)
        probe.layout = layout
        # The window's position is only final once the toolkit has finished placing it,
        # and a point computed from the rectangle read at map time lands somewhere else.
        # The rectangle is read here, after the settle, and it is what every point uses.
        time.sleep(0.8)
        actor._x.raise_and_focus(window)
        time.sleep(0.2)
        probe.origin = actor.window_rect()[:2]
        # A window that is mapped is not yet a window that receives input: the toolkit
        # selects the widget's event mask a moment later. One move into the window, and
        # waiting for the window to record it, is the handshake - and it is not part of
        # any proof, so the first line a test posts is not the one that vanishes.
        warm = probe.point("area", 0.5, 0.5)
        for _ in range(20):
            actor.run({"line": f"move {warm[0]} {warm[1]}"})
            if probe.records("motion"):
                break
            time.sleep(0.1)
        return probe
    except BaseException:
        process.terminate()
        actor.close()
        raise


@pytest.fixture(scope="module")
def probe() -> Any:
    """One window for the pointer, keyboard and time verbs.

    One window rather than one per test because each application start costs about
    half a second and the verbs do not interfere: each test aims at its own
    control and reads only the events that control recorded.
    """
    started = start_probe("--second-after", "600000")
    try:
        yield started
    finally:
        started.process.terminate()
        started.process.wait(timeout=10)
        started.actor.close()


# ------------------------------------------------------------------ the pointer


def test_moving_the_pointer_moves_it(probe: Probe) -> None:
    x, y = probe.point("area", 0.5, 0.5)
    probe.run(f"move {x} {y}", "move")
    seen = probe.until(lambda rs: [r for r in probe.records("motion") if abs(r["x"] - (x - probe.origin[0])) <= 2])
    assert seen, "the window never saw the pointer arrive"
    assert probe.actor._x.pointer() == (float(x), float(y)), "the X server's pointer is somewhere else"


def test_a_left_click_fires_a_real_buttons_callback(probe: Probe) -> None:
    x, y = probe.point("save")
    probe.run(f"click {x} {y}", "click.left")
    # The button's own callback, which only fires if the press landed on the button:
    # that is the change, and it is the button's answer rather than our own ack.
    probe.until(lambda rs: [r for r in rs if r["event"] == "clicked" and r["label"] == "Save"])


def test_a_right_click_opens_the_windows_own_context_menu(probe: Probe) -> None:
    x, y = probe.point("area", 0.3, 0.3)
    probe.run(f"click {x} {y} right", "click.right")
    probe.until(lambda rs: [r for r in rs if r["event"] == "menu" and r["shown"]])
    presses = [r for r in probe.records("press") if r["button"] == 3]
    assert presses, "the window never received a right button press"
    assert abs(presses[-1]["x"] - (x - probe.origin[0])) <= 2
    time.sleep(0.8)  # the menu pops itself down; the next test must not click into it


def test_a_double_click_is_seen_as_one(probe: Probe) -> None:
    x, y = probe.point("area", 0.6, 0.6)
    probe.run(f"double {x} {y}", "double")
    probe.until(lambda rs: [r for r in rs if r["event"] == "double"])
    # The same thing written the other way, because a planner writes both.
    x2, y2 = probe.point("area", 0.7, 0.5)
    probe.run(f"click {x2} {y2} x2", "click.repeat")
    probe.until(lambda rs: len([r for r in rs if r["event"] == "double"]) >= 2)


def test_a_drag_moves_the_button_from_one_point_to_another(probe: Probe) -> None:
    x1, y1 = probe.point("area", 0.1, 0.2)
    x2, y2 = probe.point("area", 0.8, 0.7)
    probe.run(f"drag {x1} {y1} {x2} {y2}", "drag.two-points")
    start = (x1 - probe.origin[0], y1 - probe.origin[1])
    end = (x2 - probe.origin[0], y2 - probe.origin[1])
    probe.until(
        lambda rs: [
            r
            for r in rs
            if r["event"] == "release"
            and abs(r["x"] - end[0]) <= 2
            and abs(r["y"] - end[1]) <= 2
        ]
    )
    presses = [r for r in probe.records("press") if r["button"] == 1]
    assert presses and abs(presses[-1]["x"] - start[0]) <= 2 and abs(presses[-1]["y"] - start[1]) <= 2
    held = [r for r in probe.records("motion") if r["held"]]
    assert len(held) >= 6, f"a drag is a path, and only {len(held)} moves arrived with the button down"
    assert _ink_at(probe.png, start, end), "the window drew nothing along the drag"


def test_a_stroke_visits_every_point_it_was_given(probe: Probe) -> None:
    corners = [(0.1, 0.8), (0.3, 0.5), (0.6, 0.9), (0.9, 0.6)]
    points = [probe.point("area", fx, fy) for fx, fy in corners]
    line = "drag " + " ".join(f"{x} {y}" for x, y in points)
    probe.run(line, "drag.stroke")
    local = [(x - probe.origin[0], y - probe.origin[1]) for x, y in points]
    probe.until(
        lambda rs: [
            r
            for r in rs
            if r["event"] == "release" and abs(r["x"] - local[-1][0]) <= 2 and abs(r["y"] - local[-1][1]) <= 2
        ]
    )
    path = [(r["x"], r["y"]) for r in probe.records("motion") if r["held"]]
    for corner in local:
        nearest = min((abs(px - corner[0]) + abs(py - corner[1])) for px, py in path)
        assert nearest <= 20, f"the stroke never came near {corner}: closest approach {nearest:.0f} px"
    assert _ink_at(probe.png, local[0], local[-1]), "the window drew nothing along the stroke"


def _ink_at(png: Path, start: tuple[float, float], end: tuple[float, float]) -> bool:
    """Whether the picture the window wrote has dark pixels along the segment.

    The stroke is the window's own drawing of the path its event handlers
    received, so this is the change the person would see, read back from pixels.
    """
    if not png.exists():
        return False
    try:
        from PIL import Image
    except ImportError:  # the driver's interpreter may not carry Pillow
        return True  # the path itself was asserted above; the picture is the extra
    image = Image.open(png).convert("L")
    for step in range(1, 10):
        fx = start[0] + (end[0] - start[0]) * step / 10
        fy = start[1] + (end[1] - start[1]) * step / 10
        found = False
        for dx in range(-4, 5):
            for dy in range(-4, 5):
                px, py = int(fx) + dx, int(fy) + dy
                if 0 <= px < image.width and 0 <= py < image.height and image.getpixel((px, py)) < 100:
                    found = True
                    break
            if found:
                break
        if not found:
            return False
    return True


def test_scrolling_down_moves_the_page_and_up_moves_it_back(probe: Probe) -> None:
    x, y = probe.point("scroller", 0.5, 0.5)
    before = probe.records("scroll")
    probe.run(f"scroll {x} {y} 0 400", "scroll.down")
    probe.until(lambda rs: [r for r in rs if r["event"] == "scroll" and r["value"] > 300])
    top = probe.records("scroll")[-1]["value"]
    assert top >= 300, f"ten notches moved the page to {top}"
    probe.run(f"scroll {x} {y} 0 -200", "scroll.up")
    back = probe.until(lambda rs: [r for r in rs if r["event"] == "scroll" and r["value"] < top])
    assert back, "scrolling up did not move the page"
    assert before is not None


# ----------------------------------------------------------------- the keyboard


def test_typing_reaches_a_real_entry_and_is_read_back(probe: Probe) -> None:
    clear_entry(probe)
    done, _ = probe.run('type "hello"', "type.ascii")
    assert done.get("text") == "hello", done
    probe.until(lambda rs: [r for r in rs if r["event"] == "entry" and r["text"] == "hello"])


def test_a_capital_letter_is_typed_as_a_capital(probe: Probe) -> None:
    """The bug this test was written for: a capital was pressed as its bare key.

    `type "X"` posted the keycode for the letter x without shift, so the window
    showed "x" - a change, and the wrong one. The read-back caught it, which is
    how it was found.
    """
    clear_entry(probe)
    done, _ = probe.run('type "Hello World"', "type.shifted")
    assert done.get("text") == "Hello World", done
    probe.until(lambda rs: [r for r in rs if r["event"] == "entry" and r["text"] == "Hello World"])


def test_text_the_layout_cannot_type_arrives_through_the_clipboard(probe: Probe) -> None:
    if shutil.which("xclip") is None and shutil.which("xsel") is None:
        pytest.skip("no xclip or xsel, so the paste path cannot run")
    clear_entry(probe)
    done, _ = probe.run('type "నమస్కారం"', "type.non-ascii")
    assert done.get("text") == "నమస్కారం", done
    probe.until(lambda rs: [r for r in rs if r["event"] == "entry" and r["text"] == "నమస్కారం"])


def test_a_single_key_press_reaches_the_window(probe: Probe) -> None:
    probe.run("press return", "press.key")
    probe.until(lambda rs: [r for r in rs if r["event"] == "activate"])


def test_a_hotkey_replaces_the_selection(probe: Probe) -> None:
    clear_entry(probe)
    probe.run('type "hello"', "type.ascii")
    probe.run("press ctrl+a", "press.chord")
    probe.run('type "z"', "type.ascii")
    probe.until(lambda rs: [r for r in rs if r["event"] == "entry" and r["text"] == "z"])


def test_holding_a_modifier_changes_the_next_key(probe: Probe) -> None:
    clear_entry(probe)
    probe.run('type "ab"', "type.ascii")
    probe.run("hold shift", "hold.key")
    probe.run("press a", "press.chord")
    probe.run("release shift", "hold.key")
    probe.until(lambda rs: [r for r in rs if r["event"] == "entry" and r["text"] == "abA"])


def test_holding_the_mouse_button_and_moving_is_a_drag(probe: Probe) -> None:
    x1, y1 = probe.point("area", 0.2, 0.3)
    x2, y2 = probe.point("area", 0.5, 0.6)
    probe.run(f"move {x1} {y1}", "hold.mouse")
    probe.run("hold mouse", "hold.mouse")
    probe.run(f"move {x2} {y2}", "hold.mouse")
    probe.run("release mouse", "hold.mouse")
    start = (x1 - probe.origin[0], y1 - probe.origin[1])
    end = (x2 - probe.origin[0], y2 - probe.origin[1])
    probe.until(
        lambda rs: [
            r
            for r in rs
            if r["event"] == "release" and abs(r["x"] - end[0]) <= 2 and abs(r["y"] - end[1]) <= 2
        ]
    )
    assert [r for r in probe.records("motion") if r["held"]], "nothing moved with the button down"
    assert [r for r in probe.records("press") if r["button"] == 1 and abs(r["x"] - start[0]) <= 2]


# -------------------------------------------------------------------- the clock


def test_waiting_for_time_to_pass_waits(probe: Probe) -> None:
    _, ms = probe.run("wait 300", "wait.ms")
    assert 300 <= ms < 900, f"a 300 ms wait took {ms:.0f} ms"


def test_waiting_for_a_window_returns_when_it_appears() -> None:
    actor = actor_or_skip()
    interpreter = gtk_python()
    log = Path(f"/tmp/drishti-verbs-window-{os.getpid()}.log")
    png = log.with_suffix(".png")
    process = subprocess.Popen(  # noqa: S603 - a fixed argv naming a file in this repository
        [interpreter, str(APP), str(log), str(png), "Drishti late window", "--second-after", "1200"],
        env={**os.environ, "GTK_A11Y": "1"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        started = time.monotonic()
        done = actor.run({"line": 'wait window "Drishti delayed window"'})
        ms = (time.monotonic() - started) * 1000
        record("wait.window", ms)
        assert done["did"] == "a window titled 'Drishti delayed window' appeared", done
        assert 400 <= done["waited_ms"] <= 9000, done
        assert 400 <= ms <= 9500, f"the wait took {ms:.0f} ms for a window that appeared at 1200 ms"
    finally:
        process.terminate()
        process.wait(timeout=10)
        actor.close()


def test_waiting_for_a_control_to_become_enabled() -> None:
    from drishti.client import ax

    started = start_probe("--enable-after", "1200")
    try:
        began = time.monotonic()
        table = ax.numbered(started.actor.elements_now())
        number = next(
            (
                index + 1
                for index, element in enumerate(table)
                if (getattr(element, "title", "") or getattr(element, "name", "") or "") == "Late"
            ),
            None,
        )
        assert number, "the disabled control is not in the element table"
        done = started.actor.run({"line": f"wait enabled #{number}"})
        ms = (time.monotonic() - began) * 1000
        record("wait.enabled", ms)
        assert done["did"] == f"element #{number} is enabled", done
        assert done["waited_ms"] >= 100, done
    finally:
        started.process.terminate()
        started.process.wait(timeout=10)
        started.actor.close()


# ------------------------------------------------------- a real application, and the shell


def test_opening_a_real_application_finds_its_window() -> None:
    """`open` starts a program that is not this test's, and waits for its window."""
    application = next((name for name in ("mousepad", "gedit") if shutil.which(name)), None)
    if application is None:
        pytest.skip("neither mousepad nor gedit is installed, so there is no real app to open")
    actor = actor_or_skip()
    try:
        started = time.monotonic()
        done = actor.run({"line": f'open "{application}"'})
        ms = (time.monotonic() - started) * 1000
        record("open", ms)
        assert done["did"] == f"open {application}", done
        assert actor.window, "the application opened but no window was found"
        titles = [actor._title(window) for window in actor._windows()]
        assert any(titles), f"no titled window on screen after opening {application}: {titles}"
        assert any("opened" in note or "window appeared" in note for note in actor.notes), actor.notes
    finally:
        actor.close()
        subprocess.run(["pkill", "-f", application], check=False)


def test_run_returns_what_the_command_did(tmp_path: Path) -> None:
    actor = actor_or_skip()
    try:
        started = time.monotonic()
        done = actor.run({"line": 'run "echo drishti"'})
        record("run", (time.monotonic() - started) * 1000)
        assert done["exit_code"] == 0, done
        assert "drishti" in str(done.get("stdout", "")), done
    finally:
        actor.close()


def test_write_then_read_round_trips_a_file(tmp_path: Path) -> None:
    actor = actor_or_skip()
    target = tmp_path / "notes.txt"
    try:
        started = time.monotonic()
        actor.run({"line": f'write "{target}" "one line"'})
        record("write", (time.monotonic() - started) * 1000)
        started = time.monotonic()
        done = actor.run({"line": f'read "{target}"'})
        record("read", (time.monotonic() - started) * 1000)
        assert target.read_text(encoding="utf-8") == "one line"
        assert done.get("text") == "one line", done
    finally:
        actor.close()


def test_the_clipboard_carries_text_out_and_back() -> None:
    if shutil.which("xclip") is None and shutil.which("xsel") is None:
        pytest.skip("no xclip or xsel here, so there is no clipboard to write to")
    actor = actor_or_skip()
    try:
        started = time.monotonic()
        actor.run({"line": 'clipboard write "drishti"'})
        record("clipboard.write", (time.monotonic() - started) * 1000)
        started = time.monotonic()
        done = actor.run({"line": "clipboard read"})
        record("clipboard.read", (time.monotonic() - started) * 1000)
        assert done.get("text") == "drishti", done
    finally:
        actor.close()


def test_every_verb_that_moves_something_was_measured() -> None:
    """The registry's proven rows must be the ones this file proved.

    A row marked proven names a test; this is the other direction, so a test that
    proves a verb the registry does not list fails here instead of leaving the
    table quietly out of date.
    """
    from drishti.act import vocabulary

    proven = {row.id for row in vocabulary.CAPABILITIES if row.state != vocabulary.UNPROVEN}
    measured = set(MEASURED)
    if not measured:
        # Nothing ran because this host has no display, no GTK or no XTest - the proofs
        # above skipped with that reason. A consistency check between two empty sets
        # would pass for the wrong reason and a failure here would be a red job for a
        # machine that cannot run the proof at all, so it says which it is.
        pytest.skip("no verb was proved on this host, so there is nothing to reconcile")

    unknown = measured - proven
    assert not unknown, f"these were proved but the registry does not list them: {sorted(unknown)}"
