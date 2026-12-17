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


def test_the_payload_row_carries_the_numbers_the_reader_put_in() -> None:
    """The reader's own code path, not a stub that happens to have the right shape.

    This is the cheap version of the lesson from run 50033048081: a fake shaped like the
    builder rather than the reader passed while the product dropped every element. Here
    the element comes out of `UiaReader.read()` walking fake controls, and the row's
    numbers are compared against the box the reader itself produced.
    """
    from drishti.client.ax import table_payload
    from drishti.structure.uia_win import UiaReader

    class FakeRect:
        def __init__(self, left: int, top: int, right: int, bottom: int) -> None:
            self.left, self.top, self.right, self.bottom = left, top, right, bottom

    class FakeControl:
        ControlTypeName = "ButtonControl"
        Name = "Accept all"
        AutomationId = "accept"
        BoundingRectangle = FakeRect(100, 200, 260, 240)
        IsEnabled = True
        IsOffscreen = False

        def GetChildren(self) -> list[object]:
            return []

        def GetValuePattern(self) -> object:
            raise RuntimeError("no value pattern")

    read = UiaReader().read(FakeControl())
    assert read, "the reader produced no elements from the fake controls"
    box = read[0].rect
    assert box is not None

    frame = SimpleNamespace(width=1024, height=768)
    payload = table_payload(read, frame=frame, display=None, frame_seq=1, table_id="t")
    assert payload["elements"], "the builder dropped what the reader produced"
    row = payload["elements"][0]
    assert (row["x"], row["y"], row["w"], row["h"]) == (box.x, box.y, box.width, box.height), (
        f"the row does not carry the reader's own box: {row} vs {box}"
    )
    assert row["role"] == "button" and row["title"] == "Accept all"
