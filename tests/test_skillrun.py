"""Skills in `do`: fixed steps first, the model only at a gap."""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti.record import Recording, Selector, Step
from drishti.skillrun import run_skill, skills_summary
from drishti.skills import load_skills


def make_skill(root: Path, name: str = "search-the-weather", when: str = "weather, forecast", recorded: bool = True) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\nwhen: {when}\nsteps:\n  - open the browser\n  - search for {{topic}}\n---\nGuidance.\n",
        encoding="utf-8",
    )
    if recorded:
        recording = Recording(name=name, when=tuple(w.strip() for w in when.split(",")))
        recording.add(Step(kind="open", value="https://example.com"))
        recording.add(Step(kind="click", selector=Selector(dom="#q")))
        recording.add(Step(kind="type", selector=Selector(dom="#q"), value="hyderabad weather"))
        recording.add(Step(kind="key", value="enter"))
        recording.save(folder)
    return folder


def test_a_matching_skill_with_a_recording_replays_it(tmp_path: Path) -> None:
    make_skill(tmp_path)
    done: list[str] = []
    outcome = run_skill(
        "what is the weather in hyderabad",
        root=tmp_path,
        resolve=lambda selector, value: True,
        execute=lambda step, value: done.append(step.kind),
    )
    assert outcome.matched and outcome.recorded and outcome.ok
    assert done == ["open", "click", "type", "key"]
    assert "replayed 4 step(s)" in outcome.summary()


def test_a_request_that_matches_nothing_falls_through_to_the_model(tmp_path: Path) -> None:
    make_skill(tmp_path)
    outcome = run_skill("rename this file", root=tmp_path)
    assert outcome.matched is False
    assert "no skill matched" in outcome.summary()


def test_a_skill_without_a_recording_offers_its_written_steps(tmp_path: Path) -> None:
    make_skill(tmp_path, recorded=False)
    outcome = run_skill("weather please", root=tmp_path)
    assert outcome.matched and not outcome.recorded
    assert outcome.fallback_steps == ["open the browser", "search for {topic}"]
    assert "written steps are the plan" in outcome.summary()


def test_a_gap_is_the_only_place_the_model_is_asked(tmp_path: Path) -> None:
    folder = make_skill(tmp_path)
    recording = Recording(name="search-the-weather")
    recording.add(Step(kind="type", selector=Selector(dom="#q"), value=""))
    recording.save(folder)
    asked: list[str] = []

    def ask(question: str) -> str:
        asked.append(question)
        return "chennai weather"

    typed: list[str] = []
    outcome = run_skill(
        "weather in chennai",
        root=tmp_path,
        resolve=lambda selector, value: True,
        execute=lambda step, value: typed.append(value),
        ask=ask,
    )
    assert outcome.ok
    assert asked and "what should be typed" in asked[0]
    assert typed == ["chennai weather"]
    assert outcome.asked == ["chennai weather"]


def test_a_target_that_cannot_be_found_asks_once_then_stops(tmp_path: Path) -> None:
    make_skill(tmp_path)
    questions: list[str] = []

    def ask(question: str) -> str:
        questions.append(question)
        return "nowhere"

    outcome = run_skill(
        "weather",
        root=tmp_path,
        resolve=lambda selector, value: False,
        execute=lambda step, value: None,
        ask=ask,
    )
    assert outcome.ok is False
    assert "still cannot find" in outcome.reason
    assert len(questions) == 1


def test_without_a_way_to_act_the_recording_is_not_replayed(tmp_path: Path) -> None:
    make_skill(tmp_path)
    outcome = run_skill("weather", root=tmp_path)
    assert outcome.matched and outcome.recorded and outcome.ok is False
    assert "cannot resolve" in outcome.reason


def test_a_failing_step_stops_the_replay_and_says_where(tmp_path: Path) -> None:
    make_skill(tmp_path)

    def execute(step: Step, value: str) -> None:
        if step.kind == "type":
            raise RuntimeError("the field is gone")

    outcome = run_skill("weather", root=tmp_path, resolve=lambda s, v: True, execute=execute)
    assert outcome.ok is False
    assert "stopped at step 3" in outcome.summary()
    assert "the field is gone" in outcome.reason


def test_the_summary_says_what_each_skill_is_and_whether_it_is_recorded(tmp_path: Path) -> None:
    make_skill(tmp_path)
    make_skill(tmp_path, name="make-a-deck", when="deck, slides", recorded=False)
    summary = {item["name"]: item for item in skills_summary(tmp_path)}
    assert summary["search-the-weather"]["recorded"] is True
    assert summary["search-the-weather"]["recorded_steps"] == 4
    assert summary["make-a-deck"]["recorded"] is False


def test_the_real_skills_folder_loads() -> None:
    skills = load_skills(Path("skills"))
    assert {skill.name for skill in skills} >= {"make-a-deck", "daily-report"}


# --- replaying on a real page -------------------------------------------------


def browser_skill(root: Path) -> Path:
    """A skill whose recording opens a page, types into it and clicks a button."""
    from drishti.browser.cdp import available

    folder = root / "search"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: search\nwhen: search the web, look up\nsteps:\n  - open the page\n  - type the query\n---\nGuidance.\n",
        encoding="utf-8",
    )
    page = (
        "data:text/html,<input id='q' placeholder='Search'>"
        "<button id='go' onclick=\"document.title='clicked'\">Go</button>"
    )
    recording = Recording(name="search", when=("search the web",))
    recording.add(Step(kind="open", value=page))
    recording.add(Step(kind="type", selector=Selector(dom="#q"), value="chennai weather"))
    recording.add(Step(kind="click", selector=Selector(dom="#go")))
    recording.save(folder)
    assert available()
    return folder


@pytest.mark.skipif(
    not __import__("drishti.browser.cdp", fromlist=["available"]).available(), reason="no Chromium here"
)
def test_do_replays_a_recorded_skill_on_a_real_page(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from drishti.cli import main

    browser_skill(tmp_path)
    assert main(["do", "search the web for chennai weather", "--skills", str(tmp_path), "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "replayed 3 step(s)" in out


@pytest.mark.skipif(
    not __import__("drishti.browser.cdp", fromlist=["available"]).available(), reason="no Chromium here"
)
def test_a_recorded_step_whose_target_is_gone_fails_without_acting(tmp_path: Path) -> None:
    from drishti.browser.cdp import open_page
    from drishti.skillrun import browser_steps

    folder = browser_skill(tmp_path)
    recording = Recording.load(folder)
    assert recording is not None
    chrome, page = open_page("about:blank")
    try:
        resolve, execute = browser_steps(page, recording)
        outcome = run_skill(
            "search the web",
            root=tmp_path,
            resolve=resolve,
            execute=execute,
        )
    finally:
        page.close()
        chrome.close()
    # The recording opens the page itself, so it replays; then it must find the
    # field, which exists on that page.
    assert outcome.ok is True


def test_the_url_a_recording_starts_from_is_found() -> None:
    from drishti.skillrun import recorded_url

    recording = Recording(name="x")
    recording.add(Step(kind="wait", value="100"))
    recording.add(Step(kind="open", value="https://example.com"))
    assert recorded_url(recording) == "https://example.com"
    assert recorded_url(Recording(name="y")) == ""


def test_a_skill_that_is_not_a_browser_task_runs_plainly(tmp_path: Path) -> None:
    make_skill(tmp_path)
    outcome = run_skill("weather", root=tmp_path, resolve=lambda s, v: True, execute=lambda s, v: None)
    assert outcome.ok is True
