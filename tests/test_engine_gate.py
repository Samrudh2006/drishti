"""The change gate: ours, checked against the vendored rule on the same frames."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from drishti.engine.gate import Frame, area_of, needs_decision, small_change

vendored = pytest.importorskip("freefall.brain.loop")
VendoredBrain = vendored.Brain


def vendored_small_change(frame: Frame, base: Frame | None, min_area: float = 0.004) -> bool:
    """The vendored rule, called on the vendored class with a stub for `self`."""
    stub = SimpleNamespace(cfg=SimpleNamespace(replan_min_area=min_area))
    theirs = SimpleNamespace(width=frame.width, height=frame.height, meta=dict(frame.meta))
    their_base = None if base is None else SimpleNamespace(
        width=base.width, height=base.height, meta=dict(base.meta)
    )
    return bool(VendoredBrain._small_change(stub, theirs, their_base))


def frame(rect: object, *, windows: int = 3, width: int = 1000, height: int = 800) -> Frame:
    meta: dict[str, object] = {"windows": windows}
    if rect is not ...:
        meta["changed_rect"] = rect
    return Frame(width=width, height=height, meta=meta)


MATRIX = [
    frame([]),
    frame([10, 10, 20, 10]),
    frame([0, 0, 500, 400]),
    frame([0, 0, 1000, 800]),
    frame(None),
    frame(...),
    frame("nonsense"),
    frame([1, 2, 3]),
    frame([], windows=4),
    frame([10, 10, 20, 10], windows=4),
]


@pytest.mark.parametrize("case", MATRIX, ids=lambda case: f"rect={case.meta.get('changed_rect')!r}")
def test_our_gate_agrees_with_the_vendored_rule(case: Frame) -> None:
    base = frame([])
    assert small_change(case, base) == vendored_small_change(case, base)


@pytest.mark.parametrize("case", MATRIX, ids=lambda case: f"rect={case.meta.get('changed_rect')!r}")
def test_our_gate_agrees_when_there_is_no_base_frame(case: Frame) -> None:
    assert small_change(case, None) == vendored_small_change(case, None)


def test_a_size_change_is_never_small() -> None:
    before = frame([], width=1000, height=800)
    after = frame([], width=1280, height=800)
    assert not small_change(after, before)


def test_a_new_window_is_never_small() -> None:
    before = frame([10, 10, 5, 5], windows=3)
    after = frame([10, 10, 5, 5], windows=4)
    assert not small_change(after, before)


def test_no_reported_region_is_not_evidence_of_no_change() -> None:
    assert not small_change(frame(...), frame([]))


def test_the_threshold_is_a_share_of_the_frame() -> None:
    big = frame([0, 0, 400, 400])  # 160000 of 800000 = 20%
    assert not small_change(big, frame([]))
    assert small_change(big, frame([]), min_area=0.5)


def test_needs_decision_is_the_inverse_of_the_gate() -> None:
    base = frame([])
    assert not needs_decision(frame([]), base)
    assert needs_decision(frame([0, 0, 900, 700]), base)
    assert needs_decision(frame([]), None)


def test_the_region_can_be_computed_when_the_client_sends_none() -> None:
    """A client that reports nothing still gets the gate's benefit."""
    from PIL import Image

    before = Image.new("RGB", (200, 200), (0, 0, 0))
    after = before.copy()
    after.paste((255, 255, 255), (10, 10, 110, 110))
    quiet = frame(...)
    assert needs_decision(quiet, frame([]), before_image=before, after_image=after)

    # A caret-sized change is exactly what the gate exists to swallow.
    tiny = before.copy()
    tiny.paste((255, 255, 255), (10, 10, 14, 18))
    assert not needs_decision(quiet, frame([]), before_image=before, after_image=tiny)


def test_area_of_a_rectangle() -> None:
    assert area_of([1, 2, 30, 40]) == 1200
    assert area_of([]) == 0 and area_of(None) == 0
