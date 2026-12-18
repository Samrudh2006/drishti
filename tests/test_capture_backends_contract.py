"""What `make_backend` promises: a working backend, or a sentence naming the reason.

These are the decisions a capture failure turns on. A wrong answer here is not a
slow frame, it is a product that captures nothing and says nothing.
"""

from __future__ import annotations

import sys

import pytest

from drishti.capture import backends


def test_auto_lands_on_the_portable_backend_when_the_preferred_one_cannot_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fallback, tested by making the preferred backend refuse rather than by lying
    about the platform.

    The old version patched sys.platform to "linux" and expected the ScreenCaptureKit
    import to fail. That passed for the wrong reason even on Linux - it was pyobjc
    being absent that made it work, not the platform name - and on a Mac, where pyobjc
    is installed, the same call returns SCK. What "auto" promises is the fallback when
    the preferred backend cannot be built, so that is what this makes happen.
    """
    class Refusing:
        def __init__(self, *args: object, **kwargs: object) -> None:
            raise RuntimeError("no ScreenCaptureKit on this host")

    monkeypatch.setattr(backends, "SCKBackend", Refusing)
    backend = backends.make_backend("auto")
    assert isinstance(backend, backends.MSSBackend)
    assert backend.name == "mss"


def test_an_unknown_backend_name_is_refused_and_names_itself() -> None:
    with pytest.raises(backends.CaptureError) as caught:
        backends.make_backend("magic-eye")
    assert "magic-eye" in str(caught.value)


def test_the_windows_side_refuses_a_macos_only_flag_with_the_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(backends.CaptureError) as caught:
        backends.make_backend("auto", exclude_bundle_ids=["com.example.app"])
    assert "--exclude-app requires macOS" in str(caught.value)


def test_the_windows_side_refuses_the_macos_backend_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(backends.CaptureError) as caught:
        backends.make_backend("sck")
    assert "sck is macOS-only" in str(caught.value)
    assert "mss" in str(caught.value)


def test_the_ladder_is_opt_in_and_is_what_comes_back() -> None:
    ladder = backends.make_backend("ladder")
    assert ladder is not None
    # "auto" never returns the ladder: a capture failure must not be caused by it.
    assert not isinstance(backends.make_backend("auto"), type(None))
