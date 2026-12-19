"""The panel's shape: rows that answer "what is it set to", and three ways out.

opensky's whole floating bar is a list of rows and the upstream app puts its settings inside the
same panel; both learned the same two lessons, and both are held here. A row shows its
current value, so the panel answers the common question without being opened further. And
nothing important is behind a hover: opensky's own bug was that listening started "only if
someone found the switch", which is a control that exists for the person who already knows
where it is.

The third lesson is the exit: x, Esc, and a click anywhere outside all close the panel,
because opensky had to fix people getting stuck inside their own panel.

The page is HTML and JS, so what can be checked without a browser is its structure: the ids
the script reaches for exist, the rows carry the values, the three exits are wired, and no
handler depends on hovering. That is not the same as seeing it render - the runner step is
what opens it - but it is what catches a page that would break on its first click.
"""

from __future__ import annotations

import re

from drishti.client import setup


def ids_in_page() -> set[str]:
    return set(re.findall(r'id="([A-Za-z0-9_-]+)"', setup.PAGE))


def ids_the_script_reaches_for() -> set[str]:
    return set(re.findall(r'\$\("([A-Za-z0-9_-]+)"\)', setup.PAGE))


def test_every_id_the_script_reaches_for_exists_in_the_page() -> None:
    """The cheapest way to ship a page that throws on its first click."""
    missing = ids_the_script_reaches_for() - ids_in_page()
    assert missing == set(), f"the script reaches for ids that are not there: {sorted(missing)}"


def test_the_rows_are_the_three_things_and_each_shows_a_value() -> None:
    for row, value in (
        ("row-model", "modelvalue"),
        ("row-phone", "pairvalue"),
        ("row-hotkey", "hotkeyvalue"),
    ):
        assert f'id="{row}"' in setup.PAGE, row
        assert f'id="{value}"' in setup.PAGE, value
    # Every row says what it is set to before anyone presses it.
    assert 'class="rowvalue"' in setup.PAGE
    assert 'text("modelvalue"' in setup.PAGE
    assert 'text("pairvalue"' in setup.PAGE
    assert 'text("hotkeyvalue"' in setup.PAGE


def test_a_gear_is_on_every_row_and_is_not_the_only_way_in() -> None:
    assert setup.PAGE.count('class="gear"') == 3, "a row is missing its gear"
    # The whole row is the button, so the gear is a signpost and not a hidden control.
    assert 'class="row" id="row-model"' in setup.PAGE
    assert "data-detail=" in setup.PAGE


def test_the_panel_closes_on_the_x_escape_and_a_click_outside() -> None:
    assert 'id="panelclose"' in setup.PAGE
    assert 'event.key === "Escape"' in setup.PAGE
    assert 'addEventListener("mousedown"' in setup.PAGE
    assert "closest(\".card, header, footer\")" in setup.PAGE


def test_no_control_depends_on_hovering() -> None:
    """opensky's bug: a control that only worked if someone found it by hovering."""
    lowered = setup.PAGE.lower()
    assert "onmouseover" not in lowered
    assert ":hover" in lowered, "the hover style is fine; it just must not be the only way"
    # Nothing is hidden until a pointer arrives: every disclosure is a click.
    assert "mouseenter" not in lowered


def test_the_detail_cards_start_hidden_and_are_opened_by_a_row() -> None:
    for card in ("card-model", "card-phone", "card-hotkey", "card-task"):
        assert f'class="card hidden" id="{card}"' in setup.PAGE, card
    assert "openDetail(row.dataset.detail)" in setup.PAGE


def test_the_demo_is_still_the_first_thing_on_the_panel() -> None:
    demo = setup.PAGE.index("Try it now, with the demo")
    assert demo < setup.PAGE.index('id="rows"'), "the rows come before the demo again"


def test_the_two_no_key_needed_cards_say_which_one_is_real() -> None:
    """They sit next to each other and both say "no key needed", so the copy has to carry
    the difference: the practice card is the product doing the thing, the demo is a script
    that says what it would do."""
    page = setup.PAGE
    practice = page.index("Start here: three minutes, no key needed")
    demo = page.index("Try it now, with the demo")
    assert practice < demo, "the real thing comes first"
    assert "This is the real thing" in page[practice:demo], "the practice card does not say it is real"
    assert "scripted, not a real model" in page[demo : demo + 400], "the demo card does not say it is scripted"
