"""What this build can do to a desktop, and what has actually been proved.

A capability list is a promise. The person reading it does not see which verbs
have a test and which have a comment, so a table that lists thirty verbs when
half of them have never moved a pointer is a table that lies - and the lie is
found later, on somebody's machine, by the person who trusted it.

So every row here carries a state and the evidence for it:

* `PROVEN` - an unmodified application on Linux X11 showed the expected result.
* `CREATED` - the GTK test fixture independently observed the expected result.
* `UNPROVEN` - no qualifying proof for this path; an actor-only pass does not
  promote a conditional wait that the client dispatcher refuses.

The desktop conditions, evidence, timing clocks, and known failures are in
`docs/VERBS.md`. These are evidence labels rather than platform promises.

A test that only asserts the call was made is not evidence of any of them: the
call is the same call whether or not anything moved. `tests/test_verbs_on_a_real_window.py`
and `tests/test_verbs_in_mousepad_x11.py` earn the first two states.
`tests/test_verbs_registry.py` keeps the published ledger in sync.

The Windows column is separate on purpose. The verbs are one grammar and two OS
implementations, and a proof on X11 says nothing about SendInput. Nothing in this
environment has an interactive Windows desktop, so every Windows cell says so
rather than inheriting the Linux proof.
"""

from __future__ import annotations

from dataclasses import dataclass

PROVEN = "proven"
CREATED = "created"
UNPROVEN = "unproven"

STATES = (PROVEN, CREATED, UNPROVEN)

# What every Windows cell says. One sentence, repeated rather than shortened to
# "n/a": a cell that reads "n/a" looks like an answer, and this is the absence of one.
NO_WINDOWS_DESKTOP = (
    "unproven: no interactive Windows desktop here, and a passing unit test is not a desktop. "
    "`evals/desktop` runs the shipped client on a runner that has one"
)


@dataclass(frozen=True)
class Capability:
    """One thing the agent can do, and how it is known to work."""

    id: str
    line: str
    state: str
    proof: str = ""
    would_prove: str = ""
    measured_ms: float | None = None
    windows: str = NO_WINDOWS_DESKTOP

    def __post_init__(self) -> None:
        if self.state not in STATES:
            raise ValueError(f"{self.id}: {self.state!r} is not one of {', '.join(STATES)}")
        if self.state == UNPROVEN and not self.would_prove:
            raise ValueError(f"{self.id} is unproven and does not say what would prove it")
        if self.state != UNPROVEN and not self.proof:
            raise ValueError(f"{self.id} claims {self.state} and names no test that proves it")
        if self.state == UNPROVEN and self.proof:
            raise ValueError(f"{self.id} is unproven and names a proof anyway")


CAPABILITIES: tuple[Capability, ...] = (
    # -- the pointer, on a window the test creates -------------------------
    Capability("move", "move X Y", CREATED, proof="test_moving_the_pointer_moves_it", measured_ms=2),
    Capability("click.left", "click X Y", CREATED, proof="test_a_left_click_fires_a_real_buttons_callback", measured_ms=0),
    Capability("click.right", "click X Y right", PROVEN, proof="test_mousepad_right_click_shows_its_context_menu", measured_ms=86),
    Capability("click.repeat", "click X Y x2", PROVEN, proof="test_mousepad_double_selects_one_word", measured_ms=21),
    Capability("double", "double X Y", PROVEN, proof="test_mousepad_double_selects_one_word", measured_ms=21),
    Capability("drag.two-points", "drag X1 Y1 X2 Y2", PROVEN, proof="test_mousepad_drag_selects_text", measured_ms=170),
    Capability("drag.stroke", "drag X1 Y1 X2 Y2 X3 Y3 ...", CREATED, proof="test_a_stroke_visits_every_point_it_was_given", measured_ms=363),
    Capability("scroll.down", "scroll X Y 0 DY", PROVEN, proof="test_mousepad_scroll_down_phrase_moves_view_and_up_moves_it_back", measured_ms=2),
    Capability("scroll.up", "scroll X Y 0 -DY", PROVEN, proof="test_mousepad_scroll_down_phrase_moves_view_and_up_moves_it_back", measured_ms=21),
    Capability("scroll.sideways", "scroll X Y DX 0", CREATED, proof="test_scrolling_sideways_moves_the_horizontal_adjustment"),
    Capability("hold.mouse", "hold mouse, move, release mouse", CREATED, proof="test_holding_the_mouse_button_and_moving_is_a_drag", measured_ms=0),
    # -- the keyboard, on the same window ----------------------------------
    Capability("type.ascii", 'type "text"', CREATED, proof="test_typing_reaches_a_real_entry_and_is_read_back", measured_ms=760),
    Capability("type.shifted", 'type "Text With Capitals"', CREATED, proof="test_a_capital_letter_is_typed_as_a_capital", measured_ms=843),
    Capability("type.non-ascii", 'type "నమస్కారం"', CREATED, proof="test_text_the_layout_cannot_type_arrives_through_the_clipboard", measured_ms=1697),
    Capability("press.key", "press KEY", CREATED, proof="test_a_single_key_press_reaches_the_window", measured_ms=50),
    Capability("press.chord", "press ctrl+a", PROVEN, proof="test_mousepad_hotkey_selects_the_document", measured_ms=51),
    Capability("hold.key", "hold shift, press a, release shift", CREATED, proof="test_holding_a_modifier_changes_the_next_key", measured_ms=0),
    # -- waiting -----------------------------------------------------------
    Capability("wait.ms", "wait MS", CREATED, proof="test_waiting_for_time_to_pass_waits", measured_ms=311),
    Capability("wait.window", 'wait window "title"', UNPROVEN,
               would_prove="send a conditional wait through the client and check it returns only after the fixture maps the window"),
    Capability("wait.text", 'wait text "text"', UNPROVEN,
               would_prove="send the wait through the client and check it returns only after the application sets and displays the text"),
    Capability("wait.enabled", "wait enabled #N", UNPROVEN,
               would_prove="send the wait through the client and confirm the numbered control is initially disabled and returns only after the toolkit enables it"),
    # -- a real app and the off-screen commands ----------------------------
    Capability("open", 'open "app"', PROVEN, proof="test_opening_a_real_application_finds_its_window", measured_ms=552),
    Capability("run", 'run "command"', UNPROVEN,
               would_prove="exercise the client command route and independently show its effect in an application, not just its returned stdout"),
    Capability("read", 'read "path"', UNPROVEN,
               would_prove="read independently seeded file contents through the client and check the exact returned text in its visible transcript"),
    Capability("write", 'write "path" "text"', UNPROVEN,
               would_prove="write through the client and open the resulting file independently in an editor to verify its exact contents"),
    Capability("clipboard.write", 'clipboard write "text"', PROVEN, proof="test_mousepad_clipboard_round_trip", measured_ms=6),
    Capability("clipboard.read", "clipboard read", PROVEN, proof="test_mousepad_clipboard_round_trip", measured_ms=3),
    # -- listed, and nothing has shown it ----------------------------------
    Capability(
        "press.element",
        "press #N",
        UNPROVEN,
        would_prove=(
            "drive the client's element lane with a live actor and a real window's table, send "
            "`press #N`, and assert that control's own callback fired"
        ),
    ),
    Capability(
        "type.element",
        'type #N "text"',
        UNPROVEN,
        would_prove=(
            "the same lane, with `type #N`: assert the control the table numbered now holds the text"
        ),
    ),
    Capability(
        "focus.element",
        "focus #N",
        UNPROVEN,
        would_prove=(
            "the same lane, with `focus #N`: assert the accessibility bus reports that control as focused"
        ),
    ),
    Capability(
        "ink",
        "ink box / circle / arrow / line / pen / clear",
        UNPROVEN,
        would_prove=(
            "a drawing layer over a real window: draw a shape and assert its pixels are where the line named"
        ),
    ),
    Capability(
        "inspect",
        "inspect X Y W H",
        UNPROVEN,
        would_prove=(
            "one captured frame driven through the client's inspect lane, asserting the crop's size and pixels are the region named"
        ),
    ),
    Capability(
        "copy",
        "copy X Y W H",
        UNPROVEN,
        would_prove=(
            "the same, for `copy`: the picture it saves is the region that was asked for, read back from the file"
        ),
    ),
    Capability(
        "sheet",
        'sheet append "URL" "A2" "row"',
        UNPROVEN,
        would_prove="append a row to a real Google Sheet with a real token, and assert the cell shows it",
    ),
    Capability(
        "doc",
        'doc append "URL" "text"',
        UNPROVEN,
        would_prove="append to a real Google Doc with a real token, and assert the end of the document holds it",
    ),
)

# Lines the model writes that change nothing on the machine, and why. They are
# named here so that a verb cannot be left out of the table by being left out of
# this tuple: `tests/test_verbs_registry.py` fails on any verb in neither place.
NO_MACHINE_EFFECT: dict[str, str] = {
    "say": "spoken to the person, not posted to the screen",
    "done": "ends the task and writes the closing line",
    "note": "a remark for the trace",
    "task": "adds, activates or completes an item in the task list",
    "point": "Guide mode: shows a place on our own overlay and presses nothing",
}


def render() -> str:
    """The table, as the person reading a capability list should see it.

    Machine-readable summary of the same evidence classes as `docs/VERBS.md`.
    """
    lines = [
        f"{len(CAPABILITIES)} rows: " + ", ".join(f"{count} {state}" for state, count in counts().items()),
        "",
        "| verb | line | Linux X11 state | what proves it | measured | Windows state |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in CAPABILITIES:
        what = row.proof if row.state != UNPROVEN else row.would_prove
        measured = f"{row.measured_ms:.0f} ms" if row.measured_ms is not None else "-"
        lines.append(f"| `{row.id}` | `{row.line}` | {row.state} | {what} | {measured} | {row.windows} |")
    return "\n".join(lines)


def by_id() -> dict[str, Capability]:
    return {row.id: row for row in CAPABILITIES}


def counts() -> dict[str, int]:
    """How many rows are in each state: the sentence a capability list owes."""
    return {state: sum(1 for row in CAPABILITIES if row.state == state) for state in STATES}


def unproven() -> list[Capability]:
    return [row for row in CAPABILITIES if row.state == UNPROVEN]
