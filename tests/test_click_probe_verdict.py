"""The click probe's verdict, and the host it is clicked in.

Two failures were reported with the same words for a night: "0 presses recorded by the
window" was printed for a click the product dropped, and for a click the product refused
by design because the probe lived inside `powershell.exe` - a terminal, which the guard
protects. The product was right both times and the check was wrong once, and nothing in
the report could tell the two apart.

These tests pin the three things that came out of it:

* a refusal, a drop and a landing are three verdicts, not one number;
* the probe's window has an image name of its own that the guard allows, and the control
  names one the guard refuses;
* the count is written by the button's own `Click` callback and nowhere else, so a press
  the window did not receive cannot be counted by us.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))
sys.path.insert(0, str(ROOT / "src"))

import client_screen_check as check  # noqa: E402
from drishti.engine.protected import app_refusal  # noqa: E402

# The exact lines the packaged client wrote on 20 December, from the client-exe run on
# 6f493ce4 (job 156023969805, step 12). Copied, not paraphrased: the regex has to match
# what the product actually prints, not what a test would like it to print.
REFUSED_LOG = """\
click run: client exited with 1
engine: sink returned for 'click 288 213': ok=False detail='Drishti does not act in terminal or shell windows'
engine: loop ended: stopped='step failed' detail='Drishti does not act in terminal or shell windows' steps=['1. click 288 213 [failed] - Drishti does not act in terminal or shell windows'] said=[]
"""

DROPPED_LOG = """\
click run: client exited with 0
engine: sink returned for 'click 288 213': ok=True detail='posted to drishti-click-probe.exe at (288,213)'
"""


def test_the_product_refusal_is_read_from_the_line_the_product_writes() -> None:
    assert check.product_refusal(REFUSED_LOG) == "Drishti does not act in terminal or shell windows"


def test_a_log_without_a_refusal_has_no_refusal() -> None:
    """The absence has to be an absence: a dropped click must not read as a refusal."""
    assert check.product_refusal(DROPPED_LOG) is None


def test_a_refusal_is_not_reported_as_a_dropped_click() -> None:
    verdict, said = check.click_verdict(0, "Drishti does not act in terminal or shell windows")
    assert verdict == "refused", said
    assert "refused" in said and "terminal" in said


def test_a_dropped_click_is_not_reported_as_a_refusal() -> None:
    verdict, said = check.click_verdict(0, None)
    assert verdict == "dropped", said
    assert "never said it refused" in said


def test_a_landed_click_is_its_own_verdict_whatever_the_log_says() -> None:
    """The count wins: the window's own record beats any sentence about it."""
    assert check.click_verdict(1, None)[0] == "landed"
    assert check.click_verdict(1, "Drishti does not act in terminal or shell windows")[0] == "landed"


def test_two_presses_for_two_click_lines_is_a_replay_not_a_pass() -> None:
    """What step 12 did on 20 December: one planned click, two presses, and it passed.

    The scripted planner replays its plan from the first line for every task, and the done
    gate refused a `done` for an unchanged screen, so the click ran twice. Counting "at
    least one press" called that a good run.
    """
    verdict, said = check.click_verdict(2, None, 2)
    assert verdict == "replayed", said
    assert "2" in said and "more than once" in said


def test_two_presses_for_one_click_line_is_a_double_press() -> None:
    verdict, said = check.click_verdict(2, None, 1)
    assert verdict == "doubled", said
    assert "one click line" in said


def test_the_probe_is_hosted_in_a_window_the_guard_allows() -> None:
    """The regression itself: a probe in a protected window can never pass."""
    said = app_refusal(check.PROBE_IMAGE)
    assert said == "", f"the guard refuses the probe's own image name {check.PROBE_IMAGE!r}: {said}"


def test_the_control_targets_a_window_the_guard_refuses() -> None:
    """A control that is not refused proves nothing about telling refusals apart."""
    said = app_refusal(check.REFUSED_TARGET)
    assert said, f"the guard allows {check.REFUSED_TARGET!r}, so the control cannot pass"
    assert check.REFUSED_TARGET != check.PROBE_IMAGE


def test_the_count_is_written_by_the_button_and_nowhere_else() -> None:
    """The witness is the window's own callback, so the count cannot come from us."""
    source = check.CLICK_APP_CS
    assert source.count(".count") == 1, source
    start = source.index("button.Click += delegate")
    handler = source[start : source.index("};", start)]
    assert ".count" in handler, "the count is not written by the button's own Click handler"
    assert "File.WriteAllText" in handler


def test_the_control_window_belongs_to_the_app_the_guard_refuses() -> None:
    """The first control named a terminal and clicked a window that was not one.

    The guard refuses a click in a window of the named app, so the client found no window
    of `powershell.exe`, exited before the sink saw a line, and the check read that as a
    dropped click. The window has to be the terminal's, and it is by construction.
    """
    argv = check._refusal_window_argv(Path("probe.ps1"), Path("state"))
    assert argv[0] == check.REFUSED_TARGET, argv
    assert "-File" in argv and argv[-2].endswith("probe.ps1"), argv
    assert "drishti-refusal-probe" in check.REFUSAL_APP
    assert ".count" in check.REFUSAL_APP and ".rect" in check.REFUSAL_APP


def test_the_refusal_is_read_from_the_brain_because_that_is_where_it_is_written() -> None:
    """The control looked in the client log for a sentence the brain writes.

    On ca993b70 the refusal happened and the control called it a dropped click, because the
    brain wrote `sink returned for 'click 288 213': ok=False detail='Drishti does not act in
    terminal or shell windows'` and the client log held three startup lines and nothing else.
    The guard runs where the line is judged; the client only carries the answer back.
    """
    brain = "engine: sink returned for 'click 288 213': ok=False detail='Drishti does not act in terminal or shell windows'\n"
    assert check.product_refusal(brain) == "Drishti does not act in terminal or shell windows"
    assert check.click_verdict(0, check.product_refusal(brain))[0] == "refused"
