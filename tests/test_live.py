"""The whole loop: hold, talk, release, see the transcript, then act."""

from __future__ import annotations

import math
import struct
from typing import Any

from drishti.live import LiveSession
from drishti.voice.stream import ScriptedBackend, StreamingTranscriber


def tone(ms: int = 20, amplitude: int = 9000) -> bytes:
    count = int(16000 * ms / 1000)
    return b"".join(struct.pack("<h", int(amplitude * math.sin(2 * math.pi * 220 * i / 16000))) for i in range(count))


def silence(ms: int = 20) -> bytes:
    return b"\x00\x00" * int(16000 * ms / 1000)


def session(answers: list[str], run_goal: Any = None, painted: list[str] | None = None) -> LiveSession:
    transcriber = StreamingTranscriber(ScriptedBackend(answers=answers), partial_every_ms=100)
    return LiveSession(
        transcriber=transcriber,
        run_goal=run_goal or (lambda goal, language="": {"ok": True, "summary": goal}),
        on_paint=(lambda model: painted.append(model.phase)) if painted is not None else None,
    )


def test_holding_the_key_shows_listening() -> None:
    live = session(["x"])
    live.hold_started()
    assert live.pill.phase == "listen"


def test_a_muted_hold_does_not_open_the_mic_state() -> None:
    live = session(["x"])
    live.hold_started(muted=True)
    assert live.pill.phase == "hold"
    assert live.pill.muted


def test_audio_is_ignored_when_the_key_is_not_held() -> None:
    live = session(["x"])
    assert live.push_audio(tone()) == []


def test_a_partial_is_shown_while_the_user_is_still_talking() -> None:
    live = session(["open chrome", "open chrome and search"])
    live.hold_started()
    out = live.push_audio(tone(400))
    assert any(not t.final for t in out)
    assert live.pill.phase == "confirm"
    assert "open chrome" in live.pill.transcript


def test_release_gives_one_final() -> None:
    live = session(["open chrome", "open chrome and search"])
    live.hold_started()
    live.push_audio(tone(400))
    finals = live.hold_released()
    assert len(finals) == 1 and finals[0].final


def test_the_transcript_is_shown_before_anything_acts() -> None:
    seen: list[str] = []
    live = session(["open chrome"], run_goal=lambda goal, language="": seen.append(goal) or {"ok": True})
    live.heard("open chrome")
    assert live.pill.phase == "confirm"
    assert live.pill.transcript == "open chrome"
    assert seen == []  # nothing has run yet


def test_acting_runs_every_task_the_sentence_named() -> None:
    goals: list[str] = []
    live = session(["x"], run_goal=lambda goal, language="": goals.append(goal) or {"ok": True, "summary": goal})
    live.heard("open chrome and search for the weather")
    live.act("open chrome and search for the weather")
    assert goals == ["open chrome", "search for the weather"]
    assert live.stats.acted == 2


def test_the_pill_walks_the_plan_and_returns_to_hold() -> None:
    painted: list[str] = []
    live = session(["x"], painted=painted)
    live.run_utterance("open chrome and search for the weather")
    assert "plan" in painted
    # The finished plan stays on screen until the next hold, marked done.
    assert live.pill.phase == "plan"
    assert live.pill.steps and all(step.state == "done" for step in live.pill.steps)
    live.hold_started()
    assert live.pill.phase == "listen" and live.pill.steps == []


def test_a_failed_task_is_marked_and_the_rest_still_run() -> None:
    def run(goal: str, language: str = "") -> dict[str, Any]:
        if goal.startswith("open"):
            return {"ok": False, "summary": "no such app"}
        return {"ok": True, "summary": goal}

    live = session(["x"], run_goal=run)
    live.run_utterance("open nope and search for the weather")
    assert live.stats.failed == 1
    assert live.stats.acted == 1
    assert live.stats.last_error == "no such app"
    states = [step.state for step in live.pill.steps]
    assert states == ["failed", "done"]


def test_a_runner_that_raises_is_a_failed_step_not_a_dead_session() -> None:
    def run(goal: str, language: str = "") -> dict[str, Any]:
        raise RuntimeError("model down")

    live = session(["x"], run_goal=run)
    live.run_utterance("open chrome")
    assert live.stats.failed == 1
    assert "model down" in (live.stats.last_error or "")


def test_stop_ends_the_run_and_the_rest_does_not_execute() -> None:
    goals: list[str] = []
    live = session(["x"], run_goal=lambda goal, language="": goals.append(goal) or {"ok": True})
    live.heard("open chrome and search for the weather")
    live.pill.plan(["open chrome", "search for the weather"])
    live.stop()
    live.act("open chrome and search for the weather")
    assert live.pill.phase == "stopped"
    assert live.stats.blocked == 1
    assert goals == []


def test_nothing_heard_means_nothing_run() -> None:
    goals: list[str] = []
    live = session([""], run_goal=lambda goal, language="": goals.append(goal) or {"ok": True})
    live.hold_started()
    live.push_audio(tone(400))
    live.push_audio(silence(800))
    live.hold_released()
    assert goals == []
    assert live.pill.phase in ("hold", "listen")


def test_the_whole_loop_from_audio_to_action() -> None:
    goals: list[str] = []
    live = session(
        ["open chrome", "open chrome and search the weather"],
        run_goal=lambda goal, language="": goals.append(goal) or {"ok": True, "summary": goal},
    )
    results = live.handle_audio([tone(400), silence(800)])
    assert goals == ["open chrome", "search the weather"]
    assert len(results) == 2
    assert live.stats.last_transcript == "open chrome and search the weather"


def test_the_waveform_only_moves_while_listening() -> None:
    live = session(["x"])
    live.hold_started()
    live.level(0.2)
    loudest = max(live.pill.levels)
    assert loudest > 0
    live.hold_released()
    live.pill.hold()
    live.level(0.9)  # not listening any more: the waveform must not move
    assert max(live.pill.levels) == loudest


# --- the intent gate and the endpoint ----------------------------------------


def test_a_rhetorical_question_naming_a_button_never_reaches_the_queue() -> None:
    goals: list[str] = []
    live = session(["x"], run_goal=lambda goal, language="": goals.append(goal) or {"ok": True})
    live.run_utterance("why all this OBS?")
    assert goals == []
    assert live.stats.refused == 1
    assert live.pill.phase == "say"
    assert "question" in live.pill.transcript.lower()


def test_a_tenglish_question_is_refused_too() -> None:
    goals: list[str] = []
    live = session(["x"], run_goal=lambda goal, language="": goals.append(goal) or {"ok": True})
    live.run_utterance("enti idi, OBS enduku open ayyindi")
    assert goals == []
    assert live.stats.refused == 1


def test_more_than_one_task_waits_for_the_end_of_the_utterance() -> None:
    goals: list[str] = []
    live = session(["x"], run_goal=lambda goal, language="": goals.append(goal) or {"ok": True})
    live.hold_started()
    live.act("open chrome and search for the weather and take a screenshot")
    assert goals == []  # nothing ran while the user was still talking
    assert live.stats.deferred == 1
    assert live.pill.phase == "plan"
    assert len(live.pill.steps) == 3  # the whole queue is on the pill


def test_the_same_utterance_runs_once_the_key_comes_up() -> None:
    goals: list[str] = []
    live = session(["x"], run_goal=lambda goal, language="": goals.append(goal) or {"ok": True})
    live.hold_started()
    live.act("open chrome and search for the weather")
    live.hold_released()
    live.act("open chrome and search for the weather")
    assert goals == ["open chrome", "search for the weather"]


def test_one_task_may_run_before_the_key_comes_up() -> None:
    goals: list[str] = []
    live = session(["x"], run_goal=lambda goal, language="": goals.append(goal) or {"ok": True})
    live.hold_started()
    live.act("open chrome")
    assert goals == ["open chrome"]


def test_the_intent_is_kept_for_the_log() -> None:
    live = session(["x"])
    live.run_utterance("why all this OBS?")
    assert live.last_intent is not None and live.last_intent.kind == "question"


# --- session rollover ---------------------------------------------------------


def test_a_long_session_asks_to_be_replaced() -> None:
    from drishti.live import RolloverPolicy

    now = [0.0]
    live = session(["x"])
    live.policy = RolloverPolicy(max_utterances=2, max_seconds=3600)
    live._clock = lambda: now[0]
    assert live.needs_rollover() is False
    live.stats.utterances = 2  # a lifetime count; the policy counts since the last rollover
    assert live.needs_rollover() is False
    live._utterances_since = 2
    assert live.needs_rollover() is True


def test_a_session_that_has_run_too_long_asks_too() -> None:
    from drishti.live import RolloverPolicy

    now = [0.0]
    live = session(["x"])
    live.policy = RolloverPolicy(max_utterances=100, max_seconds=60)
    live.started_at = 0.0
    live._clock = lambda: now[0]
    now[0] = 61.0
    assert live.needs_rollover() is True


def test_a_rollover_carries_the_queue_and_keeps_the_counts() -> None:
    made: list[str] = []

    def factory():
        made.append("new")
        return StreamingTranscriber(ScriptedBackend(answers=["x"]))

    live = LiveSession(
        transcriber=StreamingTranscriber(ScriptedBackend(answers=["x"])),
        run_goal=lambda goal, language="": {"ok": True},
        transcriber_factory=factory,
    )
    live.pill.plan(["open chrome", "type the search", "press Enter"])
    live.pill.step_done(0)
    live.stats.acted = 1
    carried = live.rollover()
    assert carried == ["type the search", "press Enter"]
    assert made == ["new"]
    assert live.stats.rollovers == 1
    assert live.stats.carried == 2
    assert live.stats.acted == 1
    assert live.pill.phase == "plan"
    assert [step.text for step in live.pill.steps] == carried


def test_a_finished_session_carries_nothing() -> None:
    live = session(["x"], run_goal=lambda goal, language="": {"ok": True})
    live.run_utterance("open chrome")
    assert live.pending() == []
    assert live.rollover() == []
    assert live.pill.phase == "hold"


# --- the intent log -----------------------------------------------------------


def test_every_utterance_is_logged_with_what_the_gate_decided() -> None:
    live = session(["x"], run_goal=lambda goal, language="": {"ok": True})
    live.run_utterance("open chrome")
    live.run_utterance("why all this OBS?")
    assert len(live.intent_log) == 2
    first, second = live.intent_log
    assert first["kind"] == "instruction" and first["acted"] is True
    assert second["kind"] == "question" and second["acted"] is False
    assert second["language"] in ("en", "tenglish", "te", "hi")
    assert second["reason"]


def test_the_log_records_the_language_of_a_telugu_question() -> None:
    live = session(["x"])
    live.run_utterance("enti idi, OBS enduku open ayyindi")
    entry = live.intent_log[-1]
    assert entry["language"] == "tenglish"
    assert entry["acted"] is False


def test_the_log_survives_a_rollover() -> None:
    live = session(["x"])
    live.run_utterance("why all this OBS?")
    live.rollover()
    assert len(live.intent_log) == 1


def test_an_unsure_final_is_shown_and_not_acted_on() -> None:
    """A recogniser's own doubt must reach the user, not be swallowed.

    One sentence that mixes Telugu and English is exactly where whisper's single
    language guess is weakest. Acting on a confident wrong transcript is the
    failure this layer exists to prevent, so an unsure final says so instead.
    """
    ran: list[str] = []
    live = session(["open chrome"], run_goal=lambda goal, language="": ran.append(goal) or {"ok": True, "summary": goal})
    results = live.run_utterance("naku chrome open chey", confidence=0.31)
    assert results == []
    assert ran == [], f"it acted on a transcript it was not sure about: {ran}"
    assert live.pill.phase == "say"
    assert "sure" in live.pill.transcript.lower()


def test_a_confident_final_is_acted_on_as_before() -> None:
    ran: list[str] = []
    live = session(["open chrome"], run_goal=lambda goal, language="": ran.append(goal) or {"ok": True, "summary": goal})
    live.run_utterance("open chrome", confidence=0.92)
    assert ran == ["open chrome"]
