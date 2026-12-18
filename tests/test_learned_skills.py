"""A skill learned from a task that worked: offered once, kept only if he says yes.

The three failures this file is written against are the ones that make a learned
skill worse than none:

* a trigger that fires on the wrong request - the matching is whole-phrase or
  every content word, never a partial overlap, and it is tested against the words
  he actually uses, in Tenglish and in Telugu script;
* a skill built out of screen coordinates, which is true of one window for one
  minute - only lines with a stable verb and no place become steps;
* a question that eats the next instruction, or a proposal that comes back every
  time the same job runs - an offer is recorded before it is spoken, and only an
  answer is treated as an answer.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from drishti import learning
from drishti.config import Config
from drishti.intelligence import catalogue, covers
from drishti.server.session import Session
from drishti.skills import Skill, load_skill, load_skills, match

NOTES = "open notepad and type the meeting notes"
NOTES_LINES = ['open "notepad"', 'type "the meeting notes"']


def skill(name: str, when: str) -> Skill:
    return Skill(name=name, when=(when,), steps=('open "x"',), body="", path=Path("/tmp"))


# ------------------------------------------------------------------ the trigger
def test_the_words_he_said_are_the_trigger(tmp_path: Path) -> None:
    proposal = learning.propose(NOTES, NOTES_LINES, data_dir=tmp_path)
    assert proposal is not None
    assert proposal.when == (NOTES,)
    learning.accept(proposal, data_dir=tmp_path)
    saved = catalogue(str(tmp_path))
    found = match(NOTES, saved)
    assert found is not None and found.name == proposal.name
    # The gate the planner reads: the words he said, with a word on the end, and with
    # the order changed, all cover it.
    assert covers(found, NOTES)
    assert covers(found, "open notepad and type the meeting notes for today")
    assert covers(found, "type the meeting notes and open notepad")
    # A different job that shares most of its words does not.
    assert not covers(found, "open notepad")
    assert not covers(found, "open the browser and type a search")


def test_tenglish_and_telugu_triggers() -> None:
    paata = skill("paata", "paata vey")
    assert covers(paata, "aa paata malli vey")  # play that song again
    assert covers(paata, "paata vey")  # the words he taught it
    assert not covers(paata, "video vey")  # a different thing to play
    assert not covers(paata, "paata aapesi")  # stop the song is not play it

    telugu = skill("report", "రిపోర్ట్ పంపు")
    assert covers(telugu, "నా రిపోర్ట్ పంపు")  # send my report
    assert covers(telugu, "రిపోర్ట్ పంపు")  # the words he taught it
    assert not covers(telugu, "రిపోర్ట్ చూపించు")  # show the report is not send it


def test_a_partial_overlap_is_not_a_match() -> None:
    settings = skill("settings", "open the settings page")
    # Two of the three words, which is what the loose score lets through - and the gate
    # the planner reads refuses it, which is the whole point of having two of them.
    assert not covers(settings, "open the chrome page")
    assert covers(settings, "open the settings page")
    assert covers(settings, "settings page open chey")


def test_the_longer_match_wins() -> None:
    wide = skill("files", "open a file")
    narrow = skill("resume", "open the resume file")
    assert match("open the resume file please", [wide, narrow]).name == "resume"  # type: ignore[union-attr]


# -------------------------------------------------------------------- the steps
def test_only_lines_without_a_place_are_kept() -> None:
    lines = [
        'open "notepad"',
        "click 640 360",
        'type "the notes"',
        "drag 10 10 200 200",
        "press #3",
        "press ctrl+s",
        "focus #4",
        "wait 300",
        'note "saved"',
        "scroll -3",
    ]
    assert learning.stable_steps(lines) == [
        'open "notepad"',
        'type "the notes"',
        "press ctrl+s",
        "wait 300",
        'note "saved"',
    ]


def test_a_run_of_clicks_is_not_a_skill(tmp_path: Path) -> None:
    assert learning.propose("click the save button", ["click 640 360", "click 900 120"], data_dir=tmp_path) is None
    # One acting line and one wait is not a job either.
    assert learning.propose("open notepad", ['open "notepad"', "wait 300"], data_dir=tmp_path) is None


# -------------------------------------------------------------------- the offer
def test_nothing_is_written_until_he_says_yes(tmp_path: Path) -> None:
    proposal = learning.propose(NOTES, NOTES_LINES, data_dir=tmp_path)
    assert proposal is not None
    assert not (tmp_path / "skills").exists()
    path = learning.save(proposal, tmp_path)
    saved = load_skill(path)
    assert saved.steps == tuple(NOTES_LINES)
    assert saved.when == (NOTES,)


def test_an_offer_is_made_once(tmp_path: Path) -> None:
    assert learning.propose(NOTES, NOTES_LINES, data_dir=tmp_path) is not None
    # Same run again, in this process and in a fresh read of the record.
    assert learning.propose(NOTES, NOTES_LINES, data_dir=tmp_path) is None
    assert (
        learning.Offers.load(tmp_path).status(
            learning.Proposal(name="x", when=(NOTES,), steps=tuple(NOTES_LINES), request=NOTES).fingerprint
        )
        == "offered"
    )


def test_an_ignored_offer_does_not_come_back(tmp_path: Path) -> None:
    first = learning.propose(NOTES, NOTES_LINES, data_dir=tmp_path)
    assert first is not None
    # He says something else instead: the offer is dropped, not answered.
    assert learning.answer("open chrome") == ""
    assert learning.propose(NOTES, NOTES_LINES, data_dir=tmp_path) is None


def test_ignored_offers_do_not_accumulate(tmp_path: Path) -> None:
    first = learning.propose(NOTES, NOTES_LINES, data_dir=tmp_path)
    second = learning.propose('open "spotify"', ['open "spotify"', 'type "kesariya"'], data_dir=tmp_path)
    third = learning.propose('open "excel"', ['open "excel"', 'type "budget"'], data_dir=tmp_path)
    assert first and second and third
    offers = learning.Offers.load(tmp_path)
    assert len(offers.offers) == 3
    # One waiting question, and it is the newest: a second offer replaces the first.
    assert offers.pending() is not None and offers.pending().name == third.name  # type: ignore[union-attr]
    assert not (tmp_path / "skills").exists()


def test_a_declined_skill_is_not_offered_again(tmp_path: Path) -> None:
    proposal = learning.propose(NOTES, NOTES_LINES, data_dir=tmp_path)
    assert proposal is not None
    learning.decline(proposal, data_dir=tmp_path)
    assert learning.propose(NOTES, NOTES_LINES, data_dir=tmp_path) is None
    assert learning.Offers.load(tmp_path).pending() is None


def test_a_job_that_is_already_a_skill_is_not_offered(tmp_path: Path) -> None:
    proposal = learning.propose(NOTES, NOTES_LINES, data_dir=tmp_path)
    assert proposal is not None
    learning.accept(proposal, data_dir=tmp_path)
    saved = catalogue(str(tmp_path))
    assert learning.propose(NOTES, NOTES_LINES, data_dir=tmp_path, skills=saved) is None


def test_the_shipped_skills_are_not_offered_again(tmp_path: Path) -> None:
    shipped = load_skills(Path("skills"))
    request = "make me a deck about speech models"
    assert match(request, shipped) is not None
    assert learning.propose(request, ['open "powerpoint"', 'type "a deck"'], data_dir=tmp_path) is None


# ------------------------------------------------------------------- the answer
@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("ha", "yes"),
        ("Ha", "yes"),
        ("ha mawa", "yes"),
        ("sare", "yes"),
        ("ok", "yes"),
        ("avunu", "yes"),
        ("vaddu", "no"),
        ("ledu", "no"),
        ("no", "no"),
        ("ok open chrome", ""),
        ("ha chey", ""),
        ("open chrome", ""),
        ("ha vaddu", ""),
        ("no idea what you mean", ""),
        ("", ""),
    ],
)
def test_an_answer_has_to_be_an_answer(said: str, expected: str) -> None:
    assert learning.answer(said) == expected


# ------------------------------------------------------------- the session path
class Ws:
    """A client connection that keeps what the session sent it."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, message: str) -> None:
        self.sent.append(json.loads(message))


class Result:
    def __init__(self, status: str, summary: str = "") -> None:
        self.status = status
        self.summary = summary
        self.error = ""
        self.turns = 1
        self.commands = len(NOTES_LINES)


class Brain:
    """The planner, reduced to what the ending and the offer read."""

    def __init__(self, result: Result, lines: list[str]) -> None:
        self.result = result
        self.lines = lines
        self.said: list[str] = []
        self.confirmed: list[str] = []
        self.recording = None
        self.cfg = type("Cfg", (), {"guide": False})()

    async def run(self, _task: str) -> Result:
        return self.result


async def _noop(*_args: Any, **_kwargs: Any) -> None:
    return None


def run_a_task(tmp_path: Path, request: str, lines: list[str]) -> tuple[Session, Ws]:
    cfg = Config(provider="fake:demo", decider="fake")
    cfg.data_dir = str(tmp_path / "data")
    cfg.runs_dir = str(tmp_path / "runs")
    (tmp_path / "data").mkdir()
    (tmp_path / "runs").mkdir()
    ws = Ws()
    session = Session(cfg, ws=ws)
    task = session.tasks.add(request, activate=True)
    session.user_tasks.add(task.id)
    session.fresh = _noop  # type: ignore[method-assign]
    session.label = _noop  # type: ignore[method-assign]
    session.start_capture = lambda *_a, **_k: None  # type: ignore[method-assign]
    session.refresh_elements = lambda: None  # type: ignore[method-assign]
    session._run_next_queued = _noop  # type: ignore[method-assign]

    async def wait_first() -> bool:
        return True

    session.ring.wait_first = wait_first  # type: ignore[method-assign]

    async def preview(_brain: Any, _task: Any) -> Result:
        # What the sink does when the client acknowledges a line.
        session.posted_lines.extend(lines)
        return Result("done", "typed the meeting notes")

    session._preview_then_run = preview  # type: ignore[method-assign]
    asyncio.run(session.plan(Brain(Result("done"), lines), task))
    return session, ws


def says(ws: Ws) -> list[str]:
    return [event["data"]["text"] for event in ws.sent if event["type"] == "say"]


def test_a_finished_task_offers_itself_once_and_saves_on_yes(tmp_path: Path) -> None:
    session, ws = run_a_task(tmp_path, NOTES, NOTES_LINES)
    offers = [line for line in says(ws) if "keep it as a skill" in line]
    assert len(offers) == 1
    assert offers[0].endswith("Say yes, or ignore this.")
    assert not (tmp_path / "data" / "skills").exists()

    asyncio.run(session.start("ha", user=True))
    assert "Saved as a skill" in says(ws)[-1]
    saved = catalogue(str(tmp_path / "data"))
    assert offers[0].split('"')[1] in [item.name for item in saved]


def test_a_new_request_is_not_eaten_by_the_question(tmp_path: Path) -> None:
    session, ws = run_a_task(tmp_path, NOTES, NOTES_LINES)
    assert session.pending_offer is not None
    assert session.answer_offer("open chrome") is None
    assert session.pending_offer is None
    assert not (tmp_path / "data" / "skills").exists()


def test_a_run_that_kept_nothing_says_nothing(tmp_path: Path) -> None:
    _, ws = run_a_task(tmp_path, "click the save button", ["click 640 360", "click 900 120"])
    assert not [line for line in says(ws) if "keep it as a skill" in line]


def test_the_cli_reads_the_users_own_folder(tmp_path: Path) -> None:
    """The real command, in a real process, over the folder a learned skill lands in."""
    data = tmp_path / "data"
    data.mkdir()
    proposal = learning.propose(NOTES, NOTES_LINES, data_dir=data)
    assert proposal is not None
    learning.accept(proposal, data_dir=data)

    env = dict(os.environ, DRISHTI_DATA_DIR=str(data), PYTHONPATH="src", PYTHONIOENCODING="utf-8")
    listed = subprocess.run(
        [sys.executable, "-m", "drishti", "skills"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert listed.returncode == 0, listed.stderr
    assert proposal.name in listed.stdout
    assert "make-a-deck" in listed.stdout  # the shipped ones are still there

    matched = subprocess.run(
        [sys.executable, "-m", "drishti", "skills", "open notepad and type the meeting notes for today"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert matched.returncode == 0, matched.stderr
    assert proposal.name in matched.stdout
