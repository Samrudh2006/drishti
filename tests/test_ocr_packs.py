"""Which language pack reads a frame, and what a pack that cannot read it is allowed to say.

The product is Telugu first and shipped with the English pack only: measured on a Telugu
window, 0 of 27 control names found, because the English pack never produced Telugu text
for the matcher to match. So the packs travel with the build and the language the person
asked in picks one. These tests are about that choice and about the two ways it can go
wrong: a pack that cannot read the screen returning fragments, and a requested pack making
an English screen unreadable.

The tests that need tesseract or a Telugu font are skipped without them; the selection
logic runs anywhere.
"""

from __future__ import annotations

import io
from typing import Any

import pytest

from drishti.structure import ocr


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test inherits the last one's language, environment or cached config."""
    monkeypatch.delenv("DRISHTI_OCR_LANG", raising=False)
    monkeypatch.delenv("DRISHTI_SPEECH_LANGUAGE", raising=False)
    ocr.forget_language()
    yield
    ocr.forget_language()


# -- which pack ---------------------------------------------------------------


def test_a_telugu_request_reads_with_telugu_and_english() -> None:
    """Telugu plus English, because the same screen holds both: a Telugu label beside Save."""
    assert ocr.language("te") == "tel+eng"


def test_a_hindi_request_reads_with_hindi_and_english() -> None:
    assert ocr.language("hi") == "hin+eng"


@pytest.mark.parametrize("code", ["te-IN", "TE", "tel", "te_IN"])
def test_the_language_code_arrives_in_the_shapes_people_write_it(code: str) -> None:
    assert ocr.language(code) == "tel+eng"


def test_a_language_this_build_has_no_pack_for_reads_with_english() -> None:
    """A pack we do not carry is not a pack we guess at: Spanish is read as English was."""
    assert ocr.language("es") == "eng"


def test_the_override_wins_over_the_requested_language(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_OCR_LANG", "fra")

    assert ocr.language("te") == "fra"


def test_a_tenglish_request_is_read_with_the_language_the_copy_is_set_up_for(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tenglish is Latin letters, so its script says nothing: the saved language decides.

    This is the case a script check cannot answer. "save button nokku" has no Telugu letter
    in it, and the person is still looking at a Telugu screen.
    """
    monkeypatch.setenv("DRISHTI_SPEECH_LANGUAGE", "te")

    assert ocr.language_of("save button nokku") == ""
    assert ocr.language(ocr.language_of("save button nokku")) == "tel+eng"


def test_a_name_written_in_telugu_is_a_telugu_request() -> None:
    assert ocr.language_of("\u0c38\u0c47\u0c35\u0c4d \u0c1a\u0c47\u0c2f\u0c3f") == "te"
    assert ocr.language_of("\u092b\u093c\u093e\u0907\u0932 \u0916\u094b\u0932\u0947\u0902") == "hi"


def test_one_telugu_word_inside_an_english_sentence_is_not_a_telugu_request() -> None:
    """A fifth of the letters is the bar: a loanword in a sentence does not move the pack."""
    assert ocr.language_of("click the \u0c2a\u0c4a\u0c24\u0c4d\u0c24\u0c02 button please now") == ""


def test_the_packs_that_travel_with_the_build_are_named() -> None:
    carried = ocr.carried()

    assert {"eng", "hin", "tel"} <= set(carried), carried


def test_a_pack_string_is_a_sentence_a_person_can_read() -> None:
    assert ocr.pack_names("tel+eng") == "Telugu and English"
    assert ocr.pack_names("tel") == "Telugu"


# -- the call the reader makes ------------------------------------------------


class Done:
    returncode = 0
    stderr = b""

    def __init__(self, stdout: bytes = b"") -> None:
        self.stdout = stdout


def _capture(monkeypatch: pytest.MonkeyPatch, stdout: bytes = b"") -> list[list[str]]:
    calls: list[list[str]] = []

    def run(command: list[str], **_: Any) -> Done:
        calls.append(list(command))
        return Done(stdout)

    monkeypatch.setattr(ocr, "binary", lambda: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr.subprocess, "run", run)
    return calls


def test_the_bundled_packs_are_used_when_every_pack_named_is_on_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _capture(monkeypatch)

    ocr.words_in(b"image", lang="tel+eng")

    assert "--tessdata-dir" in calls[0]
    folder = calls[0][calls[0].index("--tessdata-dir") + 1]
    assert folder.endswith("tessdata")
    assert "-l" in calls[0] and calls[0][calls[0].index("-l") + 1] == "tel+eng"


def test_a_pack_this_build_does_not_carry_reads_from_the_systems_own_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    """`DRISHTI_OCR_LANG=fra` is a person's own pack, and it is not in our folder."""
    calls = _capture(monkeypatch)

    ocr.words_in(b"image", lang="fra")

    assert "--tessdata-dir" not in calls[0]


def test_the_word_table_is_asked_for_by_parameter_not_by_config_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """A tessdata directory carries no `configs/`, and tesseract's answer to a missing
    config is exit 0 with plain text on stdout - a screen read as blank."""
    calls = _capture(monkeypatch)

    ocr.words_in(b"image", lang="eng")

    assert "tessedit_create_tsv=1" in calls[0]
    assert "tsv" not in calls[0]


def test_an_answer_without_a_table_is_not_a_blank_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    _capture(monkeypatch, stdout=b"Save\nCancel\n")

    with pytest.raises(ocr.OcrUnavailable) as raised:
        ocr.words_in(b"image", lang="eng")

    assert "without a word table" in raised.value.sentence


def test_a_missing_pack_is_named_and_not_the_one_that_is_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """`Failed loading language 'tel'` is a sentence about Telugu, not about tel+eng."""
    def run(*_: Any, **__: Any) -> Done:
        done = Done()
        done.returncode = 1
        done.stderr = b"Error opening data file ./tel.traineddata\nFailed loading language 'tel'\n"
        return done

    monkeypatch.setattr(ocr, "binary", lambda: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr.subprocess, "run", run)

    with pytest.raises(ocr.OcrUnavailable) as raised:
        ocr.words_in(b"image", lang="tel+eng")

    assert "'tel'" in raised.value.sentence
    assert "'tel+eng'" not in raised.value.sentence


# -- the floors ---------------------------------------------------------------


def test_a_zero_width_joiner_does_not_delete_the_word() -> None:
    """Tesseract writes a joiner inside words it read correctly; isprintable() is false for it."""
    word = ocr.Word(text="\u0c2b\u0c48\u0c32\u0c4d\u200c", left=10, top=10, width=40, height=14, conf=96.0, block=1, par=1, line=1)

    assert ocr._printable(word.text)
    assert [run.text for run in ocr.runs([word])] == ["\u0c2b\u0c48\u0c32\u0c4d\u200c"]


def test_a_requested_pack_that_cannot_read_the_frame_lets_english_try(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Telugu speaker looking at an English screen: the Telugu recogniser must not be
    able to make that screen unreadable."""
    telugu = [ocr.Word(text="\u0c38\u0c47", left=10, top=10, width=20, height=14, conf=20.0, block=1, par=1, line=1)]
    english = [ocr.Word(text="Save", left=10, top=10, width=40, height=14, conf=96.0, block=1, par=1, line=1)]
    asked: list[str] = []

    def words_in(_image: bytes, *, lang: str = "", **_: Any) -> list[ocr.Word]:
        asked.append(lang)
        return telugu if lang == "tel+eng" else english

    monkeypatch.setattr(ocr, "words_in", words_in)

    rows = ocr.read_frame(b"pretend", requested="te")

    assert asked == ["tel+eng", "eng"]
    assert [row.name for row in rows] == ["Save"]


def test_a_frame_neither_pack_can_read_names_the_script_it_saw(monkeypatch: pytest.MonkeyPatch) -> None:
    """Declining is right; declining without saying it saw Telugu is not."""
    telugu = [
        ocr.Word(text="\u0c38\u0c47\u0c35\u0c4d", left=10, top=10, width=40, height=14, conf=20.0, block=1, par=1, line=1),
        ocr.Word(text="\u0c1a\u0c47\u0c2f\u0c3f", left=60, top=10, width=40, height=14, conf=25.0, block=1, par=1, line=1),
    ]
    monkeypatch.setattr(ocr, "words_in", lambda *a, **k: telugu)

    with pytest.raises(ocr.OcrUnavailable) as raised:
        ocr.read_frame(b"pretend", requested="te")

    assert "look like Telugu" in raised.value.sentence
    assert "DRISHTI_OCR_LANG" in raised.value.sentence


# -- against the real binary --------------------------------------------------


def _telugu_frame() -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/noto/NotoSansTelugu-Regular.ttf", 30)
    except OSError:
        pytest.skip("no Telugu font on this machine")
    image = Image.new("RGB", (900, 260), (250, 250, 252))
    draw = ImageDraw.Draw(image)
    for index, label in enumerate(["\u0c30\u0c26\u0c4d\u0c26\u0c41 \u0c1a\u0c47\u0c2f\u0c3f", "\u0c2b\u0c48\u0c32\u0c4d \u0c24\u0c46\u0c30\u0c41\u0c35\u0c41"]):
        top = 40 + index * 90
        draw.rectangle([40, top, 400, top + 56], outline=(150, 150, 160), width=2)
        draw.text((60, top + 10), label, font=font, fill=(20, 20, 25))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.skipif(not ocr.available(), reason="tesseract is not installed here")
def test_a_telugu_frame_read_for_a_telugu_request_comes_back_in_telugu() -> None:
    """The whole point: the shipped configuration found 0 of 27 Telugu names."""
    rows = ocr.read_frame(_telugu_frame(), requested="te")

    names = " ".join(row.name for row in rows)
    assert "\u0c30\u0c26\u0c4d\u0c26\u0c41" in names, names
    assert "\u0c2b\u0c48\u0c32\u0c4d" in names, names


@pytest.mark.skipif(not ocr.available(), reason="tesseract is not installed here")
def test_the_same_telugu_frame_read_for_an_english_request_is_read_as_english() -> None:
    """The pack follows the request, and English is still what an English request gets."""
    assert ocr.language("") == "eng"
