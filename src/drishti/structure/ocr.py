"""Reading a frame as text, for the windows that publish no tree.

Every reader in this package answers one question: what is on this screen, with a
name and a box. UI Automation and AT-SPI answer it from the tree the app publishes,
which is the better answer while the app publishes one. Electron, Java, games, a
canvas, a PDF an app renders itself and a remote desktop publish nothing, so there
the table is empty and every line the agent writes is a guess at a pixel. The pixels
are still there, and the text in them can be read: tesseract is offline, needs no key
and no network, and hands back a box per word.

This module is only that: a frame in, rows in the vocabulary's own shape out. It does
not decide when to read a frame - `structure/ocr_read.py` does - and it does not act.
The rows it makes are ordinary `Element`s with role ``text``, so numbering, the
recovery ladder, the click path, the journal and the gate are the same code they were.

Three decisions are here, and each has a measurement behind it.

**The row is a run of words, not a word.** A table of single words is smaller to
click and worse to read: a screen of 200 words floods a table capped at 150 and loses
the sentence that tells a heading reading "Delete" from a button reading "Delete" -
which is the one distinction the gate leans on. So a row is a line, as tesseract
segments it, split where the gap between two words is wide enough that they are two
things on the screen (two buttons drawn side by side) rather than one phrase. A label
drawn inside a control therefore gets a box inside that control, which is where a
person would press, and prose stays prose.

**A word box is good enough to press, down to about 8 px of glyph height.** Measured
on a synthetic 1280x800 window with five buttons: at full scale and at 0.67 scale (a
1920 screen captured to 1280) every word box landed inside the button's own rectangle,
at 90-96 confidence. At 0.5 scale (a 2560 screen captured to 1280) the same window
came back as "save", "f le" and two lines merged into one 28 px box. The boundary is
glyph height, not scale, so the caller's rule is a height: below `MIN_HEIGHT` the
frame is enlarged and read again (see `needs_upscale`), and a word whose confidence is
below `MIN_CONF` is not offered as a target at all.

**Nothing here invents text.** A frame that reads as nothing yields no rows, and the
caller is told the read happened and found nothing - never handed an empty table that
claims the screen is blank.

**A screen in a script the pack cannot read is an honest miss.** Measured on a Telugu
window read with the English pack: ten words, confidences 0 to 89, median 41, the two
real button labels at 35 and 47 - and one merged fragment, "& DS", that survived the
per-word floor and would have been offered as a pressable row. So the pack that cannot
read the script also cannot be confident about it, and `read_frame` refuses a frame whose
median confidence is below the floor rather than handing over the fragments. That covers
zero words and rubbish with one sentence, because from a person's side those are one
problem: nothing on this screen could be read, and the pack to name is the one that was
tried.

tesseract's own script detector is not the check. On a sparse UI frame it answers "Too
few characters. Skipping this page" and no script at all - it is built for document
pages - so `--psm 0` cannot be asked this question. Do not replace the median with it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from .elements import Element, Rect

# Sparse text: a window is not a paragraph, and the default page segmentation turns a
# dialog into one column of noise. This is the mode the measurements above were taken in.
DEFAULT_PSM = 11

# A word below this confidence is a guess, and a guess with a box is how the wrong
# button gets pressed. 60 is well clear of the 90-96 a clean label reads at, and above
# the 20-69 a frame that is too small to read comes back with.
MIN_CONF = 60.0

# A word shorter than this in the frame was not read reliably at any confidence: at
# 0.5 scale the merged line boxes came back 28 px tall and the real words 5-9 px.
MIN_HEIGHT = 6

# How much white space between two words on one line means "two things, not one
# phrase". Measured on a drawn fixture: a word space is about 0.4 of the glyph height
# ("Open file": 7 px of gap at 17 px tall), and two controls drawn side by side are
# 1.5-3 of it. So anything above 1.2 is a boundary and anything below it is a space.
RUN_GAP_FACTOR = 1.2

# What one table carries. The wire caps at 200 and the prompt at 150; a frame of dense
# text can produce more than either, and the rows kept are the ones nearest the top.
MAX_RUNS = 120
MAX_TEXT = 120
MAX_NAME = 80

TIMEOUT_S = 6.0

# The confidence a whole frame has to reach to be worth anything. A pack reading a script
# it was not built for is not merely wrong, it is unsure: the Telugu screen measured at a
# median of 41 against 96 for English. The per-word floor cannot see that, because a
# handful of fragments clear it on their own - the median is what says the frame, as a
# whole, was not read.
MIN_MEDIAN_CONF = MIN_CONF

# The one line a person can run to get the reader. Per platform, because "install
# tesseract" is not a command on any of the three.
INSTALL = {
    "win32": "winget install --id UB-Mannheim.TesseractOCR",
    "linux": "sudo apt install tesseract-ocr",
    "darwin": "brew install tesseract",
}

_BINARY: str | None | bool = False  # False: not asked yet. None: asked, absent.


class OcrUnavailable(RuntimeError):
    """No tesseract here, or the language pack it was asked for is not installed.

    `.sentence` is what a person can act on: the command, or the pack to install. A
    caller that cannot offer it degrades to the tree and says so; it never reports an
    empty screen, because the read did not happen.
    """

    def __init__(self, sentence: str) -> None:
        super().__init__(sentence)
        self.sentence = sentence


def install_command(platform: str | None = None) -> str:
    """The line that installs the reader on this desktop."""
    which = (platform or sys.platform).lower()
    if which.startswith("linux"):
        which = "linux"
    elif which.startswith("win"):
        which = "win32"
    elif which.startswith("darwin"):
        which = "darwin"
    return INSTALL.get(which, "install tesseract-ocr")


def binary() -> str | None:
    """The tesseract executable, or None. `DRISHTI_TESSERACT` names one explicitly."""
    global _BINARY
    if _BINARY is False:
        named = str(os.environ.get("DRISHTI_TESSERACT", "") or "").strip()
        found = named if named and os.path.isfile(named) else shutil.which("tesseract")
        _BINARY = found or None
    return _BINARY if isinstance(_BINARY, str) else None


def available() -> bool:
    """Whether this machine can read a frame at all. Cheap after the first answer."""
    return binary() is not None


def forget_binary() -> None:
    """Ask again next time, for a test or a person who just installed it."""
    global _BINARY
    _BINARY = False


def language() -> str:
    """The language pack to read with: `DRISHTI_OCR_LANG`, else English.

    English is the default because it is the pack every install ships. A Telugu or
    Hindi pack is a one-line install and the sentence says which line.
    """
    return str(os.environ.get("DRISHTI_OCR_LANG", "") or "").strip() or "eng"


@dataclass(frozen=True)
class Word:
    """One word tesseract read, with the box it occupies in the frame it read."""

    text: str
    left: int
    top: int
    width: int
    height: int
    conf: float = 0.0
    block: int = 0
    par: int = 0
    line: int = 0
    index: int = 0

    @property
    def box(self) -> tuple[int, int, int, int]:
        return (self.left, self.top, self.width, self.height)

    @property
    def centre(self) -> tuple[int, int]:
        return (self.left + self.width // 2, self.top + self.height // 2)


@dataclass(frozen=True)
class Run:
    """Words a person would read as one thing: a phrase, or a control's label."""

    words: tuple[Word, ...]

    @property
    def text(self) -> str:
        return " ".join(word.text for word in self.words)

    @property
    def box(self) -> tuple[int, int, int, int]:
        left = min(word.left for word in self.words)
        top = min(word.top for word in self.words)
        right = max(word.left + word.width for word in self.words)
        bottom = max(word.top + word.height for word in self.words)
        return (left, top, max(1, right - left), max(1, bottom - top))

    @property
    def height(self) -> int:
        return max(word.height for word in self.words)

    def word(self, name: str) -> Word | None:
        """The word `name` inside this run, when the run says it exactly once.

        What a press by name uses: the run is the box the table offers, and the word
        inside it is the smaller box a person would put a finger on. Two words with the
        same text in one run is a question, not a choice, so it answers None.
        """
        wanted = " ".join(name.split()).casefold()
        if not wanted:
            return None
        found = [word for word in self.words if word.text.casefold() == wanted]
        return found[0] if len(found) == 1 else None


def read_tsv(text: str) -> list[Word]:
    """Every word row of a `tsv` output, in the order tesseract wrote them.

    Kept faithful: no confidence or height filter here, so a caller (and a test) can
    see everything the reader said and decide for itself. `runs` applies the floors.
    """
    words: list[Word] = []
    header = True
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        if header:
            header = False
            if line.split("\t")[0].strip().lower() == "level":
                continue
        fields = line.split("\t")
        if len(fields) < 12 or fields[0].strip() != "5":
            continue
        said = fields[11].strip()
        if not said:
            continue
        try:
            word = Word(
                text=said,
                left=int(fields[6]),
                top=int(fields[7]),
                width=int(fields[8]),
                height=int(fields[9]),
                conf=float(fields[10]),
                block=int(fields[2]),
                par=int(fields[3]),
                line=int(fields[4]),
                index=int(fields[5]),
            )
        except ValueError:
            continue
        words.append(word)
    return words


def _printable(text: str) -> bool:
    return bool(text) and all(char.isprintable() for char in text)


def _lines(words: Iterable[Word], *, min_conf: float = MIN_CONF, min_height: int = MIN_HEIGHT) -> list[list[Word]]:
    """Words grouped by tesseract's own line, with the floors applied.

    The grouping is tesseract's (block, paragraph, line), not a guess at baselines:
    it already knows where one line ends and the next begins, and a second opinion
    here would disagree with the boxes it gave.
    """
    groups: dict[tuple[int, int, int], list[Word]] = {}
    order: list[tuple[int, int, int]] = []
    for word in words:
        if word.conf < min_conf or word.height < min_height:
            continue
        if not _printable(word.text):
            continue
        key = (word.block, word.par, word.line)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(word)
    out: list[list[Word]] = []
    for key in order:
        line = sorted(groups[key], key=lambda word: word.left)
        if line:
            out.append(line)
    return out


def runs(
    words: Iterable[Word],
    *,
    min_conf: float = MIN_CONF,
    min_height: int = MIN_HEIGHT,
    gap_factor: float = RUN_GAP_FACTOR,
) -> list[Run]:
    """The frame's words as the things on it: one run per label or phrase.

    A line is split where the gap between two neighbouring words is at least
    `gap_factor` times the line's own height. "Open file" is one run and one box; the
    three buttons of a toolbar that share a baseline are three runs with three boxes,
    which is what makes a press land on the one that was named.
    """
    out: list[Run] = []
    for line in _lines(words, min_conf=min_conf, min_height=min_height):
        height = max(word.height for word in line) or 1
        gap = max(4.0, gap_factor * height)
        current: list[Word] = [line[0]]
        for previous, word in zip(line, line[1:]):
            space = word.left - (previous.left + previous.width)
            if space > gap:
                out.append(Run(tuple(current)))
                current = [word]
            else:
                current.append(word)
        out.append(Run(tuple(current)))
    return out


def words_in(
    image: bytes,
    *,
    lang: str = "",
    psm: int = DEFAULT_PSM,
    timeout_s: float = TIMEOUT_S,
) -> list[Word]:
    """Every word tesseract reads in this frame. Raises `OcrUnavailable` when it cannot.

    The image goes in on stdin, so no frame is ever written to a file and no temp file
    outlives the call. A language pack that is not installed is reported as what it is
    - the pack, and the line that installs it - rather than as a frame with no text.
    """
    exe = binary()
    if exe is None:
        raise OcrUnavailable(
            f"reading text from a picture needs tesseract, which is not installed; install it with: "
            f"{install_command()}"
        )
    which = lang or language()
    try:
        done = subprocess.run(
            [exe, "stdin", "-", "--psm", str(int(psm)), "-l", which, "tsv"],
            input=image,
            capture_output=True,
            timeout=max(0.5, float(timeout_s)),
        )
    except FileNotFoundError:
        forget_binary()
        raise OcrUnavailable(
            f"reading text from a picture needs tesseract, which is not installed; install it with: "
            f"{install_command()}"
        ) from None
    except subprocess.TimeoutExpired:
        raise OcrUnavailable(
            f"tesseract did not finish reading this frame within {float(timeout_s):.1f}s, so the frame was not read"
        ) from None
    if done.returncode != 0:
        said = (done.stderr or b"").decode("utf-8", "replace").strip()
        if "failed loading language" in said.lower():
            raise OcrUnavailable(
                f"tesseract is installed but the {which!r} language pack is not; install it with: "
                f"{install_command()} (the language data package for {which!r})"
            )
        raise OcrUnavailable(f"tesseract could not read this frame (exit {done.returncode}): {said[:200]}")
    return read_tsv(done.stdout.decode("utf-8", "replace"))


def unreadable_sentence(lang: str = "") -> str:
    """What a person hears when the frame could not be read as text at all.

    One sentence for zero words and for rubbish, because those are one problem from the
    side of the person using it: nothing on this screen was readable, and the language
    pack is the thing they can change. It names the pack and the line that installs it.
    """
    which = lang or language()
    return (
        f"I could not read this screen as text: the {which!r} language pack found no words "
        f"it was sure of, so nothing was offered from the picture. If this screen is in "
        f"another language, name its pack with DRISHTI_OCR_LANG and install it "
        f"({install_command()}, plus the language data for {which!r})."
    )


def median_confidence(words: Sequence[Word]) -> float:
    """The middle confidence of a read: what the pack thought of the frame as a whole."""
    scores = sorted(word.conf for word in words)
    if not scores:
        return 0.0
    return scores[len(scores) // 2]


def needs_upscale(
    runs_read: Sequence[Run],
    words: Sequence[Word] = (),
    *,
    min_height: int = MIN_HEIGHT + 2,
) -> bool:
    """Whether this frame was read at a size its text could not survive.

    A frame whose median run height is under `min_height` is a 4K screen captured to
    1280: the words that come back are short, lower-cased and merged. The answer is to
    enlarge the frame and read it again, which is a second pass and only worth making
    when the first one says this.

    `words` is the unfiltered read, and it is what tells a blank frame from a frame
    whose text was too small to keep: no words at all is a blank frame, and words the
    floors threw away is a frame that has to be read again larger. Without it, a screen
    full of 5 px text reads as an empty screen - the one answer this module must never
    give by accident.
    """
    if not runs_read:
        return bool(words)
    heights = sorted(run.height for run in runs_read)
    middle = heights[len(heights) // 2]
    return middle < min_height


def elements_from(
    read: Sequence[Run],
    *,
    frame: Any = None,
    display: Any = None,
    limit: int = MAX_RUNS,
) -> list[Element]:
    """The frame's runs as the vocabulary's own rows: role ``text``, box in screen pixels.

    `frame` is the picture the runs were read from, and the conversion is the one the
    pointer path uses (`engine.framespace`), because a box in frame pixels and a click
    in screen pixels are the same mistake this product has already paid for once.

    The actions are set on the element itself rather than in `ROLE_ACTIONS`: a tree's
    static label must stay unpressed, and only a row that came from a picture may be
    pressed as text.
    """
    from drishti.engine.framespace import FRAME, SCREEN, convert, to_screen_size

    out: list[Element] = []
    for position, run in enumerate(read, start=1):
        if len(out) >= max(1, limit):
            break
        name = " ".join(run.text.split())[:MAX_NAME]
        if not name:
            continue
        x, y, w, h = run.box
        if frame is not None:
            x, y = convert(x, y, space_from=FRAME, space_to=SCREEN, frame=frame, display=display)
            w, h = to_screen_size(w, h, frame, display)
        if w <= 0 or h <= 0:
            continue
        out.append(
            Element(
                eid=f"ocr:r{position}",
                role="text",
                name=name,
                rect=Rect(int(x), int(y), int(w), int(h)),
                enabled=True,
                actions=frozenset({"click"}),
                depth=0,
            )
        )
    return out


def read_frame(
    image: bytes,
    *,
    frame: Any = None,
    display: Any = None,
    lang: str = "",
    psm: int = DEFAULT_PSM,
    limit: int = MAX_RUNS,
    upscale: int = 2,
) -> list[Element]:
    """One frame, read once - and read again enlarged when the first pass says it must be.

    The second pass is conditional and costs one more run of the same binary: the
    measurements in this module's docstring are what decide it, so a frame at a sane
    size is never read twice.
    """
    raw = words_in(image, lang=lang, psm=psm)
    found = runs(raw)
    if needs_upscale(found, raw) and upscale > 1:
        enlarged = _enlarged(image, upscale)
        if enlarged is not None:
            bigger_raw = words_in(enlarged, lang=lang, psm=psm)
            bigger = runs(bigger_raw)
            if _better(bigger, found):
                # The boxes are in the enlarged frame's pixels; the conversion has to
                # know that, so they are divided back before anything uses them.
                found = [_shrunk(run, upscale) for run in bigger]
                raw = bigger_raw
    if median_confidence(raw) < MIN_MEDIAN_CONF:
        # The frame was read and the reader was not sure of it: a script this pack does
        # not cover, or a picture of text rather than text. Offering the fragments that
        # cleared the per-word floor is how a junk row becomes a click.
        raise OcrUnavailable(unreadable_sentence(lang))
    return elements_from(found, frame=frame, display=display, limit=limit)


def _enlarged(image: bytes, factor: int) -> bytes | None:
    """The frame at `factor` times its size, as PNG, or None when Pillow cannot.

    Pillow is a dependency of the product already (it encodes every frame), so this is
    not a new one; a build without it simply keeps the first pass.
    """
    try:
        import io

        from PIL import Image

        with Image.open(io.BytesIO(image)) as opened:
            bigger = opened.resize((opened.width * factor, opened.height * factor), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            bigger.save(buffer, format="PNG")
            return buffer.getvalue()
    except Exception:
        return None


def _better(second: Sequence[Run], first: Sequence[Run]) -> bool:
    """Whether the enlarged read is worth using: more words, read with more confidence."""
    def score(groups: Sequence[Run]) -> tuple[int, float]:
        words = [word for group in groups for word in group.words]
        return (len(words), sum(word.conf for word in words) / len(words) if words else 0.0)

    return score(second) > score(first)


def _shrunk(run: Run, factor: int) -> Run:
    """One run's boxes from the enlarged frame back to the frame the model was shown."""
    return Run(
        tuple(
            Word(
                text=word.text,
                left=word.left // factor,
                top=word.top // factor,
                width=max(1, word.width // factor),
                height=max(1, word.height // factor),
                conf=word.conf,
                block=word.block,
                par=word.par,
                line=word.line,
                index=word.index,
            )
            for word in run.words
        )
    )


def summarise(read: Sequence[Run]) -> str:
    """One line for the log: what this read produced, in the words a person uses."""
    words = sum(len(run.words) for run in read)
    return f"{len(read)} run{'s' if len(read) != 1 else ''} of text ({words} word{'s' if words != 1 else ''})"
