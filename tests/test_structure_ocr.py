"""The frame read as text: boxes, runs, and the floors that stop a confident wrong click.

The reader is offline and its output is untrusted, so the tests are about what it is
allowed to offer: a word with a real box and a confidence worth acting on, a run that
is one thing on screen rather than a line of prose, and a missing binary that is a
sentence naming the install command instead of an empty screen.

The tests that need tesseract are skipped without it; everything else runs anywhere,
because the parsing and the geometry are pure.
"""

from __future__ import annotations

import io
import sys
from typing import Any

import pytest

from drishti.structure import ocr
from drishti.structure.elements import Rect

HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"


def row(
    text: str,
    left: int,
    top: int,
    width: int = 40,
    height: int = 14,
    *,
    conf: float = 96.0,
    block: int = 1,
    par: int = 1,
    line: int = 1,
    index: int = 1,
    level: int = 5,
) -> str:
    return "\t".join(
        str(value) for value in (level, 1, block, par, line, index, left, top, width, height, conf, text)
    )


def tsv(*rows: str) -> str:
    return "\n".join((HEADER, *rows)) + "\n"


def picture() -> bytes:
    """A small PNG with two labels and one sentence, drawn at known boxes."""
    from PIL import Image, ImageDraw

    from tests._fonts import ui_font

    image = Image.new("RGB", (640, 240), (250, 250, 252))
    draw = ImageDraw.Draw(image)
    font = ui_font(20)
    draw.rectangle([20, 20, 140, 60], outline=(120, 120, 130), width=2)
    draw.text((30, 28), "Save", font=font, fill=(20, 20, 25))
    draw.rectangle([170, 20, 300, 60], outline=(120, 120, 130), width=2)
    draw.text((180, 28), "Cancel", font=font, fill=(20, 20, 25))
    draw.text((20, 120), "The Delete key removes the selection.", font=font, fill=(20, 20, 25))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


# -- parsing ----------------------------------------------------------------


def test_a_word_row_carries_its_box_and_confidence() -> None:
    words = ocr.read_tsv(tsv(row("Save", 79, 53, 42, 13, conf=96)))

    assert [(word.text, word.box, word.conf) for word in words] == [("Save", (79, 53, 42, 13), 96.0)]


def test_the_containers_around_a_word_are_not_words() -> None:
    """Tesseract writes a row per page, block, paragraph and line as well as per word.

    Reading those as words is how a table fills with empty boxes at 0,0 - the reader
    would be reporting the page as a label.
    """
    text = tsv(row("", 0, 0, 640, 240, conf=-1, level=1), row("", 0, 0, 640, 240, conf=-1, level=4), row("Save", 79, 53))

    assert [word.text for word in ocr.read_tsv(text)] == ["Save"]


def test_a_line_keeps_its_words_in_reading_order() -> None:
    text = tsv(
        row("file", 133, 122, 27, 14, index=2),
        row("Open", 80, 123, 46, 17, index=1),
    )

    runs = ocr.runs(ocr.read_tsv(text))

    assert [run.text for run in runs] == ["Open file"]


def test_a_word_read_without_confidence_is_not_offered() -> None:
    """A word the reader is guessing at is the one that gets the wrong button pressed."""
    text = tsv(row("Save", 79, 53, conf=96), row("Deiete", 352, 52, conf=41))

    assert [run.text for run in ocr.runs(ocr.read_tsv(text))] == ["Save"]


def test_a_word_too_short_to_have_been_read_is_not_offered() -> None:
    """At half scale the reader returned 5-9 px words and 28 px merged lines."""
    text = tsv(row("Save", 79, 53, height=5), row("Cancel", 211, 52, height=14))

    assert [run.text for run in ocr.runs(ocr.read_tsv(text))] == ["Cancel"]


# -- runs: what a person would call one thing ---------------------------------


def test_two_labels_drawn_apart_are_two_runs() -> None:
    """A toolbar's items share a baseline; each is its own target with its own box."""
    text = tsv(
        row("File", 31, 33, 25, 12, index=1),
        row("Edit", 88, 33, 30, 12, index=2),
        row("View", 148, 33, 37, 12, index=3),
    )

    runs = ocr.runs(ocr.read_tsv(text))

    assert [run.text for run in runs] == ["File", "Edit", "View"]
    assert runs[1].box[0] == 88


def test_a_phrase_stays_one_run() -> None:
    text = tsv(row("Open", 80, 122, 46, 17, index=1), row("file", 133, 122, 27, 14, index=2))

    runs = ocr.runs(ocr.read_tsv(text))

    assert len(runs) == 1
    assert runs[0].box == (80, 122, 80, 17)


def test_a_sentence_stays_one_run() -> None:
    """Prose is one row on purpose: the sentence is what tells a heading from a button."""
    text = tsv(
        row("The", 40, 232, 23, 11, index=1),
        row("Delete", 69, 232, 41, 11, index=2),
        row("key", 116, 232, 21, 14, index=3),
        row("removes", 143, 236, 54, 7, index=4),
    )

    runs = ocr.runs(ocr.read_tsv(text))

    assert [run.text for run in runs] == ["The Delete key removes"]


def test_a_run_can_name_the_word_inside_it() -> None:
    text = tsv(row("Open", 80, 122, 46, 17, index=1), row("file", 133, 122, 27, 14, index=2))

    run = ocr.runs(ocr.read_tsv(text))[0]

    assert run.word("file") is not None
    assert run.word("file").box == (133, 122, 27, 14)
    assert run.word("missing") is None


def test_a_word_said_twice_in_one_run_is_a_question_not_a_choice() -> None:
    text = tsv(row("Save", 10, 10, index=1), row("Save", 60, 10, index=2))

    run = ocr.runs(ocr.read_tsv(text))[0]

    assert run.word("Save") is None


# -- the rows the table gets ------------------------------------------------


def test_a_run_becomes_a_text_row_that_can_be_pressed() -> None:
    """Role `text` with the click action on the row itself, never in the role table.

    A tree's static label is a `text` row too, and it must stay unpressed; only a row a
    picture produced may be pressed as text.
    """
    runs = ocr.runs(ocr.read_tsv(tsv(row("Save", 79, 53, 42, 13))))

    rows = ocr.elements_from(runs)

    assert [(element.role, element.name, element.eid, element.rect) for element in rows] == [
        ("text", "Save", "ocr:r1", Rect(79, 53, 42, 13))
    ]
    assert rows[0].actions == frozenset({"click"})
    assert rows[0].supported() == frozenset({"click"})


def test_a_box_is_converted_from_the_frame_to_the_screen() -> None:
    """A 1920 screen captured at 640 is three screen pixels per frame pixel."""
    frame = type("Frame", (), {"width": 640, "height": 360, "meta": {}})()
    display = type("Display", (), {"width_pt": 1920, "height_pt": 1080})()
    runs = ocr.runs(ocr.read_tsv(tsv(row("Save", 79, 53, 42, 13))))

    rows = ocr.elements_from(runs, frame=frame, display=display)

    assert rows[0].rect == Rect(237, 159, 126, 39)


def test_a_long_line_is_capped_to_a_name_a_person_could_say() -> None:
    runs = ocr.runs(ocr.read_tsv(tsv(row("word " * 40, 10, 10, width=300))))

    rows = ocr.elements_from(runs)

    assert len(rows[0].name) == ocr.MAX_NAME


def test_the_log_line_counts_what_was_read() -> None:
    runs = ocr.runs(ocr.read_tsv(tsv(row("Open", 10, 10, index=1), row("file", 60, 10, index=2))))

    assert ocr.summarise(runs) == "1 run of text (2 words)"


def test_a_frame_whose_text_is_too_small_is_read_again_enlarged() -> None:
    small = ocr.read_tsv(tsv(row("Save", 10, 10, 12, 5)))
    large = ocr.read_tsv(tsv(row("Save", 20, 20, 24, 10)))

    assert ocr.needs_upscale(ocr.runs(small), small) is True
    assert ocr.needs_upscale(ocr.runs(large), large) is False


def test_a_frame_whose_text_was_all_thrown_away_is_not_a_blank_frame() -> None:
    """Every word below the floor is a frame that must be read again, not an empty one."""
    words = ocr.read_tsv(tsv(row("Save", 10, 10, 12, 4), row("Cancel", 60, 10, 20, 4)))

    assert ocr.runs(words) == []
    assert ocr.needs_upscale(ocr.runs(words), words) is True


def test_a_blank_frame_is_not_read_twice() -> None:
    assert ocr.needs_upscale([], []) is False


# -- a reader that is not there ---------------------------------------------


@pytest.mark.parametrize(
    "platform, command",
    [
        ("win32", "winget install --id UB-Mannheim.TesseractOCR"),
        ("linux", "sudo apt install tesseract-ocr"),
        ("darwin", "brew install tesseract"),
    ],
)
def test_no_binary_is_a_sentence_with_the_command_that_installs_it(
    monkeypatch: pytest.MonkeyPatch, platform: str, command: str
) -> None:
    """The sentence names the command for the desktop it is read on, not for one of the three.

    The platform is set here rather than read off the host, so every runner proves all three
    sentences: the version of this test that asserted one hard-coded command was red on the
    Windows runner while the sentence there was right, and an assertion against the host's
    own command could not have seen that from Linux, which is where it was written.

    The command is written out here rather than taken from `install_command()`, which is the
    function the sentence is built with: asking the product what to expect cannot tell a
    product that answers "linux" on every desktop from one that answers correctly.
    """
    monkeypatch.setattr(ocr, "binary", lambda: None)
    monkeypatch.setattr(sys, "platform", platform)

    with pytest.raises(ocr.OcrUnavailable) as raised:
        ocr.words_in(b"not a picture")

    assert "tesseract" in raised.value.sentence
    assert command in raised.value.sentence


@pytest.mark.parametrize(
    "platform, command",
    [("win32", "winget"), ("linux", "apt install tesseract-ocr"), ("darwin", "brew install tesseract")],
)
def test_each_platform_gets_its_own_install_command(platform: str, command: str) -> None:
    assert command in ocr.install_command(platform)


def test_a_language_pack_that_is_missing_names_the_pack(monkeypatch: pytest.MonkeyPatch) -> None:
    """A frame of Telugu read with the English pack is not a frame with no text in it."""
    class Done:
        returncode = 1
        stdout = b""
        stderr = b"Error opening data file ./tel.traineddata\nFailed loading language 'tel'\n"

    monkeypatch.setattr(ocr, "binary", lambda: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr.subprocess, "run", lambda *a, **k: Done())

    with pytest.raises(ocr.OcrUnavailable) as raised:
        ocr.words_in(b"image", lang="tel")

    assert "tel" in raised.value.sentence
    assert "language pack" in raised.value.sentence


# -- against the real binary -------------------------------------------------


@pytest.mark.skipif(not ocr.available(), reason="tesseract is not installed here")
def test_a_blank_frame_is_a_sentence_and_no_rows() -> None:
    """A frame with nothing on it is not a screen with nothing to say: it is unread."""
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (400, 200), (250, 250, 252)).save(buffer, format="PNG")

    with pytest.raises(ocr.OcrUnavailable) as raised:
        ocr.read_frame(buffer.getvalue())

    assert raised.value.sentence == ocr.unreadable_sentence()


def test_a_frame_the_reader_is_unsure_of_is_not_offered_in_fragments(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Telugu measurement, without needing the font: ten words, median 41.

    One merged fragment cleared the per-word floor and would have become a pressable row.
    The median is what says the frame as a whole was not read.
    """
    words = [ocr.Word(text=text, left=10 * i, top=10, width=20, height=14, conf=conf, block=1, par=1, line=i)
             for i, (text, conf) in enumerate([("aa", 35), ("don", 47), ("lola)", 5), ("o", 0), ("BS", 55),
                                              ("&", 89), ("DS", 67), ("G08", 36), ("BSG", 47), ("Adana", 6)])]
    monkeypatch.setattr(ocr, "words_in", lambda *a, **k: words)

    with pytest.raises(ocr.OcrUnavailable) as raised:
        ocr.read_frame(b"pretend")

    assert raised.value.sentence == ocr.unreadable_sentence()
    assert ocr.median_confidence(words) < ocr.MIN_MEDIAN_CONF


def test_a_frame_the_reader_is_sure_of_in_part_keeps_that_part(monkeypatch: pytest.MonkeyPatch) -> None:
    """A screen with English on it and one line it cannot read keeps the English."""
    words = [
        ocr.Word(text="Save", left=10, top=10, width=40, height=14, conf=96, block=1, par=1, line=1),
        ocr.Word(text="Cancel", left=100, top=10, width=50, height=14, conf=95, block=2, par=1, line=1),
        ocr.Word(text="Open", left=200, top=10, width=40, height=14, conf=90, block=3, par=1, line=1),
        ocr.Word(text="aa", left=10, top=60, width=20, height=14, conf=12, block=4, par=1, line=1),
        ocr.Word(text="don", left=60, top=60, width=30, height=14, conf=20, block=4, par=1, line=2),
    ]
    monkeypatch.setattr(ocr, "words_in", lambda *a, **k: words)

    rows = ocr.read_frame(b"pretend")

    assert [row.name for row in rows] == ["Save", "Cancel", "Open"]


def test_nothing_read_and_nothing_recognised_are_one_sentence(monkeypatch: pytest.MonkeyPatch) -> None:
    """A person gets one answer, because from their side it is one problem."""
    monkeypatch.setattr(ocr, "words_in", lambda *a, **k: [])
    with pytest.raises(ocr.OcrUnavailable) as nothing:
        ocr.read_frame(b"pretend")
    monkeypatch.setattr(
        ocr, "words_in",
        lambda *a, **k: [ocr.Word(text="aa", left=1, top=1, width=9, height=9, conf=9, block=1, par=1, line=1)],
    )
    with pytest.raises(ocr.OcrUnavailable) as rubbish:
        ocr.read_frame(b"pretend")

    assert nothing.value.sentence == rubbish.value.sentence


@pytest.mark.skipif(not ocr.available(), reason="tesseract is not installed here")
def test_a_telugu_screen_read_with_the_english_pack_is_an_honest_miss() -> None:
    """The measured case: 10 words, median 41, one junk fragment - and now no rows at all."""
    from PIL import Image, ImageDraw, ImageFont

    font_path = "/usr/share/fonts/truetype/noto/NotoSansTelugu-CondensedThin.ttf"
    try:
        font = ImageFont.truetype(font_path, 26)
    except OSError:
        pytest.skip("no Telugu font on this machine")
    image = Image.new("RGB", (900, 320), (250, 250, 252))
    draw = ImageDraw.Draw(image)
    draw.rectangle([40, 40, 260, 100], outline=(150, 150, 160), width=2)
    draw.text((60, 55), "\u0c38\u0c47\u0c35\u0c4d \u0c1a\u0c47\u0c2f\u0c3f", font=font, fill=(20, 20, 25))
    draw.text((40, 160), "\u0c21\u0c4d\u0c30\u0c48\u0c35\u0c4d \u0c32\u0c4b \u0c2b\u0c48\u0c32\u0c4d \u0c09\u0c02\u0c26\u0c3f", font=font, fill=(20, 20, 25))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    with pytest.raises(ocr.OcrUnavailable) as raised:
        ocr.read_frame(buffer.getvalue())

    assert "language pack" in raised.value.sentence
    assert "DRISHTI_OCR_LANG" in raised.value.sentence


@pytest.mark.skipif(not ocr.available(), reason="tesseract is not installed here")
def test_a_drawn_label_is_read_and_its_box_is_inside_the_control() -> None:
    """The measurement the module's docstring rests on, kept as a test.

    A word box whose centre is inside the control's own rectangle is a box that can be
    pressed; anything else is a coordinate that looks right in a table.
    """
    rows = ocr.read_frame(picture())

    save = [element for element in rows if element.name == "Save"]
    assert save, [element.name for element in rows]
    rect = save[0].rect
    assert rect is not None
    centre = (rect.x + rect.width // 2, rect.y + rect.height // 2)
    assert 20 <= centre[0] <= 140 and 20 <= centre[1] <= 60


@pytest.mark.skipif(not ocr.available(), reason="tesseract is not installed here")
def test_a_sentence_comes_back_as_one_row_naming_the_risky_word_inside_it() -> None:
    """The heading case: the word Delete is on screen, and the row that carries it is prose."""
    rows = ocr.read_frame(picture())

    prose = [element for element in rows if "removes" in element.name]
    assert prose, [element.name for element in rows]
    assert "Delete" in prose[0].name


@pytest.mark.skipif(not ocr.available(), reason="tesseract is not installed here")
def test_the_frame_is_read_from_stdin_and_leaves_no_file(tmp_path: Any) -> None:
    """No frame is written to disk: the picture goes in on the process's own stdin."""
    before = set(tmp_path.iterdir())

    ocr.words_in(picture())

    assert set(tmp_path.iterdir()) == before
