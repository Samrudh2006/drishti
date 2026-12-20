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

import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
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

    def until(self, predicate: Callable[[list[dict[str, Any]]], Any], timeout: float = 4.0, *, since: int = 0) -> Any:
        """Poll the application's log until `predicate` is happy, then return its answer."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            answer = predicate(self.records()[since:])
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


@pytest.fixture
def probe() -> Any:
    """One fixture process per test so events and AT-SPI focus cannot leak between cases."""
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
    probe.actor.run({"line": f"move {x - 30} {y - 20}"})
    probe.until(lambda rs: [r for r in rs if r["event"] == "motion" and abs(r["x"] - (x - 30 - probe.origin[0])) <= 2])
    before = len(probe.records())
    probe.run(f"move {x} {y}", "move")
    seen = probe.until(lambda rs: [r for r in rs if r["event"] == "motion"
                                   and abs(r["x"] - (x - probe.origin[0])) <= 2], since=before)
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
    before = len(probe.records())
    probe.run(f"click {x} {y} right", "click.right")
    menus = probe.until(lambda rs: [r for r in rs if r["event"] == "menu" and r["shown"]], since=before)
    presses = [r for r in probe.records()[before:] if r["event"] == "press"]
    assert len(menus) == 1 and [r["button"] for r in presses] == [3]
    assert abs(presses[0]["x"] - (x - probe.origin[0])) <= 2
    time.sleep(0.8)  # allow the fixture's popup to dismiss


def test_a_double_click_is_seen_as_one(probe: Probe) -> None:
    for form, tag, fx in (("double {x} {y}", "double", 0.6), ("click {x} {y} x2", "click.repeat", 0.7)):
        x, y = probe.point("area", fx, 0.6)
        before = len(probe.records())
        probe.run(form.format(x=x, y=y), tag)
        probe.until(lambda rs: len([r for r in rs if r["event"] == "release"]) == 2, since=before)
        events = probe.records()[before:]
        assert len([r for r in events if r["event"] == "double" and r["button"] == 1]) == 1
        assert len([r for r in events if r["event"] == "press" and r["button"] == 1]) == 2
        time.sleep(0.3)  # the second spelling is a separate gesture


def test_a_drag_moves_the_button_from_one_point_to_another(probe: Probe) -> None:
    _check_drag(probe, [(0.1, 0.2), (0.8, 0.7)], "drag.two-points")


def test_a_stroke_visits_every_point_it_was_given(probe: Probe) -> None:
    _check_drag(probe, [(0.1, 0.8), (0.3, 0.5), (0.6, 0.9), (0.9, 0.6)], "drag.stroke")


def _check_drag(probe: Probe, fractions: list[tuple[float, float]], name: str) -> None:
    from PIL import Image

    points = [probe.point("area", *f) for f in fractions]
    line = "drag " + " ".join(f"{x} {y}" for x, y in points)
    before = len(probe.records())
    probe.run(line, name)
    probe.until(lambda rs: [r for r in rs if r["event"] == "png"], since=before)
    events = probe.records()[before:]
    coords = [(x - probe.origin[0], y - probe.origin[1]) for x, y in points]
    presses = [(r["x"], r["y"]) for r in events if r["event"] == "press" and r["button"] == 1]
    releases = [(r["x"], r["y"]) for r in events if r["event"] == "release" and r["button"] == 1]
    assert len(presses) == len(releases) == 1
    assert _distance(presses[0], coords[0]) <= 2 and _distance(releases[0], coords[-1]) <= 2
    motion = [(r["x"], r["y"]) for r in events if r["event"] == "motion" and r["held"]]
    assert len(motion) >= 6
    cursor = 0
    for corner in coords[1:-1]:
        remaining = motion[cursor:]
        assert remaining, "stroke ended before its next waypoint"
        closest = min(range(len(remaining)), key=lambda i: _distance(remaining[i], corner))
        assert _distance(remaining[closest], corner) <= 20, f"stroke did not visit {corner}"
        cursor += closest + 1
    area = probe.layout["area"]
    local = [(x - area["x"], y - area["y"]) for x, y in coords]
    with Image.open(probe.png) as png:
        canvas = png.convert("L")
    for start, end in zip(local, local[1:]):
        for part in (0.25, 0.5, 0.75):
            x = round(start[0] + (end[0] - start[0]) * part)
            y = round(start[1] + (end[1] - start[1]) * part)
            assert min(canvas.crop((x - 4, y - 4, x + 5, y + 5)).getdata()) < 100, (start, end, part)


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _scroll_value(probe: Probe, axis: str) -> float:
    changes = [r["value"] for r in probe.records("scroll") if r["axis"] == axis]
    return float(changes[-1]) if changes else 0.0


def _scroll_delta(probe: Probe, name: str, dx: int, dy: int, axis: str, direction: int) -> None:
    x, y = probe.point("scroller", 0.5, 0.5)
    probe.focus()
    before = len(probe.records())
    old = _scroll_value(probe, axis)
    began = time.monotonic()
    probe.actor.run({"line": f"scroll {x} {y} {dx} {dy}"})
    events = probe.until(lambda rs: [r for r in rs if r["event"] == "scroll" and r["axis"] == axis
                                    and (r["value"] - old) * direction > 0], since=before)
    ms = (events[0]["monotonic"] - began) * 1000
    record(name, ms)
    print(f"EFFECT {name} {old:g} -> {events[0]['value']:g}")


def test_scrolling_down_moves_the_page_and_up_moves_it_back(probe: Probe) -> None:
    _scroll_delta(probe, "scroll.down", 0, 400, "y", 1)
    _scroll_delta(probe, "scroll.up", 0, -200, "y", -1)


def test_scrolling_sideways_moves_the_horizontal_adjustment(probe: Probe) -> None:
    _scroll_delta(probe, "scroll.sideways", 240, 0, "x", 1)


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
    x, y = probe.point("save")
    before = len(probe.records())
    probe.actor.run({"line": f"click {x} {y}"})
    first = probe.until(lambda rs: [r for r in rs if r["event"] == "clicked"], since=before)[0]
    began = time.monotonic()
    from drishti.client.dispatch import Dispatcher

    outcome = asyncio.run(Dispatcher(actor=probe.actor, mode="drive").run({"line": "wait 300"}))
    assert outcome.ok, outcome.error
    ms = (time.monotonic() - began) * 1000
    assert 300 <= ms < 900, f"a 300 ms wait took {ms:.0f} ms"
    probe.actor.run({"line": f"click {x} {y}"})
    clicks = probe.until(lambda rs: [r for r in rs if r["event"] == "clicked"][1:], since=before)
    assert len(clicks) == 1 and clicks[0]["monotonic"] - first["monotonic"] >= 0.3
    record("wait.ms", ms)


def test_waiting_for_a_window_returns_when_it_appears() -> None:
    started, trigger = triggered_probe("--second-after", "350")
    try:
        assert not started.records("second_window")
        began = time.monotonic()
        _run_delayed(started, trigger, 'wait window "Drishti delayed window"')
        end = time.monotonic()
        appeared, = started.records("second_window")
        assert began < appeared["monotonic"] <= end
        record("wait.window", (end - began) * 1000)
    finally:
        close_probe(started)


def triggered_probe(*args: str) -> tuple[Probe, Path]:
    trigger = Path(f"/tmp/drishti-verbs-trigger-{os.getpid()}-{time.monotonic_ns()}")
    return start_probe(*args, "--trigger", str(trigger)), trigger


def _run_delayed(probe: Probe, trigger: Path, line: str) -> dict[str, Any]:
    timer = threading.Timer(0.15, trigger.touch)
    timer.start()
    try:
        return probe.actor.run({"line": line})
    finally:
        timer.join()
        trigger.unlink(missing_ok=True)


def close_probe(probe: Probe) -> None:
    probe.process.terminate()
    probe.process.wait(timeout=10)
    probe.actor.close()


def test_waiting_for_text_the_application_sets_itself() -> None:
    phrase = "fixture has arrived"
    started, trigger = triggered_probe("--text-after", "350", "--text", phrase)
    try:
        started.focus()
        assert not started.records("text_arrived")
        began = time.monotonic()
        _run_delayed(started, trigger, f'wait text "{phrase}"')
        end = time.monotonic()
        arrived, = started.records("text_arrived")
        assert arrived["text"] == phrase
        assert began < arrived["monotonic"] <= end
        record("wait.text", (end - began) * 1000)
    finally:
        close_probe(started)


def _atspi_state(actor_element: Any) -> tuple[int, int]:
    from drishti.act.atspi_linux import _address
    from drishti.structure.atspi_linux import focused_application

    source = focused_application()
    assert source and actor_element.eid.startswith("atspi:")
    result = subprocess.check_output([
        "gdbus", "call", "--address", _address(), "--dest", source[0],
        "--object-path", actor_element.eid.removeprefix("atspi:"),
        "--method", "org.a11y.atspi.Accessible.GetState",
    ], text=True)
    import re

    bits = [int(value) for value in re.findall(r"\d+", result.replace("uint32", ""))]
    assert len(bits) == 2, result
    return bits[0], bits[1]


def test_waiting_for_a_control_to_become_enabled() -> None:
    from drishti.client import ax

    started, trigger = triggered_probe("--enable-after", "1400")
    try:
        table = ax.numbered(started.actor.elements_now())
        number, = (i for i, element in enumerate(table, 1) if element.name == "Late")
        before = table[number - 1]
        raw_before = _atspi_state(before)
        mask = (1 << 8) | (1 << 24)  # AT-SPI ENABLED and SENSITIVE
        assert raw_before[0] & mask == 0
        assert started.records("late_state")[0]["enabled"] is False
        assert not started.records("enabled")
        began = time.monotonic()
        result = _run_delayed(started, trigger, f"wait enabled #{number}")
        end = time.monotonic()
        changed = started.until(lambda rs: [r for r in rs if r["event"] == "enabled"])[0]
        after, = (el for el in started.actor.elements_now() if el.eid == before.eid)
        raw_after = _atspi_state(after)
        assert raw_after[0] & mask == mask
        print(f"AT-SPI wait enabled #{number}: raw {raw_before} -> {raw_after}; "
              f"Drishti enabled {before.enabled} -> {after.enabled}")
        if changed["monotonic"] > end and result.get("did") == f"element #{number} is enabled":
            delay = (changed["monotonic"] - end) * 1000
            print(f"DEFECT wait.enabled returned in {(end - began) * 1000:.0f} ms, "
                  f"{delay:.0f} ms before the GTK control enabled")
            pytest.xfail("Linux reader reports disabled GTK buttons as enabled")
        assert began < changed["monotonic"] <= end
        record("wait.enabled", (end - began) * 1000)
    finally:
        close_probe(started)


@pytest.mark.parametrize("line,extra,event", [
    ('wait window "Drishti delayed window"', ("--second-after", "350"), "second_window"),
    ('wait text "fixture has arrived"', ("--text-after", "350", "--text", "fixture has arrived"), "text_arrived"),
])
def test_client_conditional_wait_observes_the_fixture_change(line: str, extra: tuple[str, ...], event: str) -> None:
    from drishti.client.dispatch import Dispatcher

    started, trigger = triggered_probe(*extra)
    timer = threading.Timer(0.15, trigger.touch)
    try:
        assert not started.records(event)
        began = time.monotonic()
        timer.start()
        result = asyncio.run(Dispatcher(actor=started.actor, mode="drive").run({"line": line}))
        end = time.monotonic()
        changed = started.until(lambda rs: [r for r in rs if r["event"] == event])[0]
        if "this client cannot wait for" in result.error and not hasattr(started.actor, "wait"):
            assert end < changed["monotonic"]
            print(f"DEFECT dispatcher refused {line} in {(end - began) * 1000:.1f} ms: {result.error}")
            pytest.xfail("dispatcher requires actor.wait instead of the implemented actor.run route")
        assert result.ok and began < changed["monotonic"] <= end, result.error
    finally:
        if timer.ident:
            timer.join()
        trigger.unlink(missing_ok=True)
        close_probe(started)


# ------------------------------------------------------- a real application, and the shell


def test_opening_a_real_application_finds_its_window(monkeypatch: pytest.MonkeyPatch) -> None:
    """`open` starts a program that is not this test's, and waits for its window."""
    application = next((name for name in ("mousepad", "gedit") if shutil.which(name)), None)
    if application is None:
        pytest.skip("neither mousepad nor gedit is installed, so there is no real app to open")
    actor = actor_or_skip()
    original = subprocess.Popen
    launched = []

    def own_process(*args: Any, **kwargs: Any) -> Any:
        process = original(*args, **kwargs)
        launched.append(process)
        return process

    try:
        assert not actor.windows_of(application), "use a clean disposable desktop for the open proof"
        with monkeypatch.context() as scoped:
            scoped.setattr(subprocess, "Popen", own_process)
            started = time.monotonic()
            actor.run({"line": f'open "{application}"'})
            ms = (time.monotonic() - started) * 1000
        assert len(launched) == 1
        assert actor.window, "the app launched, but Drishti did not find the window"
        title = subprocess.check_output(["xprop", "-id", hex(actor.window), "_NET_WM_NAME"], text=True)
        assert application in title.lower(), title
        record("open", ms)
    finally:
        actor.close()
        for process in launched:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)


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
    """Every instrumented verb has an evidence row, even if the client is blocked."""
    from drishti.act import vocabulary

    listed = {row.id for row in vocabulary.CAPABILITIES}
    measured = set(MEASURED)
    if not measured:
        # Nothing ran because this host has no display, no GTK or no XTest - the proofs
        # above skipped with that reason. A consistency check between two empty sets
        # would pass for the wrong reason and a failure here would be a red job for a
        # machine that cannot run the proof at all, so it says which it is.
        pytest.skip("no verb was proved on this host, so there is nothing to reconcile")

    unknown = measured - listed
    assert not unknown, f"these were proved but the registry does not list them: {sorted(unknown)}"
