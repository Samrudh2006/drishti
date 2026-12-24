"""What this program will not do, in one place, with the code and the tests behind it.

A person deciding whether to hand a computer to an agent needs the promises before the
implementation: what it will never do, what it will always ask first, and how to make
it stop. Until this module those promises existed as behaviour scattered across the
gate, the tier table, the protected-target checks and the kill switch, which is the
right place for the code and the wrong place to read from.

So this is an index, not a second mechanism. Each `Rail` is one promise, the dotted
paths of the code that enforces it, and the tests that fail when that code is removed.
Nothing here decides anything: `resolve()` imports what the rail names, `problems()`
reports a rail whose enforcement or test has gone missing, and `tests/test_rails.py`
holds each rail to the same two facts - it holds today, and it stops holding the
moment its enforcement is taken away.

The promises are the ones a competitor is compared on and a person asks about first:

1. Nothing that spends, sends, deletes or reaches another person runs without a yes.
2. A password field is never typed into.
3. Nothing that changes the machine reaches the sink without the gate having decided
   about those exact bytes - the ask may be answered upstream, but the boundary is what
   enforces that it happened.
4. Esc twice stops everything, including a task that is already running.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from pathlib import Path

# Where the tests live, relative to the repository root. Only used to check that a
# rail's named test still exists; a path that moves is a broken index, not a silence.
TESTS_DIR = Path(__file__).resolve().parents[2] / "tests"


@dataclass(frozen=True)
class Rail:
    """One promise, the code that keeps it, and the tests that would notice it going."""

    key: str
    rule: str
    enforced_by: tuple[str, ...]
    held_by: tuple[str, ...]

    def sentence(self) -> str:
        return f"{self.key}: {self.rule}"


RAILS: tuple[Rail, ...] = (
    Rail(
        key="confirm-before-it-leaves",
        rule=(
            "a line that spends, sends, deletes or reaches another person is never run "
            "without a yes: every permission level asks, including an app set to act "
            "freely and including a run with confirmations turned off, and a question "
            "nobody answers is a no"
        ),
        enforced_by=(
            "drishti.engine.tiers.of",
            "drishti.engine.tiers.before",
            "drishti.engine.safety.SafetyGate.tier_verdict",
            "drishti.engine.safety.SafetyGate.ordered_verdict",
            "drishti.engine.confirmation.Confirmation",
        ),
        held_by=(
            "tests/test_engine_tiers.py::test_a_send_asks_even_with_confirmations_off",
            "tests/test_engine_tiers.py::test_a_send_asks_even_in_an_app_set_to_act_freely",
            "tests/test_engine_tiers.py::test_free_does_not_skip_a_target_that_says_delete",
            "tests/test_confirmation.py::test_an_unanswered_question_is_a_no",
            "tests/test_rails.py::test_removing_the_tier_layer_lets_an_unclassified_line_through",
        ),
    ),
    Rail(
        key="never-a-password-field",
        rule=(
            "a field the platform flags as a password, a secure-text role, a name that "
            "carries a credential word in any language this build reads, or a name in a "
            "script it cannot read is refused outright - a refusal, not a question - "
            "whatever the plan says and whatever level the app is set to"
        ),
        enforced_by=(
            "drishti.engine.protected.credential_reason",
            "drishti.engine.protected.command_refusal",
            "drishti.engine.safety.SafetyGate._assess",
        ),
        held_by=(
            "tests/test_protected_targets_wire.py::test_focused_password_flag_blocks_actual_type_command",
            "tests/test_credential_names.py::test_the_platforms_own_flag_is_still_the_first_answer",
            "tests/test_credential_names.py::test_a_password_field_named_in_another_language_is_a_credential_field",
            "tests/test_rails.py::test_removing_the_refusal_lets_a_password_field_be_typed_into",
        ),
    ),
    Rail(
        key="nothing-state-changing-leaves-unasked",
        rule=(
            "a line that changes something on the machine is refused at the sink unless "
            "the gate decided about those exact bytes: the gate issues the pass, the sink "
            "spends it once, and a line that skipped the gate carries none"
        ),
        enforced_by=(
            "drishti.engine.gated.GatedSink.execute",
            "drishti.engine.gatepass.Passes.spend",
            "drishti.engine.safety.SafetyGate.finalize",
        ),
        held_by=(
            "tests/test_gate_at_the_boundary.py::test_a_line_with_no_pass_is_refused_at_the_sink",
            "tests/test_the_undo_asks_the_gate.py::test_the_adapters_undo_path_asks_the_gate",
            "tests/test_gate_at_the_boundary.py::test_the_decision_is_written_down",
        ),
    ),
    Rail(
        key="stop-always-works",
        rule=(
            "two Escape presses inside a second stop everything, and the stop works while "
            "a task is running: the flag is read before every line and between the events "
            "of one line, held keys and buttons are let go, and a stop is never undone"
        ),
        enforced_by=(
            "drishti.killswitch.KillSwitch",
            "drishti.act.executor.Executor._post_events",
            "drishti.act.executor.Executor.release_all",
            "drishti.brain.loop.Brain",
        ),
        held_by=(
            "tests/test_killswitch.py::test_two_presses_inside_the_window_stop_and_say_why",
            "tests/test_killswitch.py::test_a_stop_is_visible_from_another_thread_at_once",
            "tests/test_rails.py::test_removing_the_stop_check_lets_a_running_line_finish",
        ),
    ),
    Rail(
        key="only-his-voice-starts-a-turn",
        rule=(
            "a turn starts on the voice this machine was enrolled to: the echo gate's "
            "answer of 'a person' is asked again by the speaker gate, and another voice - "
            "a television, somebody else in the room - is reported as other_voice and "
            "starts nothing; with no voice enrolled, or with DRISHTI_SPEAKER_GATE=off, "
            "every voice is answered as before"
        ),
        enforced_by=(
            "drishti.voice.speaker.SpeakerGate.judge",
            "drishti.voice.speaker.load_gate",
            "drishti.voice.echo.PersonVoice.heard",
        ),
        held_by=(
            "tests/test_voice_id.py::test_a_person_voice_turn_fires_only_for_the_enrolled_speaker",
            "tests/test_voice_id.py::test_without_the_gate_the_same_blocks_do_start_a_turn",
            "tests/test_voice_id.py::test_the_off_switch_lets_every_voice_through",
        ),
    ),
)


def resolve(dotted: str) -> object:
    """The object a rail names: `module.attr` or `module.Class.attr`, imported.

    Imported lazily and one at a time so the index can name a symbol in a module that
    a given build cannot load (a Windows-only one, say) without breaking the import of
    this module. A path that cannot be resolved is a problem `problems()` reports.
    """
    parts = dotted.split(".")
    for cut in range(len(parts) - 1, 0, -1):
        module_name = ".".join(parts[:cut])
        try:
            target: object = importlib.import_module(module_name)
        except ImportError:
            continue
        for name in parts[cut:]:
            target = getattr(target, name)  # AttributeError is the answer we want
        return target
    raise ImportError(f"{dotted!r} names no module this build has")


def _test_exists(test_id: str) -> bool:
    """Whether the test a rail names is still in the tree, by file and by name."""
    path, _, name = test_id.partition("::")
    file = TESTS_DIR / Path(path).name
    if not file.is_file():
        return False
    return f"def {name}(" in file.read_text(encoding="utf-8")


def problems() -> list[str]:
    """Every rail whose enforcement or test has gone missing, in words.

    Empty means the index still points at real code and real tests. It does not mean
    the rails hold - `tests/test_rails.py` is what runs them - it means a reader
    following this index is not following a dead link.
    """
    found: list[str] = []
    for rail in RAILS:
        for dotted in rail.enforced_by:
            try:
                resolve(dotted)
            except (ImportError, AttributeError) as exc:
                found.append(f"{rail.key}: {dotted} does not resolve ({exc})")
        for test_id in rail.held_by:
            if not _test_exists(test_id):
                found.append(f"{rail.key}: {test_id} is not in the tree")
    return found


def statements() -> list[str]:
    """The three promises as a person reads them, one line each."""
    return [rail.sentence() for rail in RAILS]


def by_key(key: str) -> Rail:
    """One rail by its key. A key this build does not have is a KeyError, not None."""
    for rail in RAILS:
        if rail.key == key:
            return rail
    raise KeyError(f"{key!r} is not a rail this build states")
