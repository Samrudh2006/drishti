"""What a person reads when something goes wrong: does it say what to do next?

`tests/test_client_brain_trouble.py` holds the three ways a brain fails to a sentence
that names the address, says what happened and says what to try, and
`tests/test_refusal_sentences.py` holds a refusal to "you did not confirm it, so
nothing was done". This file asks the same question of the rest of the error surface,
one test per family: a provider that failed, capture that produced no frame, an action
the product refused, and a tool that did not answer.

A sentence names a next step when it tells the person something they can do: ask
again, start the server, fix the key, install the missing piece, wait for a frame. A
sentence that only says what went wrong does not, and it is the finding this file
exists to produce rather than something to fix by rewording the product to suit the
test. Where the sentence in the tree is one of those, the test is a strict xfail with
the sentence quoted in its reason: it fails today on purpose, and it fails again as an
unexpected pass the day the copy is fixed, so the marker cannot outlive the finding.

The findings this file carries at this commit:

* capture  "dxgi: unavailable; mss: unavailable", printed as
           "capture unavailable: ..." - it says which rungs failed and never what the
           person can do about it (turn the GPU capture on, run the probe, or accept
           the floor).
* refused  "Drishti does not act in terminal or shell windows" - a rule, not an
           instruction: nothing tells the person to do it themselves in that window.
* tool     "the tests did not finish in 180s" - no timeout, no way to raise it, and
           no "run them yourself"; the same is true of "no acknowledgement" on the
           wire, which is the other half of this family.
"""

from __future__ import annotations

import re

from pathlib import Path

import pytest

from drishti.capture.ladder import CaptureLadder, CaptureUnavailable
from drishti.codetool import verify
from drishti.engine.protected import app_refusal
from drishti.engine.provider.errors import (
    AUTH,
    BROKEN,
    CONFIG,
    ERROR,
    NOT_FOUND,
    NOT_READY,
    NOT_RUNNING,
    RATE_LIMITED,
    REQUEST,
    SERVER,
    STALLED,
    TIMEOUT,
    UNREACHABLE,
    own_failure,
)

# What counts as a next step: an instruction the person can carry out. These are the
# phrases the product's own good sentences use - the provider table's "until the key is
# fixed", the setup page's "install it, come back to this tab and press Check again",
# the brain's "Try again in a moment" - and a sentence with none of them only says what
# went wrong. It is a floor, not a style guide: a sentence can name a step in words
# nobody listed and it is still the test's job to add the word here.
NEXT_STEP = (
    "try again",
    "trying again",
    "start it",
    "install",
    "press",
    "run",
    "wait for",
    "check",
    "fix",
    "fixed",
    "open",
    "set",
    "grant",
    "unmute",
    "use",
    "needs",
)


def names_a_next_step(sentence: str) -> bool:
    """Whether a sentence tells the person something they can do about it.

    Matched as whole words on a sentence with its punctuation flattened, so "set." and
    "set up" both count and "useful" does not count as "use".
    """
    plain = " " + " ".join(re.sub(r"[^a-z0-9]+", " ", sentence.lower()).split()) + " "
    return any(f" {cue} " in plain for cue in NEXT_STEP)


class Unavailable:
    """A capture rung that says it cannot run, the way a real one does."""

    def __init__(self, name: str) -> None:
        self.name = name

    def available(self) -> bool:
        return False

    def grab(self, display: object, max_edge: int) -> object:  # pragma: no cover - never called
        raise AssertionError("an unavailable rung was asked for a frame")


class Screen:
    x = 0.0
    y = 0.0
    width_pt = 1920.0
    height_pt = 1080.0


# --- the checker can say no --------------------------------------------------


def test_the_checker_rejects_a_sentence_that_only_says_what_went_wrong() -> None:
    """The negative control: the sentences this file is about have to be rejected."""
    assert names_a_next_step("Model call failed (openai:gpt-6-luna): 401 invalid api key") is False
    assert names_a_next_step("no acknowledgement") is False
    assert names_a_next_step("the tests did not finish in 180s") is False
    assert names_a_next_step("Drishti does not act in terminal or shell windows") is False


def test_the_checker_accepts_the_sentences_the_product_already_got_right() -> None:
    assert names_a_next_step("Model busy. Try again in a moment.")
    assert names_a_next_step("No model yet. Press this to set one up.")
    assert names_a_next_step("No screen frame yet: Drishti needs Screen Recording to act.")


# --- the four families -------------------------------------------------------


@pytest.mark.parametrize(
    "kind",
    [RATE_LIMITED, STALLED, NOT_READY, SERVER, AUTH, NOT_FOUND, REQUEST, UNREACHABLE, TIMEOUT, BROKEN, NOT_RUNNING, CONFIG, ERROR],
)
def test_a_provider_failure_says_whether_asking_again_can_help(kind: str) -> None:
    """Every kind of provider failure carries advice, and the advice is a next step.

    The table in `engine/provider/errors.py` is the one place a failure is classified,
    so this walks every kind it names rather than one example of each shape.
    """
    failure = own_failure(kind, "the server said no")
    said = failure.advice()
    assert names_a_next_step(said), f"{kind}: {said!r} says what went wrong and not what to do"


def test_a_refused_connection_names_the_address_it_could_not_reach() -> None:
    """The provider half a person needs: which address, and whether a retry helps."""
    import httpx

    from drishti.engine.provider.errors import ending

    sentence, model = ending(
        httpx.ConnectError("connection refused"), provider="ollama", model="qwen3-vl:2b"
    )
    assert "ollama" not in sentence, "the model name is written by the caller, not twice here"
    assert "127.0.0.1" not in sentence  # no host was given, so none is invented
    assert names_a_next_step(sentence), sentence
    assert model == "ollama:qwen3-vl:2b"


@pytest.mark.xfail(
    strict=True,
    reason=(
        "the sentence is 'dxgi: unavailable; mss: unavailable' and the CLI prefixes it with "
        "'capture unavailable: '. It names the rungs and no next step: nothing says to run the "
        "probe, turn on GPU capture, or that the floor is what is left."
    ),
)
def test_a_capture_failure_names_the_next_step() -> None:
    ladder = CaptureLadder([Unavailable("dxgi"), Unavailable("mss")])
    with pytest.raises(CaptureUnavailable) as caught:
        ladder.grab(Screen(), 1280)
    said = f"capture unavailable: {caught.value}"
    assert names_a_next_step(said), said


@pytest.mark.xfail(
    strict=True,
    reason=(
        "the sentence is 'Drishti does not act in terminal or shell windows'. It states the rule "
        "and never tells the person to run the line themselves in that window, which is the one "
        "thing they can do next."
    ),
)
def test_a_refused_action_names_the_next_step() -> None:
    said = app_refusal("WindowsTerminal.exe")
    assert said, "a refusal with no sentence is a silent refusal"
    assert names_a_next_step(said), said


@pytest.mark.xfail(
    strict=True,
    reason=(
        "the sentence is 'the tests did not finish in 1s'. It says what happened, with no way to "
        "raise the bound and no 'run them yourself'. The wire's 'no acknowledgement' is the same "
        "shape on the other side of this family."
    ),
)
def test_a_tool_that_did_not_answer_names_the_next_step(tmp_path: Path) -> None:
    """A project whose own test command outlives the bound: the tool did not answer.

    The command is pytest, which `codetool` reads from the project's own pyproject.toml,
    and the project's conftest sleeps past the bound. It is one process, so the timeout
    kills it rather than leaving a child behind for the suite to collect.
    """
    (tmp_path / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["."]\n', encoding="utf-8")
    (tmp_path / "conftest.py").write_text("import time\n\ntime.sleep(5)\n", encoding="utf-8")
    (tmp_path / "test_slow.py").write_text("def test_nothing():\n    assert True\n", encoding="utf-8")
    result = verify(tmp_path, timeout_s=1)
    assert not result.ok
    assert names_a_next_step(result.summary), result.summary
