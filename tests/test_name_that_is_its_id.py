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
    a captionless one by the strings alone, so it is treated the same way, and that would
    soften the gate for a "Delete" with AutomationId "Delete" if the id were dropped with
    it. It is not: the reader stops saying the id, the row keeps carrying it, and
    `element_names` still reads it for the risk words. The next test holds that half.
    """
    assert without_its_own_id("Save", "Save") == ""


def test_the_gate_still_reads_the_id_for_risk_even_though_the_reader_will_not_say_it() -> None:
    """The id is evidence for the machine and never a word spoken to the person.

    A control with no caption whose AutomationId is "Delete" is unnamed - the reader
    returns no name for it - and must still be as dangerous as a button captioned
    "Delete". The id travels on the row as `eid`, so the gate's name list reads it even
    though no sentence a person reads will contain it.
    """
    from drishti.engine.commands import element_names
    from drishti.engine.tiers import IRREVERSIBLE, of
    from drishti.engine.commands import Command

    row = {"role": "AXButton", "title": "", "eid": "Delete"}
    assert without_its_own_id("Delete", "Delete") == ""
    assert "Delete" in element_names(row), element_names(row)

    cmd = Command(verb="el_press", args={"element": row}, raw="press it")
    tier, why = of(cmd, targets=[row], platform="windows")
    assert tier == IRREVERSIBLE, (tier, why)


def test_an_empty_name_stays_empty_and_an_empty_id_changes_nothing() -> None:
    assert without_its_own_id("", "2001") == ""
    assert without_its_own_id("2001", "") == "2001"


def test_spacing_around_the_same_string_is_still_the_same_string() -> None:
    assert without_its_own_id(" 2001 ", "2001") == ""


def test_the_reader_drops_it_at_the_call_site_not_only_in_the_helper() -> None:
    """The helper being right is not the reader being right.

    This exists because the first version of this change shipped the helper and the import
    and never called it: the change was inert, the unit tests on the helper passed, and only
    a lint rule caught it. So the reader is called here, on a stub control, on any platform.
    """
    from drishti.structure.uia_win import UiaReader

    class Stub:
        ControlTypeName = "ButtonControl"
        AutomationId = "2001"
        Name = "2001"
        IsEnabled = True
        IsOffscreen = False
        IsPassword = False

        def GetCurrentPattern(self, *args: object) -> None:
            return None

    reader = UiaReader(auto=None, cache=False)
    element = reader._element(Stub(), 1)
    assert element is not None
    assert element.name == "", f"the reader passed the control's own id on as its name: {element.name!r}"
    assert element.eid == "2001", "the id must stay on the element, where the gate reads it"

    class Captioned(Stub):
        AutomationId = "button2001"
        Name = "2001"

    said = reader._element(Captioned(), 1)
    assert said is not None and said.name == "2001", "a real caption that differs from the id must survive"
