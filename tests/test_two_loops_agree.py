"""THE FENCE: the two loops must give the same answer to the same done question.

`engine/select.py` makes EngineLoop the shipped loop; `brain/loop.py`'s Brain is the one
`drishti run` uses in the terminal and `DRISHTI_ENGINE=vendored` names. Both decide
whether a task is done, and tonight one change landed in one of them only, which is the
fault this file exists to stop recurring.

Two halves:

1. A FIXED CASE LIST, run through both loops, requiring the same answer. A case is a
   script, whether the screen moved, and what a verifier said. A divergence that is not
   declared below fails here.
2. A REGISTER of the differences that are known and deliberate, each with the date it was
   written down and the reason. The register is checked against the source, so an entry
   that stops being true fails too: it can only be added by writing down why, and it must
   be removed when the two loops converge.

NOTHING NEW LANDS IN brain/loop.py. No feature, no refusal word, no decision. Only changes
that keep it in step until it is retired.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from drishti.engine.decide import Decision, parse
from drishti.engine.gate import Frame as OurFrame
from drishti.engine.loop import EngineLoop, Outcome

vendored = pytest.importorskip("drishti.brain.loop")
from drishti.act.events import HeldState  # noqa: E402
from drishti.act.executor import ExecResult  # noqa: E402
from drishti.clock import SessionClock  # noqa: E402
from drishti.engine.safety import SafetyGate  # noqa: E402
from drishti.engine.tasks import TaskStore  # noqa: E402
from drishti.engine.types import Frame as VendoredFrame  # noqa: E402
from drishti.killswitch import KillSwitch  # noqa: E402

Brain = vendored.Brain
BrainConfig = vendored.BrainConfig

ROOT = Path(__file__).resolve().parents[1]
OURS_SOURCE = (ROOT / "src" / "drishti" / "engine" / "loop.py").read_text(encoding="utf-8")
THEIRS_SOURCE = (ROOT / "src" / "drishti" / "brain" / "loop.py").read_text(encoding="utf-8")

# --------------------------------------------------------------------------- fixtures
JPEG = b"\xff\xd8\xff\xd9"


class Ring:
    """A frame source that answers the one question the gate asks: did it change?"""

    def __init__(self, moved: bool) -> None:
        self.frames = [
            VendoredFrame(
                jpeg=JPEG,
                width=320,
                height=200,
                t=0.0,
                seq=index,
                changed=moved,
                meta={"windows": 1, "changed_rect": [0, 0, 320, 200] if moved else []},
            )
            for index in range(1, 8)
        ]

    async def wait_first(self, timeout: float = 5.0) -> Any:
        return self.frames[0]

    async def wait_change_after(self, t: float, timeout: float, client_t: float | None = None) -> Any:
        return self.frames[0] if self.frames[0].changed else None

    def latest(self, n: int = 1) -> list[Any]:
        return self.frames[:n]

    def newest(self) -> Any:
        return self.frames[0]


class Provider:
    def __init__(self, turns: list[list[str]]) -> None:
        self.turns = [list(turn) for turn in turns]
        self.name = "fake:fence"
        self.supports_images = True
        self.supports_audio_in = False

    def stream(self, messages: Any, *, images: Any = (), tools: Any = (), max_tokens: int = 800) -> Any:
        async def gen() -> Any:
            lines = self.turns.pop(0) if self.turns else ['done "finished"']
            for line in lines:
                yield line + "\n"

        return gen()


class Decider:
    """A decider whose only answer is the done probability a case names."""

    def __init__(self, probability: float | None) -> None:
        self.probability = probability
        self.calls = 0

    async def decide(self, questions: Any, *, text: str = "", images: Any = ()) -> Any:
        self.calls += 1
        return [type("Answer", (), {"probability": self.probability, "backend": "fake", "latency_ms": 0})()]


class Sink:
    def __init__(self, witness: str = "") -> None:
        self.held = HeldState()
        self.killswitch = KillSwitch()
        self.seen: list[str] = []
        self.witness = witness

    async def execute(self, cmd: Any, frame: Any = None) -> Any:
        self.seen.append(cmd.summary())
        # The witness goes on the result, which is where the vendored loop reads it. The
        # first version of this fake returned a result without one, and nothing noticed
        # because nothing ran that path.
        return ExecResult(command=cmd, witness=self.witness)

    def release_all(self) -> list[Any]:
        return []


class OurFrames:
    def __init__(self, moved: bool) -> None:
        self.frame = OurFrame(
            width=320, height=200, meta={"windows": 1, "changed_rect": [0, 0, 320, 200] if moved else []}
        )

    def newest(self) -> OurFrame:
        return self.frame


TURNS = [["click 10 20"], ['done "pressed it"']]


def answer_of_ours(stopped: str) -> str:
    """The question a person asks of this case: did a done land, or did it not?

    Both loops have several words for "not done" - ours ends "no change in the turn
    budget" when a refused done outlasts the turns, the vendored loop says "unverified".
    The fence compares the decision, so those are the same answer here; a word that is
    neither done nor a refused done is passed through and will fail the comparison.
    """
    if stopped == "done":
        return "done"
    if stopped.startswith("done") or stopped == "no change in the turn budget":
        return "unverified"
    return stopped


def run_ours(moved: bool, probability: float | None, witness: str = "") -> str:
    script = [list(turn) for turn in TURNS]

    def decide(frame: Any, task: str, said: Any, turn: Any = None) -> list[Any]:
        lines = script.pop(0) if script else ['done "finished"']
        return [parsed for parsed in (parse(line) for line in lines) if parsed is not None]

    def execute(decision: Decision) -> Outcome:
        if decision.verb == "done":
            return Outcome(True, sent=False)
        return Outcome(True, verified=bool(witness), sent=True, witness=witness)

    loop = EngineLoop(
        capture=OurFrames(moved),
        decide=decide,
        execute=execute,
        max_steps=6,
        changed=lambda: moved,
        verify=(lambda summary: probability) if probability is not None else None,
        done_threshold=0.5,
    )
    return answer_of_ours(loop.run("press the button").stopped)


def run_theirs(moved: bool, probability: float | None, witness: str = "") -> str:
    brain = Brain(
        provider=Provider([list(turn) for turn in TURNS]),
        decider=Decider(probability) if probability is not None else None,
        ring=Ring(moved),
        executor=Sink(witness=witness),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(
            dry_run=False,
            verify_done=probability is not None,
            max_turns=6,
            early_done_threshold=None,
            app_response_timeout_s=0.2,
        ),
        printer=lambda message: None,
    )
    return "done" if asyncio.run(brain.run("press the button")).status == "done" else "unverified"


CASES = [
    ("a done after an action, screen moved, no verifier", True, None),
    ("a done after an action, screen did not move", False, None),
    ("a done the verifier rejects", True, 0.0),
    ("a done the verifier accepts", True, 1.0),
]


# A case where the two loops are KNOWN to differ, with the date and the reason. The pair
# of answers is asserted exactly, so this cannot rot into "whatever they do is fine": if
# either loop changes, this fails and somebody has to look.
# A case where the two loops are KNOWN to differ, with the date and the reason. Empty
# today: the one entry it held - a done accepted on a screen that did not move, in the
# vendored loop - was a defect and is fixed. An entry can only be added by writing down
# why, and it must be removed when the two converge.
DECLARED_DIFFERENCES: dict[str, tuple[str, str, tuple[str, str]]] = {}


@pytest.mark.parametrize("name,moved,probability", CASES, ids=[case[0] for case in CASES])
def test_both_loops_give_the_same_answer(name: str, moved: bool, probability: float | None) -> None:
    ours = run_ours(moved, probability)
    theirs = run_theirs(moved, probability)
    declared = DECLARED_DIFFERENCES.get(name)
    if declared is not None:
        dated, why, (expected_ours, expected_theirs) = declared
        assert dated and why, f"{name} was declared without a date or a reason"
        assert (ours, theirs) == (expected_ours, expected_theirs), (
            f"{name}: declared {expected_ours!r}/{expected_theirs!r} on {dated}, now "
            f"{ours!r}/{theirs!r} - update or remove the declaration"
        )
        return
    assert ours == theirs, f"{name}: ours said {ours!r}, the vendored loop said {theirs!r}"


def test_both_loops_accept_a_done_the_control_itself_confirmed() -> None:
    """The rule that landed in both loops, RUN in both loops rather than read in their text.

    The first version of this test proved the shipped loop by running it and the vendored one
    by asserting that `_effect_satisfied` appears in its source. That is a check on a file's
    text: the function could ignore its witness entirely and all ten tests in this file still
    passed. Both halves are run now, with the same case and the same expected answer.
    """
    assert run_ours(False, None, witness="the control changed afterwards") == "done"
    # The vendored loop answers `done` here too, AND IT ANSWERS `done` WITHOUT THE WITNESS:
    # see the test below. Asserting the answer alone would pass for the wrong reason, which
    # is the fault this whole file exists to catch, so the claim is split in two.
    assert run_theirs(False, None, witness="the control changed afterwards") == "done"


def test_the_vendored_loops_witness_cannot_yet_be_shown_to_change_an_answer() -> None:
    """Wiring `ExecResult.witness` was necessary and is not sufficient.

    The field exists now and `brain/loop.py` reads it, so the branch is reachable in
    principle. In every case this harness can build it changes nothing: with no verifier the
    vendored loop answers `done` on a screen that did not move whether a witness is there or
    not, and with a verifier that rejects it answers `unverified` whether a witness is there
    or not - the verifier's verdict wins before the witness is consulted. So the branch is
    still unproven, and this test says so instead of letting the test above claim it.

    The day a witness changes the vendored loop's answer, this fails, and the case that
    proves it belongs in `CASES` where both loops are run against it.
    """
    cases = [(moved, probability) for moved, probability in ((False, None), (False, 0.0), (True, 0.0), (False, 1.0))]
    same = [
        (moved, probability, run_theirs(moved, probability, witness="the control changed afterwards"))
        for moved, probability in cases
        if run_theirs(moved, probability, witness="the control changed afterwards") == run_theirs(moved, probability)
    ]
    assert same == [(moved, probability, run_theirs(moved, probability)) for moved, probability in cases], (
        "a witness now changes the vendored loop's answer: move that case into CASES and make "
        f"the fence prove it in both loops - {same}"
    )


def test_a_witness_is_what_the_application_said_and_not_the_acknowledgement() -> None:
    """`ExecResult` carries the witness, because that is where the vendored loop reads it.

    On 20 December the field did not exist: `brain/loop.py` read
    `getattr(res, "witness", "")` from a result that never had one, so `_last_witness` was
    always empty and the branch could not run. A branch that cannot run is a claim in the
    shape of code, and only a test that runs the loop can tell the difference.
    """
    from drishti.act.executor import ExecResult
    from drishti.engine.commands import Command

    result = ExecResult(command=Command(verb="type", args={"text": "hello"}, raw='type "hello"'), witness="the field shows the text")
    assert getattr(result, "witness", "") == "the field shows the text"


# --------------------------------------------------------------- the register
# Every entry: the decision or read that differs, the date it was written down, and why.
# An entry that is no longer true fails `test_the_register_is_still_true`.
REGISTER = [
    (
        "done with unverified text",
        "2026-12-20",
        "The typed-text check (unverified_typing) exists only in ours: the shipped loop can "
        "refuse a done for typing the wrong text, the vendored loop cannot.",
        "ours",
    ),
    (
        "typing read-back unreadable",
        "2026-12-20",
        "Ours has an ending word for a field that could not be read back after typing; the "
        "vendored loop carries `readback_unreadable` as a field and no ending for it.",
        "ours",
    ),
    (
        'run.stopped = "planned"',
        "2026-12-20",
        "Ours distinguishes a run that was never permitted to act (dry run, nothing sent) from "
        "a failure. The vendored loop has no such word.",
        "ours",
    ),
    (
        "named_lines",
        "2026-12-20",
        "The naming module and the named/pixel line counts are engine-only; the vendored loop "
        "has no naming concept at all.",
        "ours",
    ),
    (
        "early_done_threshold",
        "2026-12-20",
        "The vendored loop can mark a task done on a probability of 0.8 before the planner's "
        "next turn. The shipped loop has no early-done path.",
        "theirs",
    ),
]


@pytest.mark.parametrize("word,dated,why,side", REGISTER, ids=[entry[0] for entry in REGISTER])
def test_the_register_is_still_true(word: str, dated: str, why: str, side: str) -> None:
    """A declared difference must still be one, or the register is a lie that hides drift."""
    assert dated and why, f"{word} was declared without a date or a reason"
    if side == "ours":
        assert word in OURS_SOURCE, f"{word} is no longer in ours; remove it from the register"
        assert word not in THEIRS_SOURCE, f"{word} is now in the vendored loop too; remove it from the register"
    else:
        assert word in THEIRS_SOURCE, f"{word} is no longer in the vendored loop; remove it from the register"
        assert word not in OURS_SOURCE, f"{word} is now in ours too; remove it from the register"
