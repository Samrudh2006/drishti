"""The second execution path: produce the file instead of clicking to make it.

One instruction, two ways to carry it out. A task that lives in an app goes to
the screen agent; a task whose result is a file is built directly here, because
writing a real .pptx is faster and more reliable than driving PowerPoint.

Everything is local: python-pptx, python-docx, Pillow, and ffmpeg when it is
installed. Nothing is uploaded.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ARTIFACT_EXTENSIONS = {
    "pptx": ".pptx",
    "docx": ".docx",
    "png": ".png",
    "image": ".png",
    "gif": ".gif",
    "mp4": ".mp4",
    "md": ".md",
    "txt": ".txt",
    "csv": ".csv",
    "xlsx": ".xlsx",
    "py": ".py",
}

_ARTIFACT_WORDS = {
    "pptx": ("ppt", "pptx", "slide", "slides", "deck", "presentation", "powerpoint"),
    "docx": ("doc", "docx", "document", "report", "letter", "resume", "cv", "word file", "writeup"),
    # A poster is a card of words laid out, and it is what this build can draw on its
    # own. "image", "picture" and "graphic" are not: those ask for a drawing, and a text
    # card under a .png name reported as "I made it" is the wrong answer this lane will
    # not give. They go to the picture provider instead, which draws one or says why it
    # could not.
    "png": ("poster", "banner", "cover", "card", "wallpaper"),
    "image": ("image", "picture", "graphic"),
    "mp4": ("video", "clip", "reel", "animation", "movie"),
    "md": ("markdown", "readme", "notes"),
    # "sheet" means a real workbook; CSV is only produced when it is asked for
    # by name, because a CSV is a downgrade for someone who said "sheets".
    "xlsx": ("spreadsheet", "sheet", "sheets", "excel", "google sheets", "xlsx", "workbook"),
    "csv": ("csv",),
    "py": ("python script", "python file", "script", "function", "program", "code", "snippet"),
}
_MAKE_VERBS = ("make", "create", "generate", "build", "write", "draft", "prepare", "design", "produce", "compose")
_SCREEN_HINTS = (
    "click",
    "open ",
    "close ",
    "type ",
    "scroll",
    "settings",
    "browser",
    "chrome",
    "app",
    "window",
    "tab",
    "button",
    "menu",
    "install",
    "log in",
    "login",
    "sign in",
    "download",
)


@dataclass
class ArtifactPlan:
    kind: str
    title: str
    instruction: str
    filename: str


@dataclass
class Artifact:
    path: Path
    kind: str
    bytes: int
    title: str
    notes: list[str] = field(default_factory=list)
    # What to tell the person, when this lane has a truer sentence than "I made it".
    # A picture carries the address its words went to; the writers have nothing to add.
    said: str = ""
    # The service that produced it, when one did. The session says this once per session,
    # so a person learns where their words went the first time they use it.
    where: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": True,
            "kind": self.kind,
            "path": str(self.path),
            "bytes": self.bytes,
            "title": self.title,
            "notes": self.notes,
            "said": self.said,
            "where": self.where,
        }


class Refusal(RuntimeError):
    """A request this lane will not answer wrongly, and the one sentence that says why.

    It is not a build failure: nothing went wrong in here. The request asked for
    something this build cannot produce honestly - a picture with no image service set,
    say - and `said` is the sentence the person hears instead of a file.
    """

    def __init__(self, said: str) -> None:
        super().__init__(said)
        self.said = said


def detect_kind(instruction: str) -> str | None:
    text = instruction.lower()
    for kind, words in _ARTIFACT_WORDS.items():
        for word in words:
            if re.search(r"\b%s\b" % re.escape(word), text):
                return kind
    suffix = re.search(r"\.(pptx|docx|png|gif|mp4|md|csv|xlsx)\b", text)
    if suffix is not None:
        return suffix.group(1)
    return None


# A request that names a document, a sheet, a deck or code is a request for a
# file. Independent testers all said the same thing: driving a browser to make a
# document is the wrong route, so a capability beats any screen word in the
# sentence - "write a report in google docs" is a document, not a browser trip.
_CAPABILITY_KINDS = frozenset({"docx", "pptx", "csv", "xlsx", "py", "md", "txt", "image"})


# Nouns that name a file type on their own ("a report", "a spreadsheet").
_FILE_NOUNS = frozenset({"docx", "pptx", "csv", "xlsx"})


_CODE_WORDS = ("function", "script", "program", "code", "snippet", "class")


# Operations on something that is already there. "Rename the selected document to
# final.txt" is not a request to write a document: the document exists, the app is
# open, and building a fresh one leaves the original untouched while reporting done.
_EXISTING_OBJECT_VERBS = ("rename", "move", "delete", "remove", "duplicate", "trash", "copy", "cut", "paste")
_DEFINITE_OBJECTS = (
    "the selected",
    "this file",
    "this document",
    "this folder",
    "this deck",
    "this sheet",
    "that file",
    "that document",
    "that folder",
    "the file",
    "the document",
    "the folder",
)


def acts_on_something_that_exists(instruction: str) -> bool:
    """True when the request operates on an object that is already there."""
    text = instruction.lower()
    verbs = any(re.search(r"\b%s\b" % verb, text) for verb in _EXISTING_OBJECT_VERBS)
    return verbs and any(noun in text for noun in _DEFINITE_OBJECTS)


# The verbs that act on the screen. One list, read by both route() and
# capability(), so a typing request cannot be a document in one place and a screen
# operation in the other: "type release notes, first draft" names a document, and the
# noun used to win.
_SCREEN_VERBS = re.compile(r"^\s*(?:please\s+)?(?:type|enter|fill\s+in|write\s+into)\b", re.IGNORECASE)


def acts_on_the_screen(instruction: str) -> bool:
    """Whether the instruction's own verb is one that acts on the screen."""
    return _SCREEN_VERBS.match(instruction or "") is not None


def capability(instruction: str) -> str | None:
    """The kind of file this request is asking for, if it is asking for one.

    A document, a deck or a sheet is a file by its own name. Code and prose are
    not: "check the code" is something to look at, so those need a making verb.
    A screen verb wins over any noun: "type release notes, first draft" is typing.
    """
    if acts_on_the_screen(instruction):
        return None
    if acts_on_something_that_exists(instruction):
        return None  # the object is already there: this is a screen operation
    text = instruction.lower()
    makes = any(re.search(r"\b%s\b" % verb, text) for verb in _MAKE_VERBS)
    if makes and any(re.search(r"\b%s\b" % word, text) for word in _CODE_WORDS):
        # "build a function that parses csv" is code, not a spreadsheet.
        return "py"
    kind = detect_kind(instruction)
    if kind is None or kind not in _CAPABILITY_KINDS:
        return None
    if kind in _FILE_NOUNS:
        return kind
    text = instruction.lower()
    makes = any(re.search(r"\b%s\b" % verb, text) for verb in _MAKE_VERBS)
    return kind if makes else None


def route(instruction: str) -> str:
    """'artifact' for a file, 'media' for playback, 'api' for a served topic, 'screen' otherwise.

    The API route is an override, not a default: with no provider registered for the
    topic the answer is exactly what it was before, and the screen stays the route for
    everything nobody serves.
    """
    text = instruction.lower().strip()
    if not text:
        return "screen"
    # A programmatic route beats a click when one exists: an API does in seconds what
    # a screen agent does in a minute of frames, and does it exactly. It does not beat
    # an instruction that names a screen verb, and it does not beat a file the person
    # asked to be built here.
    from . import capabilities

    if capabilities.route_for(instruction) is not None:
        if acts_on_something_that_exists(text):
            return "screen"
        # A person who says "make me a spreadsheet" wants a file they can hold, and a
        # person who says "add a row to my google sheet" wants the row in their sheet.
        # The making verb is what tells the two apart.
        makes = any(re.search(r"\b%s\b" % verb, text) for verb in _MAKE_VERBS)
        if capability(text) is not None and makes:
            return "artifact"
        return "api"
    # Playback is neither a file nor a click: the media keys reach the player with
    # nothing focused, so "pause" must not become a browser trip.
    from .media import parse as parse_media

    if parse_media(text) is not None:
        return "media"
    # The verbs that act on the screen, checked before anything about nouns. "Click the
    # save button in google sheets" was routed to the artifact lane, because "sheets" is
    # a file noun and the artifact check came first: a click that built a file instead
    # is the worst kind of wrong, because it looks like work.
    from . import capabilities as capability_route

    if acts_on_the_screen(text) or capability_route.acts_on_the_screen(text):
        return "screen"
    if acts_on_something_that_exists(text):
        return "screen"
    if capability(text) is not None:
        return "artifact"
    kind = detect_kind(text)
    makes = any(re.search(r"\b%s\b" % verb, text) for verb in _MAKE_VERBS)
    screeny = any(hint in text for hint in _SCREEN_HINTS)
    if kind == "py":
        # "the code" is not a request to write code; only a making verb makes it one.
        return "artifact" if makes else "screen"
    if kind == "image":
        # A picture is drawn by a service, which costs a request and sends the words
        # somewhere. "Show me an image of a donkey" while a photo is on screen is not
        # that request; "generate an image of a donkey" is.
        return "artifact" if makes else "screen"
    if kind and (makes or not screeny):
        return "artifact"
    return "screen"


def _slug(text: str, limit: int = 40) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return (cleaned[:limit] or "artifact").strip("-")


def plan(instruction: str, out_dir: str | Path = ".", kind: str | None = None) -> ArtifactPlan:
    chosen = (kind or detect_kind(instruction) or "docx").lower()
    if chosen not in ARTIFACT_EXTENSIONS:
        raise ValueError(f"cannot build {chosen!r}; pick one of {', '.join(ARTIFACT_EXTENSIONS)}")
    title = re.sub(
        r"^\s*(please\s+)?(make|create|generate|build|write|draft|prepare|design|produce|compose)\s+"
        r"(me\s+)?(?:(?:an|a|the)\s+)?",
        "",
        instruction.strip(),
        flags=re.IGNORECASE,
    ).strip(" .")
    title = re.sub(
        r"^(presentation|ppt|pptx|slide deck|deck|document|docx|report|poster|image|picture|graphic|video|notes|markdown)"
        r"\s+(about|on|for|of)\s+",
        "",
        title,
        flags=re.IGNORECASE,
    ).strip(" .")
    title = (
        re.sub(
            r"\s*(as\s+)?(a\s+)?(ppt|pptx|presentation|slide deck|deck|document|docx|doc|report|image|picture|graphic|poster|video)\s*$",
            "",
            title,
            flags=re.IGNORECASE,
        ).strip(" .")
        or "Untitled"
    )
    title = title[:1].upper() + title[1:]
    filename = f"{_slug(title)}{ARTIFACT_EXTENSIONS[chosen]}"
    return ArtifactPlan(kind=chosen, title=title, instruction=instruction.strip(), filename=filename)


def outline(instruction: str, title: str | None = None, *, points: int = 4) -> list[tuple[str, list[str]]]:
    """A deterministic outline. A brain can replace it; this never fails."""
    heading = title or plan(instruction).title
    topic = re.sub(r"\s+", " ", heading).strip()
    sections = [
        (f"What {topic} is", [f"A short definition of {topic}", "Who it is for", "Why it matters now"]),
        ("How it works", ["The main moving parts", "What happens step by step", "Where it usually breaks"]),
        ("What it costs", ["Time to set up", "Running cost", "What you get back"]),
        ("Next steps", ["The first thing to try", "How to tell it worked", "What to do next"]),
    ]
    return sections[: max(1, points)]


# ------------------------------------------------------------------ writers


def write_xlsx(path: Path, title: str, sections: Sequence[tuple[str, Sequence[str]]]) -> Path:
    """A real workbook: a title row, a heading per section, a row per line."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    book = Workbook()
    sheet = book.active
    sheet.title = (re.sub(r"[^A-Za-z0-9 ]+", "", title).strip() or "Sheet1")[:31] or "Sheet1"
    sheet.append([title])
    sheet.cell(row=1, column=1).font = Font(bold=True, size=14)
    row = 3
    for heading, bullets in sections:
        sheet.cell(row=row, column=1, value=heading).font = Font(bold=True)
        row += 1
        for bullet in bullets:
            # "a | b | c" becomes three cells; anything else is one cell.
            cells = [part.strip() for part in str(bullet).split("|")] if "|" in str(bullet) else [str(bullet)]
            for column, value in enumerate(cells, start=1):
                sheet.cell(row=row, column=column, value=value)
            row += 1
        row += 1
    sheet.column_dimensions["A"].width = 48
    book.save(path)
    return path


def write_text(path: Path, title: str, sections: Sequence[tuple[str, Sequence[str]]]) -> Path:
    lines = [f"# {title}", ""]
    for heading, bullets in sections:
        lines.append(f"## {heading}")
        lines.extend(f"- {bullet}" for bullet in bullets)
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def write_docx(path: Path, title: str, sections: Sequence[tuple[str, Sequence[str]]]) -> Path:
    from docx import Document

    document = Document()
    document.add_heading(title, level=0)
    for heading, bullets in sections:
        document.add_heading(heading, level=1)
        for bullet in bullets:
            document.add_paragraph(str(bullet), style="List Bullet")
    document.save(str(path))
    return path


def write_pptx(path: Path, title: str, sections: Sequence[tuple[str, Sequence[str]]]) -> Path:
    from pptx import Presentation
    from pptx.util import Pt

    deck = Presentation()
    cover = deck.slides.add_slide(deck.slide_layouts[0])
    cover.shapes.title.text = title
    if len(cover.placeholders) > 1:
        cover.placeholders[1].text = "Built by Drishti"
    for heading, bullets in sections:
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = heading
        body = slide.placeholders[1].text_frame
        body.text = str(bullets[0]) if bullets else ""
        for bullet in list(bullets)[1:]:
            paragraph = body.add_paragraph()
            paragraph.text = str(bullet)
            paragraph.level = 0
            for run in paragraph.runs:
                run.font.size = Pt(20)
    deck.save(str(path))
    return path


def _wrap(draw: Any, text: str, font: Any, width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = (current + " " + word).strip()
        if draw.textlength(trial, font=font) <= width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _poster(title: str, sections: Sequence[tuple[str, Sequence[str]]], size: tuple[int, int] = (1600, 900)) -> Any:
    from PIL import Image, ImageDraw, ImageFont

    width, height = size
    image = Image.new("RGB", size, (18, 20, 24))
    draw = ImageDraw.Draw(image)
    big: Any
    mid: Any
    small: Any
    try:
        big = ImageFont.truetype("DejaVuSans-Bold.ttf", 78)
        mid = ImageFont.truetype("DejaVuSans.ttf", 34)
        small = ImageFont.truetype("DejaVuSans.ttf", 26)
    except Exception:  # pragma: no cover - depends on fonts present
        big = mid = small = ImageFont.load_default()
    draw.rectangle((0, 0, width, 10), fill=(70, 140, 220))
    y = 90
    for line in _wrap(draw, title, big, width - 160):
        draw.text((80, y), line, font=big, fill=(245, 246, 248))
        y += 88
    y += 20
    for heading, bullets in sections[:3]:
        draw.text((80, y), heading.upper(), font=small, fill=(120, 180, 240))
        y += 40
        for bullet in bullets[:2]:
            for line in _wrap(draw, str(bullet), mid, width - 200):
                draw.text((110, y), line, font=mid, fill=(205, 210, 218))
                y += 42
            y += 6
        y += 18
        if y > height - 120:
            break
    return image


def write_png(path: Path, title: str, sections: Sequence[tuple[str, Sequence[str]]]) -> Path:
    _poster(title, sections).save(str(path))
    return path


def write_gif(path: Path, title: str, sections: Sequence[tuple[str, Sequence[str]]]) -> Path:
    frames = []
    for index, (heading, bullets) in enumerate(sections[:4], start=1):
        frames.append(_poster(f"{title}\n{index}/{min(4, len(sections))}", [(heading, bullets)]))
    if not frames:
        frames = [_poster(title, [])]
    frames[0].save(str(path), save_all=True, append_images=frames[1:], duration=1600, loop=0)
    return path


def write_mp4(path: Path, title: str, sections: Sequence[tuple[str, Sequence[str]]]) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("mp4 needs ffmpeg on PATH; install it, or ask for a gif instead")
    with tempfile.TemporaryDirectory(prefix="Drishti-video-") as folder:
        frames = []
        for index, (heading, bullets) in enumerate(sections[:4], start=1):
            frame = _poster(f"{title}\n{index}/{min(4, len(sections))}", [(heading, bullets)])
            frame_path = Path(folder) / f"frame-{index:03d}.png"
            frame.save(str(frame_path))
            frames.append(frame_path)
        listing = Path(folder) / "frames.txt"
        listing.write_text(
            "\n".join(f"file '{frame.as_posix()}'\nduration 2" for frame in frames) + "\n",
            encoding="utf-8",
        )
        completed = subprocess.run(
            [
                ffmpeg,
                "-loglevel",
                "error",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(listing),
                "-vf",
                "format=yuv420p",
                "-r",
                "25",
                str(path),
            ],
            capture_output=True,
            text=True,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {completed.stderr.strip()[:300]}")
    return path


_WRITERS = {
    "pptx": write_pptx,
    "py": write_text,
    "xlsx": write_xlsx,
    "docx": write_docx,
    "png": write_png,
    "gif": write_gif,
    "mp4": write_mp4,
    "md": write_text,
    "txt": write_text,
}


def _picture(instruction: str, path: Path, title: str, config: Any) -> Artifact:
    """The picture the instruction describes, drawn by the image service and verified.

    `config` carries the address the words may go to. With no config there is no
    address, and the answer is the provider's refusal rather than a guess: a bare
    `build()` call must never reach the network on its own.
    """
    from .providers.image import generate

    route = str(getattr(config, "image_route", "") or "") if config is not None else ""
    from . import offline

    if route and config is not None and offline.on(config):
        raise Refusal(offline.feature_refused("a generated picture", f"the image service at {route}"))
    answer = generate(instruction, path, route=route)
    if not answer.ok:
        raise Refusal(answer.said)
    size = int(answer.data.get("bytes") or path.stat().st_size)
    notes = [
        f"{answer.data.get('width')}x{answer.data.get('height')} pixels",
        f"drawn by {answer.data.get('drawn_by')}",
        "the words went to that service to be drawn",
    ]
    return Artifact(
        path=path,
        kind="image",
        bytes=size,
        title=title,
        notes=notes,
        said=answer.said,
        where=str(answer.data.get("drawn_by") or ""),
    )


def build(
    instruction: str,
    out_dir: str | Path = ".",
    *,
    kind: str | None = None,
    sections: Sequence[tuple[str, Sequence[str]]] | None = None,
    config: Any = None,
) -> Artifact:
    """Write a real file and return where it is."""
    target = plan(instruction, out_dir, kind)
    folder = Path(out_dir)
    path = folder / target.filename
    from drishti.engine.protected import private_file

    if private_file(path):
        raise ValueError("Drishti cannot write artifacts to its own configuration and key files")
    folder.mkdir(parents=True, exist_ok=True)
    if target.kind == "image":
        # Not a writer: nothing in this build can draw what a picture request asks for,
        # so the picture comes from a service or it does not come at all.
        return _picture(instruction, path, target.title, config)
    body = list(sections) if sections else outline(instruction, target.title)
    writer = _WRITERS.get(target.kind)
    if writer is None:
        raise ValueError(f"cannot build {target.kind!r}")
    writer(path, target.title, body)
    if not path.exists() or path.stat().st_size == 0:
        raise RuntimeError(f"{path} was not written")
    notes = [f"{len(body)} sections", f"{path.stat().st_size} bytes"]
    if target.kind == "mp4":
        notes.append("rendered with ffmpeg")
    return Artifact(path=path, kind=target.kind, bytes=path.stat().st_size, title=target.title, notes=notes)
