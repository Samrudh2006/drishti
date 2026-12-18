"""Reading the brain's lines: the grammar, and the refusals.

The brain writes most lines the way the model did, so these are the forms it
actually sends - `click 10, 20`, `hotkey ctrl+t`, `type hello` - plus the element
forms and the drawing lines, which arrive only for clients that offer them.
"""

from __future__ import annotations

import pytest

from drishti.client.lines import BadLine, parse


def test_a_pointer_line_takes_spaces_or_commas() -> None:
    assert parse("click 10, 20").args == {"x": 10, "y": 20, "button": "left", "count": 1}
    assert parse("move 640 360").args == {"x": 640, "y": 360}
    # A two-point drag is the command it has always been: four numbers, no path.
    assert parse("drag 1 2 3 4").args == {"x1": 1, "y1": 2, "x2": 3, "y2": 4}
    assert parse("scroll 5 6 -3 120").args == {"x": 5, "y": 6, "dx": -3, "dy": 120}


def test_a_drag_is_a_path_and_not_only_two_ends() -> None:
    """A stroke, a slider and a selection are the same verb with more points."""
    line = parse("drag 1 2 3 4 5 6")
    assert line.args["points"] == [[1, 2], [3, 4], [5, 6]]
    # The two-point names still read the ends, for everything that thinks in two.
    assert (line.args["x1"], line.args["y1"], line.args["x2"], line.args["y2"]) == (1, 2, 3, 4)
    with pytest.raises(BadLine, match="whole number of points"):
        parse("drag 1 2 3")
    with pytest.raises(BadLine, match="at most"):
        parse("drag " + " ".join(str(n) for n in range(1, 19)))


def test_a_right_click_is_the_same_verb_however_it_is_spelled() -> None:
    """`rightclick 40 50` used to be a left click with nothing said."""
    assert parse("rightclick 40 50").args["button"] == "right"
    assert parse("click 40 50 right").args["button"] == "right"
    assert parse("double 40 50 right").args["button"] == "right"
    assert parse("click 40 50").args["button"] == "left"


def test_a_wait_is_a_sleep_or_something_to_wait_for() -> None:
    assert parse("wait 500").args == {"ms": 500}
    assert parse('wait window "Save As"').args == {"kind": "window", "text": "Save As", "ms": 10_000}
    assert parse('wait text "All changes saved"').args == {
        "kind": "text",
        "text": "All changes saved",
        "ms": 10_000,
    }
    assert parse("wait enabled #4").args == {"kind": "enabled", "n": 4, "ms": 10_000}
    with pytest.raises(BadLine, match="quotes"):
        parse("wait window")
    with pytest.raises(BadLine, match="#N"):
        parse("wait enabled 4")


def test_a_click_can_name_its_button_and_count() -> None:
    line = parse("click 10 20 right x2")
    assert line.args["button"] == "right"
    assert line.args["count"] == 2
    with pytest.raises(BadLine):
        parse("click 10 20 sideways")


def test_a_fractional_coordinate_rounds_to_a_whole_pixel() -> None:
    assert parse("click 10.4 20.6").args["x"] == 10
    assert parse("click 10.4 20.6").args["y"] == 21


def test_text_keeps_its_quotes_escapes_and_newlines() -> None:
    assert parse('type "hello"').args["text"] == "hello"
    assert parse("type hello world").args["text"] == "hello world"
    assert parse(r'type "one\ntwo"').args["text"] == "one\ntwo"
    # An escape we do not know stays as typed: what the brain checked is what
    # gets typed.
    assert parse(r'type "a\qb"').args["text"] == r"a\qb"
    with pytest.raises(BadLine):
        parse('type "unterminated')


def test_a_key_combination_is_split_into_keys() -> None:
    assert parse("press ctrl+t").args["keys"] == ["ctrl", "t"]
    assert parse("hotkey cmd + shift + t").args["keys"] == ["cmd", "shift", "t"]
    assert parse("press cmd++").args["keys"] == ["cmd", "+"]
    assert parse("press return").args["keys"] == ["return"]
    with pytest.raises(BadLine):
        parse("press")


def test_a_command_and_a_file_are_their_own_lane() -> None:
    """They change the machine, not the screen, and they name a path or a command."""
    run = parse('run "git status"')
    assert (run.verb, run.lane, run.args) == ("run", "file", {"command": "git status"})
    assert parse('run "npm test" in "C:/work"').args == {"command": "npm test", "dir": "C:/work"}
    read = parse('read "C:/work/notes.txt"')
    assert (read.lane, read.args) == ("file", {"path": "C:/work/notes.txt"})
    write = parse('write "out.txt" "hello"')
    assert write.args == {"path": "out.txt", "text": "hello"}
    with pytest.raises(BadLine, match="in quotes"):
        parse("run git status")
    with pytest.raises(BadLine, match="path in quotes"):
        parse("read")
    # One quoted string is the alias it always was: `write "hello"` types it. Only a
    # path and a body together reach the file verb.
    assert parse('write "hello"').verb == "type"


def test_the_clipboard_is_a_file_lane_verb() -> None:
    assert parse("clipboard read").args == {"op": "read"}
    assert parse('clipboard write "hello"').args == {"op": "write", "text": "hello"}
    with pytest.raises(BadLine, match="read or write"):
        parse("clipboard wipe")


def test_element_lines_are_their_own_lane() -> None:
    press = parse("press #2")
    assert (press.verb, press.lane, press.element) == ("press #", "element", 2)
    typed = parse('type #2 "hello"')
    assert (typed.lane, typed.element, typed.args["text"]) == ("element", 2, "hello")
    assert parse("focus #9").element == 9
    with pytest.raises(BadLine):
        parse("type #2 hello")  # the text of an element line is quoted
    with pytest.raises(BadLine):
        parse("press #0")


def test_open_needs_a_name_and_is_an_app_line() -> None:
    line = parse('open "Notepad"')
    assert (line.lane, line.args["target"]) == ("app", "Notepad")
    with pytest.raises(BadLine):
        parse("open")


def test_a_wait_is_bounded_and_silent() -> None:
    assert parse("wait 250").args["ms"] == 250
    assert parse("wait 250").lane == "wait"
    with pytest.raises(BadLine):
        parse("wait 99999")


def test_the_lines_that_post_nothing_are_recognised_not_refused() -> None:
    for line in ("say something", "done", "note x", "task y", "inspect", "point"):
        assert parse(line).lane == "silent", line


def test_drawing_lines_are_drawing_not_unknown() -> None:
    for line in ('box 1 2 3 4 "here"', "circle 5 5 10", "clear", 'answer "# hi"'):
        assert parse(line).lane == "draw", line


def test_an_unknown_word_is_refused_with_words_a_person_can_read() -> None:
    with pytest.raises(BadLine) as caught:
        parse("teleport 1 2")
    assert "teleport" in caught.value.words
    with pytest.raises(BadLine):
        parse("")


def test_the_client_reports_what_is_in_front_with_every_frame() -> None:
    """The brain cannot choose the screen lane without this, so it goes with the frame."""
    import asyncio
    from typing import Any

    from drishti.client import app as client_app

    sent: list[tuple[str, dict[str, Any]]] = []

    class FakeWS:
        async def send(self, payload: Any) -> None:
            sent.append(("raw", {"bytes": len(payload)}))

    client = client_app.Client("ws://127.0.0.1:1", mode="dry-run")
    client._ws = FakeWS()
    client.send = lambda kind, data: _record(sent, kind, data)  # type: ignore[method-assign]
    asyncio.run(client.frame(b"\xff\xd8\xff\xd9", width=100, height=60))
    kinds = [kind for kind, _ in sent]
    assert "media.frame.meta" in kinds
    assert "client.state" in kinds
    state = dict(sent[kinds.index("client.state")][1])
    assert "frontmost_app" in state


def _record(sent: list, kind: str, data: dict) -> object:
    async def go() -> None:
        sent.append((kind, data))

    return go()


def test_the_frontmost_field_is_empty_rather_than_guessed_when_it_cannot_be_read(monkeypatch) -> None:
    import asyncio

    from drishti.client import app as client_app, win_input

    monkeypatch.setattr(win_input, "foreground_app", lambda dlls=None: "")
    sent: list[tuple[str, dict]] = []

    class FakeWS:
        async def send(self, payload: object) -> None:
            pass

    client = client_app.Client("ws://127.0.0.1:1", mode="dry-run")
    client._ws = FakeWS()
    client.send = lambda kind, data: _record(sent, kind, data)  # type: ignore[method-assign]
    asyncio.run(client.state())
    assert sent == [("client.state", {"frontmost_app": None})]  # None, not "": unknown looks unknown


def test_a_normalized_coordinate_is_refused_rather_than_rounded_to_the_corner() -> None:
    """`0.42 0.37` is a position on a 0-1 grid, and rounding it clicks the corner.

    A whole 0 is a real corner click and stays allowed; a decimal below 1 is refused,
    with words that say what it looks like, because after rounding the two cases are
    indistinguishable.
    """
    for line in ("click 0.42 0.37", "click -0.4 0.2", "scroll 0.5 0.5"):
        with pytest.raises(BadLine) as caught:
            parse(line)
        assert "normalized coordinate" in str(caught.value), (line, str(caught.value))


def test_a_whole_zero_is_still_a_corner_click() -> None:
    """The guard: an integer zero is a legitimate position."""
    line = parse("click 0 0")
    assert (line.args["x"], line.args["y"]) == (0, 0)


def test_a_fractional_wait_is_refused_rather_than_silently_rounded_away() -> None:
    """`wait 0.5` used to round to 0 ms: a person asked for half a second and got none."""
    with pytest.raises(BadLine) as caught:
        parse("wait 0.5")
    assert "whole number of milliseconds" in str(caught.value), str(caught.value)
    assert parse("wait 250").args["ms"] == 250  # the guard: whole milliseconds still work
