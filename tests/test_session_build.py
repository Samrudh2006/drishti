"""Assembling the loop: the wiring is testable, the Windows half is not."""

from __future__ import annotations

import pytest

from drishti.live import LiveSession
from drishti.session_build import CannotBuild, Pieces, build, require_ready
from drishti.voice.stream import ScriptedBackend, StreamingTranscriber


def test_build_wires_a_session_from_injected_pieces() -> None:
    painted: list[str] = []
    pieces = Pieces(
        transcriber=StreamingTranscriber(ScriptedBackend(answers=["x"])),
        run_goal=lambda goal, language="": {"ok": True, "summary": goal},
        on_paint=lambda model: painted.append(model.phase),
    )
    session = build(pieces)
    assert isinstance(session, LiveSession)
    session.run_utterance("open chrome")
    assert painted  # the pill was painted through the injected callback


def test_a_missing_piece_is_refused_with_the_list() -> None:
    from drishti.readiness import missing

    if not missing():
        pytest.skip("this machine has every piece, so there is nothing to refuse")
    with pytest.raises(CannotBuild) as err:
        require_ready()
    assert err.value.reasons
    # Which piece is missing depends on the machine - the Windows extra on one, a model or a
    # microphone on another - so requiring the word "Windows" here asserted that this machine
    # was missing the piece the author happened to think of. What the refusal promises is the
    # list, and that every line names the piece and what to do about it.
    assert all(":" in reason for reason in err.value.reasons), err.value.reasons


def test_the_error_message_carries_the_reasons() -> None:
    error = CannotBuild(["MISS microphone: install the 'voice' extra"])
    assert "voice" in str(error)
