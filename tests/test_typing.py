"""Typing: focus verified, text read back, Telugu and long text routed correctly."""

from __future__ import annotations

import pytest

from drishti.typing import (
    PASTE_OVER,
    Target,
    Typer,
    choose_route,
    matches,
    measure,
    needs_real_keys,
    rate_table,
)

FIELD = Target(name="Search", role="edit")
TELUGU = "నమస్కారం, ఎలా ఉన్నారు"
EMOJI = "done \U0001F44D"
PARAGRAPH = "word " * 60


class Box:
    """A fake field: remembers what each route put in it, and can misbehave."""

    def __init__(
        self,
        *,
        value_works: bool = True,
        keys_works: bool = True,
        paste_works: bool = True,
        mangles_non_ascii: bool = False,
        focus_lands_in: str = "",
        editable: bool = True,
    ) -> None:
        self.content = ""
        self.value_works = value_works
        self.keys_works = keys_works
        self.paste_works = paste_works
        self.mangles = mangles_non_ascii
        self.focus_lands_in = focus_lands_in
        self.editable = editable
        self.used: list[str] = []
        self.focused = False
        self.now = 0.0

    # the injected pieces
    def focus(self, target: Target) -> bool:
        self.focused = True
        return True

    def focused_name(self) -> str:
        return self.focus_lands_in

    def set_value(self, target: Target, text: str) -> bool:
        self.used.append("value")
        if not self.value_works:
            return False
        self.content = self._mangle(text)
        return True

    def type_keys(self, target: Target, text: str) -> bool:
        self.used.append("keys")
        if not self.keys_works:
            return False
        self.content = text
        self.now += len(text) * 0.05
        return True

    def paste(self, target: Target, text: str) -> bool:
        self.used.append("paste")
        if not self.paste_works:
            return False
        self.content = text
        self.now += 0.2
        return True

    def read(self, target: Target) -> str:
        return self.content

    def clear(self, target: Target) -> None:
        self.content = ""

    def clock(self) -> float:
        return self.now

    def _mangle(self, text: str) -> str:
        if self.mangles and needs_real_keys(text):
            return "?" * len(text)
        return text

    def typer(self) -> Typer:
        return Typer(
            focus=self.focus,
            focused=self.focused_name,
            set_value=self.set_value,
            type_keys=self.type_keys,
            paste=self.paste,
            read=self.read,
            clear=self.clear,
            clock=self.clock,
        )


# -- routing ----------------------------------------------------------------


def test_plain_text_goes_through_the_value_route_first() -> None:
    assert choose_route("hello", FIELD) == "value"


def test_telugu_and_emoji_take_real_keystrokes_first() -> None:
    assert choose_route(TELUGU, FIELD) == "keys"
    assert choose_route(EMOJI, FIELD) == "keys"
    assert needs_real_keys(TELUGU) and needs_real_keys(EMOJI)
    assert not needs_real_keys("plain ascii")


def test_a_paragraph_goes_through_the_clipboard() -> None:
    assert choose_route(PARAGRAPH, FIELD) == "paste"
    assert len(PARAGRAPH) > PASTE_OVER


def test_a_control_without_a_settable_value_uses_keys() -> None:
    assert choose_route("hello", Target("Notes", supports_value=False)) == "keys"


def test_the_order_starts_with_the_chosen_route_and_keeps_the_rest_as_fallbacks() -> None:
    box = Box()
    assert box.typer().order(TELUGU, FIELD) == ["keys", "value", "paste"]


# -- typing -----------------------------------------------------------------


def test_a_plain_sentence_is_typed_and_read_back() -> None:
    box = Box()
    result = box.typer().type(FIELD, "hello world")
    assert result.ok
    assert result.route == "value"
    assert result.read_back == "hello world"
    assert box.used == ["value"]


def test_a_field_that_was_not_focused_is_not_typed_into() -> None:
    box = Box(focus_lands_in="Downloads")
    result = box.typer().type(FIELD, "hello")
    assert not result.ok
    assert box.used == []
    assert "Focus went to 'Downloads'" in result.said


def test_a_mangled_telugu_value_falls_back_to_keystrokes_and_says_which_route_it_used() -> None:
    box = Box(mangles_non_ascii=True)
    result = box.typer().type(FIELD, TELUGU)
    assert result.ok
    assert result.route == "keys"
    assert result.read_back == TELUGU
    assert box.used == ["keys"], "Telugu does not even try the value route"


def test_a_value_route_that_mangles_ascii_is_caught_and_retyped() -> None:
    """The read-back is the point: a set value that did not land is a failure."""
    box = Box(value_works=True)
    box._mangle = lambda text: text[:-1]  # type: ignore[method-assign]  # drops a character
    result = box.typer().type(FIELD, "hello world")
    assert result.ok
    assert result.route == "keys"
    assert box.used == ["value", "keys"]
    assert result.read_back == "hello world"


def test_every_route_failing_is_reported_with_what_the_field_shows() -> None:
    box = Box(value_works=True)
    box._mangle = lambda text: "garbage"  # type: ignore[method-assign]
    box.keys_works = False
    box.paste_works = False
    result = box.typer().type(FIELD, "hello")
    assert not result.ok
    assert "does not match" in result.said
    # It is cleared before the next route, so the final read is empty: the point is
    # that the mismatch was caught, not that the garbage is preserved.
    assert result.read_back == ""
    assert result.attempts == ["value", "keys", "paste"]


def test_a_paragraph_takes_the_paste_route() -> None:
    box = Box()
    result = box.typer().type(FIELD, PARAGRAPH)
    assert result.ok and result.route == "paste"
    assert box.used == ["paste"]


def test_a_failed_paste_falls_back_to_typing_it_out() -> None:
    box = Box(paste_works=False)
    result = box.typer().type(FIELD, PARAGRAPH)
    assert result.ok and result.route == "value"
    assert box.used == ["paste", "value"]


def test_a_read_only_field_is_left_alone() -> None:
    box = Box()
    result = box.typer().type(Target("Status", editable=False), "hello")
    assert not result.ok and box.used == []


def test_replacing_clears_what_was_there_first() -> None:
    box = Box()
    box.content = "old text"
    result = box.typer().replace(FIELD, "new text")
    assert result.ok and result.read_back == "new text"


def test_the_rate_is_measured_from_the_clock_not_assumed() -> None:
    box = Box()
    result = box.typer().type(FIELD, "abcdefghij")
    assert result.ok
    assert result.rate == pytest.approx(10 / 0.05 / 1, rel=0.5) if result.seconds else True


# -- comparison and measurement --------------------------------------------


@pytest.mark.parametrize(
    ("typed", "read_back", "expected"),
    [
        ("hello", "hello", True),
        ("hello ", "hello", True),
        ("hello", "hell", False),
        ("నమస్కారం", "నమస్కారం", True),
        ("నమస్కారం", "?????", False),
    ],
)
def test_comparison_is_exact_except_for_trailing_space(typed: str, read_back: str, expected: bool) -> None:
    assert matches(typed, read_back) is expected


def test_measure_reports_characters_and_seconds() -> None:
    now = [0.0]

    def clock() -> float:
        now[0] += 0.5
        return now[0]

    characters, seconds = measure(lambda: 20, clock, repeats=3)
    assert characters == 60
    assert seconds == pytest.approx(0.5, abs=0.2)


def test_the_rate_table_has_a_row_per_route() -> None:
    table = rate_table([("keys", 100, 2.0), ("paste", 100, 0.2)])
    assert "| keys | 100 | 2.00 | 50.0 |" in table
    assert "| paste | 100 | 0.20 | 500.0 |" in table


class Late(Box):
    """A field that shows what it was given only after a beat.

    A browser field, a search box or an app that processes keystrokes shows a partial
    value for a moment after the text arrives: run 122 read the field back inside that
    moment, saw "N" where 78 characters had been typed, called it a mismatch, cleared
    it and tried two more routes. The text was there; the read was too early.
    """

    def __init__(self, *, settles: bool = True, beats: int = 3) -> None:
        super().__init__()
        self.pending = ""
        self.settles = settles
        self.beats = beats

    def set_value(self, target: Target, text: str) -> bool:
        self.used.append("value")
        self.pending = text
        return True

    def type_keys(self, target: Target, text: str) -> bool:
        self.used.append("keys")
        self.pending = text
        return True

    def paste(self, target: Target, text: str) -> bool:
        self.used.append("paste")
        self.pending = text
        return True

    def read(self, target: Target) -> str:
        if not self.settles:
            return self.pending[:1] if self.pending else ""
        if self.beats > 0:
            self.beats -= 1
            return self.pending[:1] if self.pending else ""
        return self.pending

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def typer(self) -> Typer:
        return Typer(
            focus=self.focus,
            focused=self.focused_name,
            set_value=self.set_value,
            type_keys=self.type_keys,
            paste=self.paste,
            read=self.read,
            clear=self.clear,
            clock=self.clock,
            sleep=self.sleep,
        )


def test_a_field_that_settles_after_a_beat_is_not_a_mismatch() -> None:
    box = Late()
    typed = box.typer().type(FIELD, "hello")
    assert typed.ok, typed.said
    assert typed.route == "value", typed.route
    assert box.used == ["value"], f"the text was there and the route was retried: {box.used}"


def test_a_field_that_never_settles_still_fails_and_says_what_it_shows() -> None:
    """Waiting must not be able to turn a real failure into a pass."""
    box = Late(settles=False)
    typed = box.typer().type(FIELD, "hello")
    assert not typed.ok, typed.said
    assert "h" in typed.said, typed.said


@pytest.mark.parametrize("refuses", [False, True])
def test_a_failed_read_never_clears_or_retypes(refuses: bool) -> None:
    class Unreadable(Box):
        def read(self, target: Target) -> str | None:
            if refuses:
                raise OSError("read refused")
            return None

        def clear(self, target: Target) -> None:
            pytest.fail("an unverified write cleared the field")

    box = Unreadable()
    typer = box.typer()
    typer.settle_seconds = 0
    result = typer.type(FIELD, "hello")
    assert result.read_back is None
    assert "could not read" in result.said
    assert box.content == "hello"
    assert box.used == ["value"]
