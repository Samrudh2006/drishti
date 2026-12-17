"""A rung that cannot run says why in words, not in a bare HRESULT.

The first probe on a real Windows machine printed
`CaptureUnavailable: RoGetActivationFactory(...) failed: 0x80004002` and nothing else.
0x80004002 is E_NOINTERFACE at activation: that image has no Graphics Capture interface
at all, which is a fact about the machine, not a bug in our binding. The next reader
should not have to know the code to learn that. The DXGI rung had the same problem one
rung down: available false and an empty note.
"""

from __future__ import annotations

import pytest

from drishti.capture.ladder import CaptureUnavailable
from drishti.capture.wgc import _check
from drishti.capture.win_capture import DxgiRung


def test_a_missing_graphics_capture_interface_is_named_not_coded() -> None:
    with pytest.raises(CaptureUnavailable) as raised:
        _check(0x80004002, "RoGetActivationFactory(Windows.Graphics.Capture.Direct3D11CaptureFramePool)")
    said = str(raised.value)
    assert "0x80004002" in said
    assert "has no Graphics Capture interface" in said
    assert "E_NOINTERFACE" in said


def test_an_hresult_without_a_sentence_keeps_its_code() -> None:
    with pytest.raises(CaptureUnavailable) as raised:
        _check(0x80070005, "CreateForWindow")
    said = str(raised.value)
    assert "0x80070005" in said
    assert "Graphics Capture interface" not in said


def test_the_dxgi_rung_says_why_it_is_unavailable() -> None:
    note = DxgiRung().note()
    assert note, "the dxgi rung is unavailable with nothing said about why"
    assert "binding" in note or "Windows" in note
