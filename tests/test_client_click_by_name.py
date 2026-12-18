"""Clicking a control by its name, and failing loudly when the name is not there.

The product's claim is one sentence: Drishti clicks a control by its name instead of
guessing a pixel. A click that cannot say which element it hit is not evidence, so the
check prints the count searched, the element's number, role and title, and where the
pointer went - and exits 10 with the nearest titles when nothing carries the name.
"""

from __future__ import annotations

import argparse
from typing import Any

from drishti.client import __main__ as entry
from drishti.client import byname
from drishti.structure.elements import Element, Rect


def el(name: str, role: str = "button", x: int = 10, y: int = 10, w: int = 40, h: int = 20, enabled: bool = True) -> Element:
    return Element(eid=name or "e", role=role, name=name, rect=Rect(x, y, w, h), enabled=enabled)


def test_an_exact_title_beats_a_longer_one() -> None:
    found = byname.find([el("Save as"), el("Save")], "Save")
    assert found.element is not None
    assert found.element.name == "Save", "the longer title won, which clicks the wrong control"
    assert found.index == 2
    assert found.total == 2


def test_the_name_is_matched_without_case_or_extra_spaces() -> None:
    found = byname.find([el("Accept  all")], "accept all")
    assert found.element is not None and found.element.name == "Accept  all"


def test_a_control_beats_static_text_with_the_same_title() -> None:
    found = byname.find([el("Privacy", role="text"), el("Privacy", role="button")], "Privacy")
    assert found.element is not None
    assert found.element.role == "button", "a static label was clicked instead of the button"


def test_a_name_that_matches_nothing_says_so_and_names_the_nearest() -> None:
    found = byname.find([el("Accept all"), el("Reject all")], "Save")
    assert found.element is None
    assert found.index == 0
    assert found.total == 2
    assert any("Accept all" in alt for alt in found.alternatives), (
        f"a miss did not name the nearest controls: {found.alternatives}"
    )


def test_an_empty_name_matches_nothing_rather_than_the_first_control() -> None:
    found = byname.find([el("Save")], "   ")
    assert found.element is None


def _args(**kw: Any) -> argparse.Namespace:
    base = dict(click_name="Accept all", log="", url="ws://127.0.0.1:1/v1/session")
    base.update(kw)
    return argparse.Namespace(**base)


def test_the_trace_names_what_it_hit_and_where_the_pointer_went(monkeypatch: Any, capsys: Any) -> None:
    import drishti.client.win_input as win_input
    import drishti.structure.reader as reader_mod

    import drishti.client.dpi as dpi

    monkeypatch.setattr(reader_mod, "read_elements", lambda *a, **k: [el("Reject all", x=0, y=0), el("Accept all", x=100, y=200)])
    monkeypatch.setattr(dpi, "desktop", lambda: type("Screen", (), {"x": 0, "y": 0, "width": 1920, "height": 1080})())
    clicked: list[tuple[int, int]] = []
    monkeypatch.setattr(win_input, "click", lambda x, y, desktop, **k: clicked.append((x, y)) or 0)
    monkeypatch.setattr(win_input, "pointer", lambda: (120, 210))

    code = entry.click_by_name(_args())
    out = capsys.readouterr().out
    assert code == 0, out
    assert "searched 2 elements" in out
    assert "#2 of 2" in out and "role=button" in out and "Accept all" in out, out
    assert "pointer at (120, 210)" in out, out
    assert clicked == [(120, 210)], f"the click went somewhere else: {clicked}"


def test_a_missing_control_exits_ten_and_never_clicks(monkeypatch: Any, capsys: Any) -> None:
    import drishti.client.win_input as win_input
    import drishti.structure.reader as reader_mod

    monkeypatch.setattr(reader_mod, "read_elements", lambda *a, **k: [el("Reject all")])
    clicked: list[tuple[int, int]] = []
    monkeypatch.setattr(win_input, "click", lambda x, y, desktop, **k: clicked.append((x, y)) or 0)

    code = entry.click_by_name(_args(click_name="Accept all"))
    out = capsys.readouterr().out
    assert code == 10, out
    assert "no element matched 'Accept all'" in out
    assert "nearest by name" in out, out
    assert clicked == [], "a click was sent for a name that matched nothing"


def test_the_count_of_elements_that_carried_the_name_is_the_real_count() -> None:
    """Three controls called Save, and the sentence must say three.

    The count is what the person reads when the tool names what it hit, so an
    undercount is a wrong number rather than a cosmetic one.
    """
    found = byname.find([el("Save", role="text"), el("Save", role="text"), el("Save")], "Save")
    assert found.element is not None and found.element.name == "Save"
    assert found.matches == 3, f"three controls carried the name and the count said {found.matches}"


def test_a_single_match_still_counts_one() -> None:
    """The guard: the ordinary case is unchanged."""
    found = byname.find([el("Save as"), el("Save")], "Save")
    assert found.matches == 1, found.matches
def test_the_pass_sentence_claims_what_was_measured_and_no_more(monkeypatch: Any) -> None:
    """The pointer's position is the observation; the control acting is not.

    A click that landed on the control's centre and a control that acted are two
    different facts, and the check only sees the first one.
    """
    import io
    from contextlib import redirect_stdout
    from types import SimpleNamespace

    from drishti.client import win_input

    monkeypatch.setattr("drishti.structure.reader.read_elements", lambda: [el("Save")], raising=False)
    monkeypatch.setattr(win_input, "pointer", lambda: (30, 20), raising=False)
    monkeypatch.setattr(win_input, "click", lambda *a, **k: 3, raising=False)
    monkeypatch.setattr(
        "drishti.client.dpi.desktop",
        lambda: SimpleNamespace(x=0, y=0, width=1920, height=1080),
        raising=False,
    )
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = entry.click_by_name(SimpleNamespace(click_name="Save"))
    out = buffer.getvalue()
    from drishti.client import trouble

    assert code == trouble.EXIT_OK, out
    assert "the click landed on" not in out, f"the pass sentence claims an effect nothing measured: {out!r}"
    assert "not measured here" in out, out
