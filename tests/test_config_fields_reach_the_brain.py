"""The settings a person changes have to reach the object the engine reads.

Four reads in the engine named a field its config object did not have, so each
one answered a default instead of the setting: the language hint was read as
`stt_language` when the object calls it `language`, so the planner was never told
what language the person speaks; `direct_tools` and `artifact_dir` were read off
an object that carried neither, so turning the artifact lane off did nothing and
files always landed in ~/Documents; and `queue_split` was a field on neither
config class, so that guard never fired at all.

The scan in tests/test_done_needs_a_change.py stops the shape coming back. These
tests prove each setting arrives.
"""

from __future__ import annotations

from typing import Any

from drishti.brain.loop import BrainConfig
from drishti.config import Config
from drishti.engine.adapter import OurBrain
from drishti.engine.session import SessionOurBrain

from tests.test_engine_vendored_parity import Provider, Ring, Sink


def ours(config: Any) -> OurBrain:
    from drishti.clock import SessionClock
    from drishti.engine.safety import SafetyGate
    from drishti.engine.tasks import TaskStore
    from drishti.killswitch import KillSwitch

    return OurBrain(
        provider=Provider([]),
        decider=None,
        ring=Ring(),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=config,
        printer=lambda message: None,
    )


def frame() -> Any:
    from drishti.engine.adapter import OurFrame

    return OurFrame(width=1024, height=768, jpeg=b"", t=0.0, at_ms=0)


def test_the_language_the_person_speaks_reaches_the_prompt() -> None:
    from drishti.audio.stt import language_name

    brain = ours(BrainConfig(language="te"))
    messages = brain._messages(frame(), "open Notepad", [])
    system = str(messages[0].content)
    assert "Language:" in system, system[-600:]
    assert f"the user speaks {language_name('te')}" in system


def test_the_language_is_named_in_the_prompt_not_spelled_as_its_code() -> None:
    """The sentence is templated on the detected language, and it names it.

    Telugu was not in the name table, so a Telugu utterance produced "the user
    speaks te" - the right language as a code the model has to interpret, which is
    not the same instruction. The table now carries the languages this product is
    spoken in.
    """
    for code, name in (("te", "Telugu"), ("hi", "Hindi"), ("en", "English"), ("ta", "Tamil")):
        system = str(ours(BrainConfig(language=code))._messages(frame(), "t", [])[0].content)
        assert f"the user speaks {name}." in system, (code, system[-300:])
        assert f"the user speaks {code}." not in system, code


def test_with_no_language_the_prompt_has_no_language_line() -> None:
    brain = ours(BrainConfig(language=""))
    system = str(brain._messages(frame(), "open Notepad", [])[0].content)
    assert "Language:" not in system


def test_the_pointer_lane_is_not_claimed_by_our_engine() -> None:
    """Our engine takes no pointer lane, whatever a config says."""
    brain = ours(BrainConfig())
    system = str(brain._messages(frame(), "open Notepad", [])[0].content)
    assert "Pointer lane" not in system


def test_the_artifact_lane_and_its_directory_are_settings_the_brain_carries(tmp_path: Any) -> None:
    config = BrainConfig(direct_tools=False, artifact_dir=str(tmp_path))
    brain = SessionOurBrain.__new__(SessionOurBrain)
    brain.config = config
    brain.cfg = config
    assert brain.artifact_dir() == tmp_path
    import asyncio

    assert asyncio.run(brain.direct_edit("change a line")) is None
    assert asyncio.run(brain.direct_artifact("write the release notes")) is None


def test_a_session_carries_the_two_settings_from_the_config() -> None:
    """The wiring, not just the field: Config -> the BrainConfig a session builds."""
    import inspect

    from drishti.server import session as server_session

    source = inspect.getsource(server_session)
    assert "direct_tools=cfg.direct_tools" in source
    assert "artifact_dir=cfg.artifact_dir" in source
    assert "done_needs_change=cfg.done_needs_change" in source
    for field in ("direct_tools", "artifact_dir", "done_needs_change"):
        assert field in BrainConfig.__dataclass_fields__
        assert field in Config.__dataclass_fields__
