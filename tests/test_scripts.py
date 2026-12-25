"""Scripts: a repeatable job becomes a runnable file, and the file really runs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

import pytest

from drishti.browser.cdp import available
from drishti.drafting import draft_skill, inspect
from drishti.browser.cdp import open_page
from drishti.scripts import SCRIPT_NAME, emit, load_replay, steps_from_replay, write_script

PAGE = (
    "<!doctype html><html><body>"
    "<h1>Deploys</h1>"
    '<input id="q" placeholder="Search deploys">'
    "<button onclick=\"document.getElementById('out').textContent=document.getElementById('q').value\">Search</button>"
    '<div id="out">idle</div>'
    "</body></html>"
)
DATA_URL = "data:text/html," + quote(PAGE)
SRC = Path(__file__).resolve().parents[1] / "src"


def run_script(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run a generated script the way an installed package would run it.

    The script imports drishti, so the source tree goes on its path. Without
    this the test only passes where the package happens to be installed, and a
    clean checkout fails for a reason that has nothing to do with the script.
    """
    env = dict(os.environ)
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    return subprocess.run(
        [sys.executable, str(script), *args], capture_output=True, text=True, timeout=120, check=False, env=env
    )


def replay() -> dict[str, object]:
    return {
        "app": "Deploys page",
        "draft": True,
        "steps": [
            {"do": "type into", "target": "Search deploys", "gap": "search_deploys_value"},
            {"do": "press", "target": "Search", "gap": ""},
            {"do": "read the result that appears and say it in one line", "target": "", "gap": ""},
        ],
    }


# -- what a script can carry ------------------------------------------------


def test_only_steps_with_a_target_become_script_steps() -> None:
    steps = steps_from_replay(replay())
    assert [step["do"] for step in steps] == ["type into", "press"]
    assert steps[0]["gap"] == "search_deploys_value"


def test_the_script_names_elements_and_carries_no_coordinates() -> None:
    source = emit(replay(), name="check-deploys")
    assert '"Search deploys"' in source
    assert '"do": "press"' in source
    assert "rect" not in source and "coordinates" not in source


def test_the_values_are_gaps_on_the_command_line_not_in_the_file() -> None:
    source = emit(replay(), name="check-deploys")
    assert "search_deploys_value" in source
    assert "--set" in source
    assert "hello" not in source


def test_a_skill_with_no_scriptable_steps_is_refused() -> None:
    from drishti.skills import load_skill

    folder = Path("/tmp/drishti-no-script")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        "---\nname: think-about-it\nwhen: think\nsteps:\n  - think about what to do\n---\n",
        encoding="utf-8",
    )
    skill = load_skill(folder)
    with pytest.raises(ValueError):
        write_script(skill, {"steps": [{"do": "think", "target": ""}]})


# -- against a real page ----------------------------------------------------

# If you are here because these two failed on CI, this is not your bug.
#
# They start a real headless Chrome, and on a loaded runner Chrome can take longer
# than the five seconds `browser/cdp.py` allows for `chrome.exe --version`. The
# failure reads:
#
#   drishti.browser.cdp.BrowserUnavailable: the browser never opened its debugging
#   port: ... --version could not run (TimeoutExpired: ... timed out after 5.0 seconds)
#
# That is the machine starting Chrome slowly under load, not this file and not your
# change. Seen on windows-shard (3) of run 51779482869, while the push run
# 51779460713 on the same commit was green. Re-run it; do not investigate the test.
# Nothing here asserts anything about how fast Chrome starts, so raising that bound
# would only move the flake to a slower day.


@pytest.mark.skipif(not available(), reason="no Chromium on this machine")
def test_a_drafted_skill_produces_a_script_that_really_runs(tmp_path: Path) -> None:
    chrome, page = open_page("about:blank", headless=True)
    try:
        page.navigate(DATA_URL)
        found = inspect(page.elements(), app="Deploys page", source="data:")
    finally:
        page.close()
        chrome.close()

    skill = draft_skill(found, tmp_path / "check-deploys", name="check-deploys", when=["check deploys"])
    data = load_replay(skill)
    assert data is not None
    script = write_script(skill, data)
    assert script.name == SCRIPT_NAME

    done = run_script(script, "--url", DATA_URL, "--set", "search_deploys_value=hello deploys")
    assert done.returncode == 0, done.stderr
    assert "did type into on 'Search deploys'" in done.stdout
    assert "did press on 'Search'" in done.stdout
    # The page echoed what was typed into the result div, so the script's own read
    # shows the job actually happened.
    read = json.loads(done.stdout.strip().splitlines()[-1])["read"]
    assert "hello deploys" in read, read


@pytest.mark.skipif(not available(), reason="no Chromium on this machine")
def test_a_missing_value_stops_the_script_instead_of_typing_something(tmp_path: Path) -> None:
    chrome, page = open_page("about:blank", headless=True)
    try:
        page.navigate(DATA_URL)
        found = inspect(page.elements(), app="Deploys page", source="data:")
    finally:
        page.close()
        chrome.close()
    skill = draft_skill(found, tmp_path / "check-deploys", name="check-deploys", when=["check deploys"])
    script = write_script(skill, load_replay(skill) or {})
    done = run_script(script, "--url", DATA_URL)
    assert done.returncode == 2
    assert "no value for" in done.stderr


@pytest.mark.skipif(not available(), reason="no Chromium on this machine")
def test_an_element_that_is_not_there_stops_the_script_instead_of_clicking_elsewhere(tmp_path: Path) -> None:
    from drishti.skills import load_skill

    folder = tmp_path / "click-a-ghost"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: click-a-ghost\nwhen: click the ghost\nsteps:\n  - press the button named 'Ghost'\n---\n",
        encoding="utf-8",
    )
    skill = load_skill(folder)
    script = write_script(skill, {"steps": [{"do": "press", "target": "Ghost", "gap": ""}]})
    done = run_script(script, "--url", DATA_URL)
    assert done.returncode == 3
    assert "could not find 'Ghost'" in done.stderr
