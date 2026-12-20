"""The Linux actor: the same verbs as Windows, on a real X11 desktop.

The proof that matters is the first test: a plan line of "click X Y" fires a real
button's own callback in a real window. That is what "Linux can act" means, and
nothing short of it counts.

These need an X server and skip, with the reason, without one. CI runs them under
Xvfb (`xvfb-run -a`).
"""

from __future__ import annotations

import sys
import time

import pytest

pytestmark = [
    pytest.mark.linux,
    pytest.mark.skipif(not sys.platform.startswith("linux"), reason="this is the Linux actor"),
]


def _actor():
    from drishti.actor_linux import LinuxActor, have_actor

    if not have_actor():
        pytest.skip("no X display with the XTest extension on this host")
    return LinuxActor()


def test_click_save_fires_the_buttons_own_callback() -> None:
    tk = pytest.importorskip("tkinter")
    actor = _actor()
    root = tk.Tk()
    root.title("Save As")
    root.geometry("420x260+120+90")
    hits: list[float] = []
    button = tk.Button(root, text="Save", command=lambda: hits.append(time.monotonic()))
    button.place(x=40, y=40, width=160, height=48)
    try:
        root.update()
        time.sleep(0.2)
        cx = button.winfo_rootx() + button.winfo_width() // 2
        cy = button.winfo_rooty() + button.winfo_height() // 2
        done = actor.run({"line": f"click {cx} {cy}"})
        for _ in range(100):
            root.update()
            if hits:
                break
            time.sleep(0.02)
        assert hits, "the actor's click did not reach the button"
        assert done["did"] == f"click {cx} {cy}"
    finally:
        root.destroy()
        actor.close()


def test_the_window_layer_finds_a_real_window_by_class_and_title() -> None:
    tk = pytest.importorskip("tkinter")
    actor = _actor()
    root = tk.Tk()
    root.title("Save As")
    root.geometry("420x260+120+90")
    try:
        root.update()
        found = [w for w in actor._windows() if actor._title(w) == "Save As"]
        assert found, "the actor did not see a window it is looking at"
        left, top, width, height = actor._x.rect(found[-1])
        assert (left, top, width, height) == (120, 90, 420, 260)
    finally:
        root.destroy()
        actor.close()


def test_press_and_type_reach_a_real_entry() -> None:
    tk = pytest.importorskip("tkinter")
    actor = _actor()
    root = tk.Tk()
    entry = tk.Entry(root)
    entry.place(x=20, y=20, width=300, height=32)
    try:
        root.update()
        entry.focus_force()
        root.update()
        assert actor.run({"line": "type hi"})["did"].startswith("typed 2 chars")
        for _ in range(100):
            root.update()
            if entry.get() == "hi":
                break
            time.sleep(0.02)
        assert entry.get() == "hi"
    finally:
        root.destroy()
        actor.close()


def test_read_back_is_honest_about_not_reading_yet() -> None:
    """No AT-SPI reader means no claim: the ack must not carry a text it never read."""
    actor = _actor()
    try:
        assert actor._read_back("anything") is None
        assert actor.read_text() is None  # not a file: a control's own text
    finally:
        actor.close()


def test_an_unknown_verb_is_refused_by_the_shared_grammar() -> None:
    from drishti.actor import Unsupported

    actor = _actor()
    try:
        with pytest.raises(Unsupported):
            actor.run({"line": "teleport 1 2"})
    finally:
        actor.close()


def test_a_chord_reaches_the_window_that_has_focus() -> None:
    """`press ctrl+k` is the one verb the Linux actor used to refuse.

    Windows builds one SendInput array for a chord; here the same events are posted
    one at a time through XTest, so the order - modifiers down, the key, everything
    up - is the whole contract. This is the proof that the order is right: the app's
    own binding fires.
    """
    tk = pytest.importorskip("tkinter")
    actor = _actor()
    root = tk.Tk()
    root.geometry("420x260+120+90")
    hits: list[str] = []
    root.bind_all("<Control-k>", lambda event: hits.append("ctrl+k"))
    try:
        root.update()
        root.focus_force()
        root.update()
        assert actor.run({"line": "press ctrl+k"})["did"] == "pressed ctrl+k"
        for _ in range(100):
            root.update()
            if hits:
                break
            time.sleep(0.02)
        assert hits == ["ctrl+k"]
    finally:
        root.destroy()
        actor.close()


def test_a_chord_with_an_unknown_key_posts_nothing() -> None:
    """The check runs before the first event, so no modifier is left held down."""
    from drishti.actor import Unsupported

    actor = _actor()
    try:
        with pytest.raises(Unsupported, match="nosuchkey"):
            actor.run({"line": "press ctrl+nosuchkey"})
    finally:
        actor.close()
