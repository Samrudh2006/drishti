"""A Hindi speaker's commands, measured before any of this was written.

Hindi is the second language he asked for and it had the same defect as Telugu: no Hindi
imperatives in the module, so a Hindi-script command reached the lists (after the
tokenizer commit) and matched nothing in them.

Hindi marks a command with the verb's ending, like Telugu - करो familiar, कीजिए polite -
and marks a prohibition with a particle before the verb (मत करो, "don't do"), which is the
one place the two languages differ in shape. Both are pinned here.
"""

from __future__ import annotations

import pytest

from drishti import intent

SCRIPT_COMMANDS = (
    "स्क्रीनशॉट लो",  # take a screenshot
    "फ़ाइल भेजो",  # send the file
    "यह पेज खोलो",  # open this page
    "नाम बदलो",  # change the name
    "एंटर दबाओ",  # press enter
    "शुरू करो",  # start it
    "साफ़ करो",  # clear it
)

POLITE = (
    "स्क्रीनशॉट लीजिए",
    "फ़ाइल भेजिए",
    "यह पेज खोलिए",
    "नाम बदलिए",
    "शुरू कीजिए",
)

NEGATIVE = (
    "मत करो",  # don't do it
    "यह पेज मत खोलो",  # don't open this page
    "फ़ाइल मत भेजो",  # don't send the file
    "स्क्रीनशॉट मत लो",  # don't take a screenshot
)


@pytest.mark.parametrize("said", SCRIPT_COMMANDS)
def test_a_hindi_script_command_is_an_instruction(said: str) -> None:
    got = intent.classify(said)
    assert got.kind == "instruction", got.line()
    assert got.confidence >= 0.85, got.line()


@pytest.mark.parametrize("said", POLITE)
def test_the_polite_hindi_form_is_the_same_instruction(said: str) -> None:
    got = intent.classify(said)
    assert got.kind == "instruction", got.line()
    assert got.confidence >= 0.85, got.line()


@pytest.mark.parametrize("said", NEGATIVE)
def test_a_hindi_prohibition_never_acts(said: str) -> None:
    """मत before the verb is Hindi's prohibition, and it wins over the imperative."""
    got = intent.classify(said)
    assert not got.actionable, got.line()
    assert got.kind != "uncertain", got.line()


def test_the_romanised_hindi_forms_keep_working() -> None:
    for said in ("file bhejo", "page kholo", "enter dabao", "shuru karo", "naam badlo"):
        got = intent.classify(said)
        assert got.kind == "instruction", f"{said}: {got.line()}"
