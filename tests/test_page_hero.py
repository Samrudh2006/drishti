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
    the 420px pill is about 389px on the page. A 1440-wide capture is shown at 1440
    with no resampling at all, so the same pill is 420px - larger, and sharp,
    because not one pixel of the capture is stretched. The frame is 16:10, the shape
    of the laptop panel the photo goes into.
    """
    theme = PillTheme()
    today, proposed, shown_at = 1555, 1440, 1440
    pill_today = shown_at * theme.px_width / today
    pill_proposed = shown_at * theme.px_width / proposed
    assert round(pill_today) == 389
    assert round(pill_proposed) == 420
    assert pill_proposed > pill_today
    assert shown_at / proposed == 1.0  # one to one: nothing is resampled
    assert proposed / 900 == 1.6  # 16:10
    # The panel is taller than the waiting one, and still fits on a 900-tall
    # desktop below its top margin, which is where it now sits.
    plan_height = theme.plan_height(plan_module.MAX_STEPS, queued=2)
    assert plan_height + theme.margin_top < 900
    assert plan_height < 900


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


def test_the_explorer_rect_covers_the_watermark_and_still_shows_desktop() -> None:
    """The window that hides the block reaches the corner, and is still a window."""
    shots = load()
    box = (980, 655, 1310, 700)
    rect = shots.explorer_rect(box, (1366, 768), 720)
    left, top, right, bottom = rect
    assert left < box[0] and top < box[1] and right >= box[2] and bottom >= box[3]
    assert left > 0 and top > 0  # some desktop is still visible
    # Down to the bottom of the screen, not the work area: the runner's watermark
    # block runs past the taskbar's top edge, and a window that stopped there left
    # 32px of it showing across the bottom of the frame.
    assert (right, bottom) == (1366, 768)
    assert bottom >= 720 and bottom >= box[3]
    # A window with a shape, not a strip along the bottom edge: it starts high
    # enough to hold a folder view, and no further right than half the desktop.
    assert top <= box[1] - 40  # it starts above the block, not on top of it
    assert right - left >= 1366 // 4  # a window with room in it, not a sliver
    assert bottom - top >= 768 // 4


def test_the_composition_leaves_notepad_the_upper_left_and_the_corner_to_explorer() -> None:
    """The two windows do not overlap, and Notepad is where a person would put it."""
    shots = load()
    box = (980, 655, 1310, 700)
    screen = (1600, 900)
    rect = shots.explorer_rect(box, screen, 860)
    # Notepad is placed at (40, 40) and may be narrowed to fit: the widest it is
    # allowed to be is the Explorer window's left edge less its own margin.
    assert rect[0] - 24 - 40 >= 360
    assert rect[1] > 40 + 240  # there is room for a real Notepad above it


def test_the_explorer_rect_keeps_clear_of_the_pill() -> None:
    """The window that hides the watermark must not clip the product's own panel.

    On run 124's frame the pill ran from 590 to 1010 on a 1600 desktop and the
    Explorer window started at 992, so the picture cut the "+4 more" line off the
    pill's right end.
    """
    shots = load()
    box = (1414, 813, 1593, 892)
    screen = (1600, 900)
    rect = shots.explorer_rect(box, screen, 860, pill_width=420)
    pill_right = (screen[0] + 420) // 2
    assert rect[0] > pill_right, rect
    assert rect[0] < box[0] and rect[1] < box[1]
    assert rect[2] >= box[2] and rect[3] >= box[3]


def test_the_hero_summary_cannot_crash_on_a_frame_that_did_not_produce_a_key() -> None:
    """A missing key is a sentence, not a KeyError after the frames are taken.

    Run 124 died at the summary line on hero_run["watermark"]["clean"], after every
    frame had been captured and before report.md was written, so the run was red and
    the report that would have explained it did not exist.
    """
    shots = load()

    class Feed:
        def running_step(self) -> str:
            return ""

        def ticked(self) -> list[str]:
            return []

    run = {"typed": True, "plans": [["open Notepad"]], "queue": ["a", "b"], "states": [], "window_text": "x"}
    problems = shots.hero_problems(run, Feed())
    assert problems, "a frame with no watermark entry has to be reported, not crash"
    assert any("could not be judged" in line for line in problems), problems


def _desktop_with_watermark(path: Path, desktop: tuple[int, int, int], text: bool) -> bytes:
    """A desktop of one colour, with the runner's watermark as thin bright lines."""
    from io import BytesIO

    from PIL import Image, ImageDraw

    image = Image.new("RGB", (1366, 768), desktop)
    if text:
        draw = ImageDraw.Draw(image)
        for row in range(660, 700, 8):
            draw.line([(980, row), (1310, row)], fill=(250, 250, 250), width=2)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_the_watermark_check_reads_the_letters_not_the_desktop_colour(tmp_path: Path) -> None:
    """A desktop that changed colour is not a covered watermark.

    The frame this check was written for had "Test Mode / Windows Server 2022"
    legible in the corner, and the old check passed anyway because every pixel in
    the block had changed when the desktop colour moved from (38,40,44) to
    (50,52,56). The letters are what has to be gone, so the letters are compared.
    """
    shots = load()
    box = (960, 650, 1330, 710)
    baseline = _desktop_with_watermark(tmp_path / "baseline.png", (38, 40, 44), text=True)
    covered = {"ok": True, "note": "on screen at (900, 600)-(1366, 768), over the block"}

    shifted = tmp_path / "shifted.png"
    shifted.write_bytes(_desktop_with_watermark(tmp_path / "s.png", (50, 52, 56), text=True))
    verdict = shots.watermark_check(baseline, box, shifted, covered)
    assert verdict["clean"] is False
    assert "still legible" in verdict["verdict"]

    clean = tmp_path / "clean.png"
    clean.write_bytes(_desktop_with_watermark(tmp_path / "c.png", (38, 40, 44), text=False))
    verdict = shots.watermark_check(baseline, box, clean, covered)
    assert verdict["clean"] is True, verdict["verdict"]


def test_a_dark_window_on_a_dark_desktop_is_still_a_window(tmp_path: Path) -> None:
    """Run 126's frame: a dark Explorer window over a dark desktop is covered.

    The colour test called that frame 80% covered and failed it. Whether a window
    is in front of the block is a fact Windows can be asked for, and this is the
    frame that proves a proxy for it cannot answer.
    """
    shots = load()
    box = (960, 650, 1330, 710)
    baseline = _desktop_with_watermark(tmp_path / "baseline.png", (38, 40, 44), text=True)
    dark_window = tmp_path / "dark.png"
    dark_window.write_bytes(_desktop_with_watermark(tmp_path / "d.png", (40, 41, 46), text=False))
    verdict = shots.watermark_check(
        baseline, box, dark_window, {"ok": True, "note": "on screen at (992, 522)-(1600, 900), over the block"}
    )
    assert verdict["clean"] is True, verdict["verdict"]


def test_no_window_in_front_of_the_block_is_not_clean(tmp_path: Path) -> None:
    """The letters are gone and there is no window: that is still not covered."""
    shots = load()
    box = (960, 650, 1330, 710)
    baseline = _desktop_with_watermark(tmp_path / "baseline.png", (38, 40, 44), text=True)
    plain = tmp_path / "plain.png"
    plain.write_bytes(_desktop_with_watermark(tmp_path / "p.png", (38, 40, 44), text=False))
    verdict = shots.watermark_check(baseline, box, plain, {"ok": False, "note": "the window no longer exists"})
    assert verdict["clean"] is False
    assert "no window is in front of the block" in verdict["verdict"]


def test_the_icons_are_judged_from_the_frame_and_not_the_registry(tmp_path: Path) -> None:
    """A left column full of launchers is a frame that advertises the runner."""
    from io import BytesIO

    from PIL import Image, ImageDraw

    shots = load()
    clear = Image.new("RGB", (1600, 900), (40, 41, 46))
    buffer = BytesIO()
    clear.save(buffer, format="PNG")
    assert "hidden" in shots.icons_hidden(buffer.getvalue(), (1600, 900))

    busy = Image.new("RGB", (1600, 900), (40, 41, 46))
    draw = ImageDraw.Draw(busy)
    for row in range(20, 700, 90):
        draw.rectangle((4, row, 34, row + 40), fill=(200, 90, 60))
    buffer = BytesIO()
    busy.save(buffer, format="PNG")
    assert "still on the desktop" in shots.icons_hidden(buffer.getvalue(), (1600, 900))
