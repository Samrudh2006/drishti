"""The client's own answer to "are these the same pixels?", and what it costs.

The client is the only end that sees the screen as it was captured, so it is the only
end that can say the pixels have not moved since the picture the model was shown. The
answer is used by the brain's staleness check, so a client that said "unchanged" for a
screen that had changed would be handing the brain a map of a screen that is gone. These
tests hold the answer to what the gate actually scored: a match only with room to spare,
and never for a picture the client could not read.
"""

from __future__ import annotations

from io import BytesIO

from PIL import Image

from drishti.client.app import Client


class Bare:
    """The one attribute `_pixels_held` uses: the gate's memory."""

    _pixel_gate = None


def jpeg(colour: str, size: tuple[int, int] = (200, 120)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, colour).save(buffer, format="JPEG", quality=70)
    return buffer.getvalue()


def held(before: bytes, after: bytes) -> bool:
    client = Bare()
    Client._pixels_held(client, before)
    return bool(Client._pixels_held(client, after))


def test_the_same_picture_twice_is_held_still() -> None:
    assert held(jpeg("white"), jpeg("white")) is True


def test_a_changed_screen_is_never_held_still() -> None:
    assert held(jpeg("white"), jpeg("black")) is False


def test_a_change_the_gate_would_tolerate_is_not_called_a_match() -> None:
    """The client's answer is stricter than the gate's own "changed" flag.

    A score between half the threshold and the threshold is a change the gate tolerates
    for keeping frames, and it is not a change the brain may act through: the answer is
    a match only with room to spare. The band is found by measuring, not by guessing,
    so this test cannot drift away from the gate's own numbers.
    """
    from drishti.capture.gate import ChangeGate, diff_score, thumbnail

    gate = ChangeGate()
    low, high = gate.threshold * 0.5, gate.threshold
    plain = Image.new("RGB", (200, 120), "white")
    band = None
    for count in range(1, 400):
        marked = plain.copy()
        for x in range(count):
            marked.putpixel((x, 60), (0, 0, 0))
        buffer = BytesIO()
        marked.save(buffer, format="JPEG", quality=70)
        score = diff_score(thumbnail(plain), thumbnail(marked))
        if low < score < high:
            band = buffer.getvalue()
            break
    assert band is not None, "no change landed between half the threshold and the threshold"
    assert held(jpeg("white"), band) is False, "a change the gate tolerates was called a match"


def test_a_picture_the_client_cannot_read_is_not_a_match() -> None:
    assert held(jpeg("white"), b"not a jpeg") is False
