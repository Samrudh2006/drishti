"""A name that is only the control's own id is not a name.

Windows hands back a captionless Win32 control with its control id as its Name, and for a
standard control that id is also its AutomationId: the same string twice, once as the thing
to say and once as the thing it is. Passing it on is worse than passing nothing - "the button
2001" sounds like information a person could check, and there is none in it - so the reader
drops it and counts the control as unnamed.

The rule is identical, not merely numeric, and both halves of that are here: a control
genuinely captioned "2001" keeps its caption when its id is something else, and a caption
that happens to equal its own id is dropped however ordinary the word looks.
"""

from __future__ import annotations

from drishti.structure.elements import without_its_own_id


def test_a_control_id_read_back_as_a_name_is_no_name() -> None:
    assert without_its_own_id("2001", "2001") == ""


def test_a_caption_of_digits_that_differs_from_the_id_is_kept() -> None:
    assert without_its_own_id("2001", "button2001") == "2001"


def test_an_ordinary_caption_is_kept() -> None:
    assert without_its_own_id("Save", "buttonSave") == "Save"


def test_an_ordinary_caption_that_equals_its_own_id_is_dropped_too() -> None:
    """Identical is identical: the rule does not stop at digits.

    A control captioned "Save" whose AutomationId is also "Save" is indistinguishable from
    a captionless one by the strings alone, so it is treated the same way. That is the
    price of the rule and it is written down here rather than discovered later.
    """
    assert without_its_own_id("Save", "Save") == ""


def test_an_empty_name_stays_empty_and_an_empty_id_changes_nothing() -> None:
    assert without_its_own_id("", "2001") == ""
    assert without_its_own_id("2001", "") == "2001"


def test_spacing_around_the_same_string_is_still_the_same_string() -> None:
    assert without_its_own_id(" 2001 ", "2001") == ""
