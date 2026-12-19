"""The panel's nine states: the doc's table and the code's list, held to each other.

`docs/PILL.md` prints a nine-row table of the states a person meets, with the header
word and the voice row for each. Until this file, nothing read that table: the code's
list was seven phases, and two of the doc's rows - **Muted** and **Heard** - existed
only as prose. A table nobody walks is a claim, not a description.

So the table is parsed here and every row is built and rendered: the state has to
exist in `pill.model.STATES`, its header word has to be the one the doc prints, and
`pill.draw.render` has to put pixels on the surface for it. A state the doc names
that nothing can build is the finding this file exists to produce, and the negative
control at the bottom proves the checker says so rather than passing everything.
"""

from __future__ import annotations

import time
from pathlib import Path

from drishti.pill.draw import render
from drishti.pill.model import STATES, MUTED_TEXT, VOICE_PROMPT, PanelState

PILL = Path(__file__).resolve().parents[1] / "docs" / "PILL.md"
HEADING = "## States, in the order the user meets them"


def table_rows(text: str | None = None) -> list[list[str]]:
    """The state table's body rows, cells stripped, from the doc as it is on disk."""
    body = PILL.read_text(encoding="utf-8") if text is None else text
    lines = body.splitlines()
    try:
        start = next(index for index, line in enumerate(lines) if line.strip() == HEADING)
    except StopIteration:  # pragma: no cover - the heading is the anchor this file needs
        raise AssertionError(f"docs/PILL.md no longer has the section {HEADING!r}") from None
    rows: list[list[str]] = []
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if not stripped.startswith("|"):
            if rows:
                break
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if all(set(cell) <= {"-", ":"} and cell for cell in cells):
            continue  # the |---|---| separator
        if cells and cells[0] == "State":
            continue  # the header row
        rows.append(cells)
    return rows


def name_of(cell: str) -> str:
    """The doc's own name for a state: `Ready (hold)` is the state `Ready`."""
    return cell.split(" (", 1)[0].strip()


def by_name(states: tuple[PanelState, ...] = STATES) -> dict[str, PanelState]:
    return {state.name: state for state in states}


def mismatches(rows: list[list[str]], states: tuple[PanelState, ...] = STATES) -> list[str]:
    """Everything that keeps this table from being a description of the code."""
    problems: list[str] = []
    known = by_name(states)
    named = [name_of(row[0]) for row in rows]
    for name in named:
        if name not in known:
            problems.append(f"the doc names {name!r}, and no state in the code builds it")
    for name in known:
        if name not in named:
            problems.append(f"the code builds {name!r}, and the doc's table never names it")
    if [name for name in named if name in known] != [name for name in known if name in named]:
        problems.append(f"the doc's order {named} is not the code's {list(known)}")
    for row in rows:
        name = name_of(row[0])
        if name not in known:
            continue
        if len(row) < 4:
            problems.append(f"{name}: the row does not say what the header and the voice row show")
            continue
        header = row[1].strip("` ")
        said = known[name].model().state_word()
        if said != header:
            problems.append(f"{name}: the doc prints {header!r} in the header and the code says {said!r}")
        if not row[3].strip():
            problems.append(f"{name}: the row gives no reason for the state to exist")
    return problems


# --- the table, walked -------------------------------------------------------


def test_the_doc_has_the_nine_rows_it_claims() -> None:
    rows = table_rows()
    assert len(rows) == 9, [row[0] for row in rows]


def test_the_table_and_the_code_name_the_same_states() -> None:
    problems = mismatches(table_rows())
    assert problems == [], "\n".join(problems)


def test_every_state_the_table_names_renders() -> None:
    """A state is real when the surface can draw it, not when a list mentions it."""
    now = time.monotonic()
    for state in STATES:
        image = render(state.model(now), at=now)
        assert image.getbbox() is not None, f"{state.name}: the surface drew nothing"
        assert image.size[0] > 0 and image.size[1] > 0, f"{state.name}: {image.size}"


def test_muted_is_a_state_and_not_a_flag_nobody_prints() -> None:
    """The doc's second row, as the two things a person reads off it."""
    muted = by_name()["Muted"].model()
    ready = by_name()["Ready"].model()
    assert muted.phase == ready.phase == "hold"
    assert muted.state_word() == ready.state_word() == "Ready"
    assert muted.voice_line() == MUTED_TEXT, muted.voice_line()
    assert ready.voice_line() == VOICE_PROMPT, ready.voice_line()


def test_heard_and_permission_share_a_phase_and_are_told_apart_by_the_question() -> None:
    """The doc's fourth and fifth rows: the same phase, two different states."""
    heard = by_name()["Heard"].model()
    permission = by_name()["Permission"].model()
    assert heard.phase == permission.phase == "confirm"
    assert heard.state_word() == "Heard you"
    assert permission.state_word() == "Waiting for you"
    assert heard.transcript and not heard.question
    assert permission.question and not permission.transcript


# --- the checker can say no --------------------------------------------------


def test_the_checker_catches_a_state_the_code_cannot_build() -> None:
    """The negative control: a row with no state behind it is a finding, not a pass."""
    invented = [*table_rows(), ["Dancing (hold)", "Dancing", "the music", "a state nobody wrote"]]
    problems = mismatches(invented)
    assert any("Dancing" in problem and "no state in the code builds it" in problem for problem in problems), problems


def test_the_checker_catches_a_header_the_code_does_not_say() -> None:
    """And a row whose header word drifted from the code's is a finding too."""
    rows = [list(row) for row in table_rows()]
    rows[0][1] = "Waiting"
    problems = mismatches(rows)
    assert any("the doc prints 'Waiting'" in problem for problem in problems), problems
