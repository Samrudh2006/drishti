"""Why a table came out empty, said with the numbers the drop compares.

Run 50032626775 printed "the reader found 35", "the table carries 0 of 35" and "the
store now holds 0". Both numbers were honest and both were zero, which is exactly the
shape that costs an hour: nothing said which frame the boxes were judged against. This
pins the sentence that answers it - the frame's size, the scale, the display, and the
first element's box next to the centre computed from it.
"""

from __future__ import annotations

from types import SimpleNamespace

from drishti.client.ax import why_empty


def element(x: int = 10, y: int = 10, w: int = 40, h: int = 20) -> SimpleNamespace:
    return SimpleNamespace(role="button", title="Save", x=x, y=y, w=w, h=h)


def test_the_line_names_the_frame_the_scale_and_the_centre_it_computed() -> None:
    frame = SimpleNamespace(width=1000, height=800)
    display = SimpleNamespace(display_id=0, width_pt=1000.0, height_pt=800.0, scale=1.0)
    said = why_empty([element()], frame=frame, display=display)
    assert "frame=1000x800" in said, said
    assert "scale=1.000x1.000" in said, said
    assert "box=(10,10,40,20)" in said, said
    assert "centre=(30,20)" in said, said


def test_a_frame_too_small_for_the_boxes_says_so_with_its_own_size() -> None:
    """The case the runner shows: every centre outside a frame this big."""
    frame = SimpleNamespace(width=10, height=10)
    display = SimpleNamespace(display_id=0, width_pt=10.0, height_pt=10.0, scale=1.0)
    said = why_empty([element()], frame=frame, display=display)
    assert "frame=10x10" in said, said
    assert "centre=(30,20)" in said, "the centre the drop judged was not printed"


def test_a_real_element_with_a_rect_becomes_a_row() -> None:
    """The reader's Element carries a Rect. The builder read x/y/w/h, so on a real
    desktop every element was dropped while the fake that had those names passed."""
    from drishti.client.ax import table_payload
    from drishti.structure.elements import Element, Rect as RealRect

    real = Element(eid="a", role="button", name="Save", rect=RealRect(10, 10, 40, 20))
    frame = SimpleNamespace(width=1024, height=768)
    payload = table_payload([real], frame=frame, display=None, frame_seq=1, table_id="t")
    assert payload["elements"], "the reader's own element was dropped by the builder"
    assert payload["elements"][0]["x"] == 10 and payload["elements"][0]["w"] == 40
