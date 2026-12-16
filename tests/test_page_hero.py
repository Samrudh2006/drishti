"""The hero frame's content, checked on any machine.

The capture itself only runs on Windows, but what it is asked to photograph is
data: a plan the engine will show, an instruction that splits into three tasks,
and a pill state built from both. If any of those is not what the frame claims,
the run should fail here rather than produce a picture that says something the
product did not do.

What this cannot check: whether the desktop paints it. That is the run's job and
its report says what it saw.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from drishti.engine import plan as plan_module
from drishti.pill import draw
from drishti.pill.feed import PillFeed
from drishti.pill.theme import PillTheme
from drishti.tasks import split_tasks

ROOT = Path(__file__).resolve().parents[1]


def load() -> ModuleType:
    """The page-shots script, imported without running it."""
    ci_dir = str(ROOT / "scripts" / "ci")
    if ci_dir not in sys.path:
        sys.path.insert(0, ci_dir)
    path = ROOT / "scripts" / "ci" / "windows_page_shots.py"
    spec = importlib.util.spec_from_file_location("windows_page_shots", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_plan_the_pill_shows_is_the_plan_the_engine_would_run() -> None:
    """Every step on the pill is a line the engine can send, and the last typed line is on it."""
    shots = load()
    steps = plan_module.steps(shots.HERO_PLAN)
    assert steps[0] == 'open "Notepad"'
    assert len(steps) == plan_module.MAX_STEPS  # four lines need three line breaks between them
    assert steps[-1] == f'type "{shots.HERO_LINES[-1]}"'
    # The `done` line is the ninth and is cut by the cap, which is why the pill
    # shows a plan of eight steps rather than nine.
    assert len(shots.HERO_PLAN.strip().splitlines()) == plan_module.MAX_STEPS + 1


def test_one_instruction_makes_three_tasks_so_two_wait_behind_the_first() -> None:
    """The queue row has to come from the engine's own split, not from a drawing."""
    shots = load()
    goals = split_tasks(shots.HERO_UTTERANCE)
    assert goals == ["open Notepad", "type the release notes", "save them as notes.txt"]


def test_the_pill_in_the_hero_state_has_room_for_the_plan_and_the_queue() -> None:
    """The state the frame is taken in: eight planned steps, two queued behind them."""
    shots = load()
    theme = PillTheme()
    steps = plan_module.steps(shots.HERO_PLAN)
    goals = split_tasks(shots.HERO_UTTERANCE)
    feed = PillFeed()
    feed.plan_shown(steps)
    feed.queued(goals[1:])
    for line in shots.HERO_PLAN.strip().splitlines()[:3]:
        feed.command(line)
        feed.result(True)

    image = draw.render(feed.model)
    assert image.size == (theme.px_width, theme.plan_height(len(steps), queued=2))
    assert image.size[1] > theme.px_height  # taller than the pill that shows one line
    # Four rows are drawn and the rest are counted, so a long plan never pushes
    # the pill off the bottom of a small desktop.
    assert len(feed.model.steps) > theme.max_steps
    assert feed.model.queue == ["type the release notes", "save them as notes.txt"]


def test_the_desktop_keeps_the_pill_readable_against_the_hero_it_replaces() -> None:
    """The pill must not come out smaller in the hero than the frame it replaces.

    The hero holds a 1555x1080 capture today, shown at 1440 wide: a 0.926 scale, so
    the 420px pill is about 389px on the page. A 1366-wide capture is shown at 1440
    with a 1.054 scale, so the same pill is about 443px - larger, and nearly a one
    to one resample, which is the point of choosing 1366 over a smaller desktop.
    """
    theme = PillTheme()
    today, proposed, shown_at = 1555, 1366, 1440
    pill_today = shown_at * theme.px_width / today
    pill_proposed = shown_at * theme.px_width / proposed
    assert round(pill_today) == 389
    assert round(pill_proposed) == 443
    assert pill_proposed > pill_today
    # A capture narrower than the 1440 the page shows it at is upscaled; keep that
    # gentle enough that the pill's text is not softened by it.
    assert shown_at / proposed < 1.1
    # The plan pill is taller than the frame is used to, and still fits with the
    # margin the placement uses: 72px above the work area's bottom edge.
    plan_height = theme.plan_height(plan_module.MAX_STEPS, queued=2)
    assert plan_height + theme.margin_bottom < 768
