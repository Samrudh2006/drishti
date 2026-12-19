"""The Linux input backend against a real X server.

The claim this file has to prove is the one that matters: a click we post lands
on a real control, the way a person's click does. A fake X server cannot prove
it, so these tests need a display and skip with the reason when there is none.
CI runs them under Xvfb (`xvfb-run -a`), which is a real X server with a real
XTEST extension; a bare `pytest` on a desktop runs them on the desktop.

The keymap tests are pure and run everywhere: they decide which keysym a
character means, which is the part that would silently type the wrong letter.
"""

from __future__ import annotations

import sys
import time

import pytest

from drishti.act.events import OSEvent

pytestmark = [
    pytest.mark.linux,
    pytest.mark.skipif(
        not sys.platform.startswith("linux"), reason="this is the Linux input backend"
    ),
]


def _backend():
    from drishti.act import linux

    if not linux.available():
        pytest.skip("no X display with the XTest extension on this host")
    return linux.LinuxBackend()


def test_a_click_lands_on_a_real_button() -> None:
    tk = pytest.importorskip("tkinter")
    backend = _backend()
    root = tk.Tk()
    hits: list[float] = []
    button = tk.Button(root, text="press me", command=lambda: hits.append(time.monotonic()))
    button.place(x=40, y=40, width=180, height=56)
    try:
        root.update()
        time.sleep(0.2)
        cx = button.winfo_rootx() + button.winfo_width() // 2
        cy = button.winfo_rooty() + button.winfo_height() // 2
        backend.post(OSEvent(kind="mouse_move", x=float(cx), y=float(cy)))
        backend.post(OSEvent(kind="mouse_down", x=float(cx), y=float(cy), button="left"))
        backend.post(OSEvent(kind="mouse_up", x=float(cx), y=float(cy), button="left"))
        for _ in range(100):
            root.update()
            if hits:
                break
            time.sleep(0.02)
        assert hits, "the click did not reach the button"
    finally:
        root.destroy()
        backend.close()


def test_the_pointer_moves_where_it_is_told() -> None:
    backend = _backend()
    try:
        backend.post(OSEvent(kind="mouse_move", x=120.0, y=90.0))
        backend._x.sync()
        assert backend._x.pointer() == (120.0, 90.0)
    finally:
        backend.close()


def _pump(root: object, backend: object, text: str, until: object, timeout: float = 3.0) -> None:
    """Type in a worker thread while the window's own loop runs here.

    This is what a real session looks like and it is the only way the keymap path
    can work at all: the application learns a remapped keycode from a MappingNotify
    on its own event queue, so a test that posts the whole keystroke before letting
    the window read its queue can never see the character - it restores the map
    first. A thread with its own X connection types; the main thread keeps pumping
    the window, exactly as a running app would.
    """
    import threading

    done = threading.Event()

    def type_it() -> None:
        try:
            backend.post(OSEvent(kind="unicode", text=text))  # type: ignore[attr-defined]
        finally:
            done.set()

    worker = threading.Thread(target=type_it)
    worker.start()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        root.update()  # type: ignore[attr-defined]
        if until():  # type: ignore[operator]
            break
        time.sleep(0.01)
    worker.join(timeout=1.0)


def test_typed_text_reaches_a_real_entry() -> None:
    """Typing goes through the keymap path: a character the layout has types."""
    tk = pytest.importorskip("tkinter")
    backend = _backend()
    root = tk.Tk()
    entry = tk.Entry(root)
    entry.place(x=20, y=20, width=300, height=32)
    try:
        root.update()
        entry.focus_force()
        root.update()
        _pump(root, backend, "hi", lambda: entry.get() == "hi")
        assert entry.get() == "hi"
    finally:
        root.destroy()
        backend.close()


def test_a_spare_keycode_press_delivers_its_keypress() -> None:
    """The remap path: a keycode bound to a keysym really types that keysym.

    This is the half of typing that can be proven here. What cannot be, and is
    therefore not claimed: a keysym outside ASCII types nothing into an
    application on this X server. That was measured on Tk and on GTK 3.24 (a real
    Gtk.Entry under Xvfb), so it is the server's keymap translation and not one
    toolkit's quirk - the press arrives and the character does not. Typing
    non-Latin text on Linux therefore needs a clipboard path, which is not
    written yet. Named keys and ASCII text are what is proven here.
    """
    tk = pytest.importorskip("tkinter")
    backend = _backend()
    x = backend._x
    lo, hi = x.keycode_range()
    spare = next(
        (code for code in range(hi, lo - 1, -1) if (lambda ks: ks and not any(ks))(x.keymap(code, 1)[0])),
        None,
    )
    assert spare is not None, "no spare keycode on this keyboard"
    keysyms, width = x.keymap(spare, 1)
    root = tk.Tk()
    entry = tk.Entry(root)
    entry.place(x=20, y=20, width=300, height=32)
    try:
        root.update()
        entry.focus_force()
        root.update()
        x.set_keymap(spare, width, [ord("a")] + [0] * (width - 1))
        import threading

        def press() -> None:
            time.sleep(0.15)  # let the window read the new map first
            x.key(spare, True)
            x.key(spare, False)
            x.flush()

        worker = threading.Thread(target=press)
        worker.start()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            root.update()
            if entry.get():
                break
            time.sleep(0.01)
        worker.join(timeout=1.0)
        assert entry.get() == "a"
    finally:
        x.set_keymap(spare, width, keysyms)
        root.destroy()
        backend.close()


def test_the_keysym_for_a_character() -> None:
    from drishti.act.linux import _keysym_for_char

    assert _keysym_for_char("a") == ord("a")
    assert _keysym_for_char("\u00e9") == 0xE9  # Latin-1 keysyms are the code point
    assert _keysym_for_char("\u0c26") == 0x01000000 | 0x0C26


def test_a_key_name_the_layout_lacks_is_refused_not_ignored() -> None:
    backend = _backend()
    try:
        with pytest.raises(ValueError):
            backend.post(OSEvent(kind="key_down", key="nosuchkey"))
    finally:
        backend.close()


def test_every_function_key_the_grammar_accepts_has_its_x11_keysym_name() -> None:
    """X11 spells them in capitals, and XStringToKeysym is case-sensitive.

    A literal copy of the canonical names resolves to no keysym at all, so every
    function key would be refused on Linux with "X11 has no keysym for 'f5'".
    """
    from drishti.act import linux
    from drishti.engine.keys import FUNCTION_KEYS

    assert linux.KEYSYMS["f5"] == "F5"
    assert linux.KEYSYMS["f13"] == "F13"
    assert linux.KEYSYMS["f24"] == "F24"
    assert FUNCTION_KEYS <= set(linux.KEYSYMS)


def test_pressing_f5_resolves_to_the_f5_keysym() -> None:
    """The keysym itself, not merely that nothing raised: F5 is XK_F5, 0xFFC2."""
    from drishti.act import linux
    from drishti._x11 import open_display

    if not linux.available():
        pytest.skip("no X display with the XTest extension on this host")
    x = open_display()
    try:
        assert x.keysym(linux.KEYSYMS["f5"]) == 0xFFC2
        code = x.keycode(0xFFC2)
        assert code, "F5 is not on this keyboard layout"
        keysyms, _ = x.keymap(code, 1)
        assert keysyms[0] == 0xFFC2, "the keycode presses something other than F5"
    finally:
        x.close()


def test_the_backend_takes_f5_all_the_way_to_a_keycode() -> None:
    backend = _backend()
    try:
        assert backend._keycode("f5") == backend._x.keycode(0xFFC2)
    finally:
        backend.close()
