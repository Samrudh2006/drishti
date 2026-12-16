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


def _frame(path: Path, block: tuple[int, int, int, int] | None, colour: tuple[int, int, int]) -> bytes:
    """A 1366x768 JPEG of a desktop, with an optional bright block on it."""
    from io import BytesIO

    from PIL import Image, ImageDraw

    image = Image.new("RGB", (1366, 768), (20, 40, 80))
    if block is not None:
        ImageDraw.Draw(image).rectangle(block, fill=colour)
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def test_the_watermark_is_located_on_the_frame_and_not_assumed(tmp_path: Path) -> None:
    """The runner's watermark is found by looking, so the block is where it really is."""
    shots = load()
    frame = _frame(tmp_path / "a.png", (900, 660, 1300, 700), (250, 250, 250))
    box = shots.watermark_box(frame)
    assert box is not None
    assert 880 <= box[0] <= 900 and 640 <= box[1] <= 660
    assert 1300 <= box[2] <= 1320 and 700 <= box[3] <= 715


def test_the_window_rect_covers_the_watermark_and_still_shows_desktop() -> None:
    """It must reach the corner the text is in, and not become a maximised screen."""
    shots = load()
    box = (980, 655, 1310, 700)
    rect = shots.cover_rect(box, (1366, 768), 720)
    left, top, right, bottom = rect
    assert left < box[0] and top < box[1] and right >= box[2] and bottom >= box[3]
    assert left > 0 and top > 0  # some desktop is still visible
    assert (right, bottom) == (1366, 720)  # and it does reach the corner


def test_a_covered_block_reads_back_as_clean_and_an_uncovered_one_does_not(tmp_path: Path) -> None:
    """The check is the block re-read from the saved frame, not a claim."""
    shots = load()
    box = (980, 655, 1310, 700)
    baseline = _frame(tmp_path / "b.png", box, (250, 250, 250))
    covered = tmp_path / "covered.png"
    covered.write_bytes(_frame(tmp_path / "c.png", (0, 0, 1366, 720), (255, 255, 255)))
    assert "clean" in shots.watermark_gone(baseline, box, covered)

    uncovered = tmp_path / "uncovered.png"
    uncovered.write_bytes(_frame(tmp_path / "d.png", box, (250, 250, 250)))
    assert "still partly visible" in shots.watermark_gone(baseline, box, uncovered)
