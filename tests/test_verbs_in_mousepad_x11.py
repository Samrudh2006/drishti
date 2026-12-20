"""Actor verbs against an unmodified Mousepad window, with independent AT-SPI read-back.

Run on a disposable X11 desktop (`dbus-run-session -- xvfb-run`), not a user's editor.
The fixture supplies only document text; the editor, selections, menu and scroll bar are
Mousepad's own. This is not a shipped-client or a model-provider benchmark.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

import pytest

from tests.test_verbs_on_a_real_window import actor_or_skip

pytestmark = [pytest.mark.linux, pytest.mark.skipif(not sys.platform.startswith("linux"), reason="X11 only")]


def _until(read: Callable[[], Any], timeout: float = 5.0) -> Any:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if value := read():
            return value
        time.sleep(0.02)
    raise AssertionError("the expected Mousepad change was not observable")


def _walk(node: Any):
    yield node
    for child in node:
        if child is not None:
            yield from _walk(child)


@pytest.fixture
def editor(tmp_path: Path):
    if shutil.which("mousepad") is None:
        pytest.skip("Mousepad is not installed")
    atspi = pytest.importorskip("pyatspi")
    a = actor_or_skip()
    path = tmp_path / "verb-evidence.txt"
    body = "alpha bravo charlie delta\n" + "".join(f"line {i:04d} some content\n" for i in range(200))
    path.write_text(body, encoding="utf-8")
    process = subprocess.Popen(["mousepad", "--disable-server", str(path)])
    try:
        a.window = _until(lambda: next((w for w in a._windows() if path.name in a._title(w)), None))
        a._x.raise_and_focus(a.window)
        def app_now() -> Any:
            return next((node for node in atspi.Registry.getDesktop(0) if node and node.name.lower() == "mousepad"), None)
        app = _until(app_now)
        text_node = _until(lambda: next((n for n in _walk(app) if n.getRoleName() == "text"
                                        and n.queryText().characterCount == len(body)), None))
        yield a, atspi, app, text_node, body
    finally:
        process.terminate()
        process.wait(timeout=5)
        a.close()


def _point(atspi: Any, text: Any, offset: int, right: bool = False) -> tuple[int, int]:
    x, y, w, h = text.getCharacterExtents(offset, atspi.DESKTOP_COORDS)
    assert w > 0 and h > 0 and x >= 0 and y >= 0
    return (x + (w - 1 if right else 1), y + h // 2)


def _selected(text: Any) -> str:
    if not text.getNSelections():
        return ""
    start, end = text.getSelection(0)
    return text.getText(start, end)


def _observe(name: str, actor: Any, line: str, read: Callable[[], Any]) -> Any:
    began = time.monotonic()
    actor.run({"line": line})
    value = _until(read)
    print(f"MOUSEPAD {name} {(time.monotonic() - began) * 1000:.1f} ms to independent observation")
    return value


def test_mousepad_drag_selects_text(editor: Any) -> None:
    a, atspi, _, node, _ = editor
    text = node.queryText()
    assert not _selected(text)
    x, y = _point(atspi, text, 0)
    xx, yy = _point(atspi, text, 4, right=True)
    assert _observe("drag.two-points", a, f"drag {x} {y} {xx} {yy}", lambda: _selected(text) == "alpha")


@pytest.mark.parametrize("form", ["double {x} {y}", "click {x} {y} x2"])
def test_mousepad_double_selects_one_word(editor: Any, form: str) -> None:
    a, atspi, _, node, _ = editor
    text = node.queryText()
    assert not _selected(text)
    x, y = _point(atspi, text, 8)
    kind = "double" if form.startswith("double") else "click.repeat"
    assert _observe(kind, a, form.format(x=x, y=y), lambda: _selected(text) == "bravo")


def test_mousepad_right_click_shows_its_context_menu(editor: Any) -> None:
    a, atspi, app, node, _ = editor
    x, y = _point(atspi, node.queryText(), 8)
    def menu_visible() -> bool:
        return any(n.getRoleName() in {"menu", "menu item"} and n.name.strip() == "Paste"
                   and n.getState().contains(atspi.STATE_SHOWING) for n in _walk(app))
    assert not menu_visible()
    assert _observe("click.right", a, f"click {x} {y} right", menu_visible)


def test_mousepad_hotkey_selects_the_document(editor: Any) -> None:
    a, _, _, node, body = editor
    text = node.queryText()
    assert not _selected(text)
    assert _observe("press.chord", a, "press ctrl+a", lambda: _selected(text) == body)


def test_mousepad_scroll_down_phrase_moves_view_and_up_moves_it_back(editor: Any) -> None:
    from drishti.instant import match

    a, atspi, app, node, _ = editor
    scroll, = (n.queryValue() for n in _walk(app) if n.getRoleName() == "scroll bar"
               and n.queryValue().maximumValue > 0)
    x, y = _point(atspi, node.queryText(), 7)
    assert scroll.currentValue == 0
    intent = match("scroll down", platform="linux", app="mousepad")
    assert intent and intent.kind == "scroll" and intent.dy > 0
    bottom = _observe("scroll.down (instant grammar)", a, f"scroll {x} {y} {intent.dx} {intent.dy}",
                      lambda: scroll.currentValue if scroll.currentValue > 0 else None)
    after = _observe("scroll.up", a, f"scroll {x} {y} 0 -{intent.dy}",
                     lambda: (scroll.currentValue,) if scroll.currentValue < bottom else None)
    print(f"MOUSEPAD scroll adjustment 0 -> {bottom:g} -> {after[0]:.2f} px")


def test_mousepad_clipboard_round_trip(editor: Any) -> None:
    a, _, _, node, body = editor
    text = node.queryText()
    if shutil.which("xclip") is None:
        pytest.skip("xclip is not installed")
    # An independent process reads the X clipboard; then the unmodified editor
    # pastes it and independently exposes its buffer over AT-SPI.
    a.run({"line": "press ctrl+end"})
    started = time.monotonic()
    a.run({"line": 'clipboard write "clipboard marker"'})
    assert subprocess.check_output(["xclip", "-selection", "clipboard", "-o"], text=True) == "clipboard marker"
    written_ms = (time.monotonic() - started) * 1000
    assert _observe("clipboard.write (paste check)", a, "press ctrl+v",
                    lambda: text.getText(0, -1).endswith("clipboard marker"))
    print(f"MOUSEPAD clipboard.write {written_ms:.1f} ms to independent X selection read")
    a.run({"line": "press ctrl+a"})
    a.run({"line": "press ctrl+c"})
    expected = body + "clipboard marker"
    assert _until(lambda: subprocess.check_output(["xclip", "-selection", "clipboard", "-o"],
                                                 text=True) == expected)
    began = time.monotonic()
    assert a.run({"line": "clipboard read"}).get("text") == expected
    print(f"MOUSEPAD clipboard.read {(time.monotonic() - began) * 1000:.1f} ms to returned text")
