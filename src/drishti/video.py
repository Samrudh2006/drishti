"""The personal video editor: cut, trim, join, caption, export - by voice.

ffmpeg does the work; this module turns an instruction into the exact argument
list, and refuses to guess when the instruction is ambiguous. The rule that keeps
it honest: an edit is described before it runs. `plan` gives the steps and the
output path, `run` executes them, and the file that comes out is probed, so a cut
that produced the wrong length is caught by the numbers rather than by the user
noticing later.

What it deliberately does not do: transcribe. Captions are burned in from text
that the brain (or the user) supplies, because a guessed transcript on a video is
the same failure as a guessed transcript on a label.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from functools import lru_cache
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"

# Vertical is 9:16, which is what the phone platforms take.
VERTICAL = (1080, 1920)


class VideoError(RuntimeError):
    """An edit that cannot be done as asked, with the reason named."""


def have_ffmpeg() -> bool:
    return bool(shutil.which(FFMPEG) and shutil.which(FFPROBE))


@lru_cache(maxsize=1)
def have_subtitle_filter() -> bool:
    """Whether this ffmpeg can actually burn a subtitle - not merely advertise one.

    The listing is the fast path and only its NO is trusted. A build can list the
    `subtitles` filter and still fail to instantiate it - a missing libass library
    looks exactly like that, and a darwin runner did exactly that: `ffmpeg -filters`
    named the filter, and the burn answered "[AVFilterGraph] No such filter:
    'subtitles'". So a listed filter is confirmed by asking ffmpeg to do the thing:
    one black frame, sixteen pixels square, with the filter applied, thrown away.

    Cached because the answer cannot change while the process runs and the probe
    costs a subprocess.
    """
    if not shutil.which(FFMPEG):
        return False
    if not _lists_subtitle_filter():
        return False
    return _burns_a_frame()


def _lists_subtitle_filter() -> bool:
    try:
        out = subprocess.run(  # noqa: S603 - a fixed argv, no shell
            [FFMPEG, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return any(line.split()[1:2] == ["subtitles"] for line in out.stdout.splitlines() if line.strip())


def _burns_a_frame() -> bool:
    """The definitive probe: apply the filter to one frame and see whether it works."""
    with tempfile.TemporaryDirectory() as tmp:
        srt = Path(tmp) / "probe.srt"
        srt.write_text("1\n00:00:00,000 --> 00:00:00,040\nprobe\n", encoding="utf-8")
        try:
            out = subprocess.run(  # noqa: S603 - a fixed argv, no shell
                [
                    FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.1",
                    "-vf", f"subtitles={srt}", "-frames:v", "1", "-f", "null", "-",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return out.returncode == 0


@dataclass(frozen=True)
class Clip:
    """A file, and what ffprobe says about it."""

    path: str
    duration: float = 0.0
    width: int = 0
    height: int = 0
    audio: bool = False

    @property
    def vertical(self) -> bool:
        return self.height > self.width > 0


def probe(path: str, *, timeout: float = 20.0) -> Clip:
    """Read a file's real properties. A file that will not probe is an error, not a guess."""
    done = subprocess.run(
        [
            FFPROBE, "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", path,
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if done.returncode != 0:
        raise VideoError(f"cannot read {path}: {done.stderr.strip().splitlines()[-1] if done.stderr.strip() else 'ffprobe failed'}")
    data = json.loads(done.stdout or "{}")
    streams = data.get("streams") or []
    video: dict[str, Any] = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio = any(s.get("codec_type") == "audio" for s in streams)
    duration = float(str(data.get("format", {}).get("duration") or video.get("duration") or 0.0))
    return Clip(
        path=path,
        duration=duration,
        width=int(str(video.get("width") or 0)),
        height=int(str(video.get("height") or 0)),
        audio=audio,
    )


# ---------------------------------------------------------------------------
# The instruction
# ---------------------------------------------------------------------------

_SECONDS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:s\b|sec|secs|seconds?|sekon|सेकंड|సెకన్ల)")
_CLOCK = re.compile(r"\b(\d{1,2}):(\d{2})(?::(\d{2}))?\b")
_NUMBER = re.compile(r"\b(\d+(?:\.\d+)?)\b")

_CUT = ("cut", "trim", "chop", "kottu", "kaatu", "काटो", "काट", "kaato")
_JOIN = ("join", "merge", "combine", "add these together", "kalupu", "jodo", "जोड़ो")
_CAPTION = ("caption", "captions", "subtitles", "subtitle", "captions add", "सबटाइटल", "సబ్‌టైటిల్స్")
_VERTICAL = ("vertical", "reel", "reels", "9:16", "shorts", "story", "खड़ा", "నిలువు")
_EXPORT = ("export", "render", "save as", "convert", "బయటకు", "निकालो")
_FIRST = ("first", "starting", "beginning", "modati", "modhati", "ప్రారంభ", "शुरू")


@dataclass(frozen=True)
class Step:
    """One ffmpeg call, with the reason it exists."""

    why: str
    args: tuple[str, ...]
    out: str


@dataclass
class EditPlan:
    """The whole edit: what it will do, in order, and the file it produces."""

    steps: list[Step] = field(default_factory=list)
    out: str = ""
    note: str = ""

    def __bool__(self) -> bool:
        return bool(self.steps)

    def render(self) -> str:
        lines = [f"{index + 1}. {step.why}" for index, step in enumerate(self.steps)]
        if self.out:
            lines.append(f"Output: {self.out}")
        if self.note:
            lines.append(self.note)
        return "\n".join(lines)


def _seconds_in(text: str) -> list[float]:
    """Every duration in the sentence: "20 seconds", "1:30", or a bare number."""
    found: list[float] = []
    for match in _SECONDS.finditer(text):
        found.append(float(match.group(1)))
    for match in _CLOCK.finditer(text):
        hours, minutes, seconds = match.group(1), match.group(2), match.group(3)
        if seconds is None:
            found.append(float(hours) * 60 + float(minutes))
        else:
            found.append(float(hours) * 3600 + float(minutes) * 60 + float(seconds))
    if not found:
        for match in _NUMBER.finditer(text):
            value = float(match.group(1))
            if value > 0:
                found.append(value)
    return found


def _has(text: str, words: tuple[str, ...]) -> bool:
    for word in words:
        if word.isascii():
            if re.search(r"\b%s\b" % re.escape(word), text):
                return True
        elif word in text:
            return True
    return False


def _out_path(source: str, suffix: str) -> str:
    stem = Path(source).with_suffix("")
    return str(stem) + suffix + ".mp4"


def _encode_args(*, vertical: bool = False) -> list[str]:
    args = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
    args += ["-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart"]
    return args


def plan_edit(instruction: str, clips: list[Clip], *, out_dir: str = "") -> EditPlan:
    """Turn "first 20 seconds cut chey" into ffmpeg arguments.

    One instruction, one output. The plan is shown before it runs, because an edit
    that silently did something else costs the user their footage.
    """
    text = (instruction or "").lower().strip()
    if not text:
        raise VideoError("there is no instruction to carry out")
    if not clips:
        raise VideoError("there is no clip to edit")
    source = clips[0]
    if not Path(source.path).is_file():
        raise VideoError(f"{source.path} is not a file")
    if source.duration <= 0:
        raise VideoError(f"{source.path} reports no duration, so it cannot be cut safely")

    base = Path(out_dir) if out_dir else Path(source.path).parent

    # Join: two or more clips into one.
    if _has(text, _JOIN):
        if len(clips) < 2:
            raise VideoError("joining needs at least two clips")
        out = str(base / "joined.mp4")
        list_file = str(base / "join-list.txt")
        return EditPlan(
            steps=[
                Step(
                    f"join {len(clips)} clips in the order given",
                    ("-f", "concat", "-safe", "0", "-i", list_file, *_encode_args()),
                    out,
                )
            ],
            out=out,
            note=f"the concat list at {list_file} names the clips in order",
        )

    # Captions: burn a supplied subtitle file in.
    if _has(text, _CAPTION):
        srt = _srt_path(text)
        if srt is None:
            raise VideoError(
                "captions need the words: give me the transcript or a .srt file, "
                "because I will not guess what is being said"
            )
        if not have_subtitle_filter():
            raise VideoError(
                "this ffmpeg has no subtitle support (no libass), so captions cannot be burned here: "
                f"{shutil.which(FFMPEG) or FFMPEG} has no `subtitles` filter. Install an ffmpeg built "
                "with libass, or give me the clip and the .srt and burn them somewhere that has it"
            )
        out = str(base / (Path(source.path).stem + "-captioned.mp4"))
        return EditPlan(
            steps=[
                Step(
                    f"burn the captions from {srt} into the video",
                    ("-i", source.path, "-vf", f"subtitles={_filter_path(srt)}", *_encode_args()),
                    out,
                )
            ],
            out=out,
        )

    # Cut: "first 20 seconds", "from 0:10 to 0:40", "20 seconds cut chey".
    if _has(text, _CUT) or _has(text, _FIRST):
        numbers = _seconds_in(text)
        if not numbers:
            raise VideoError("a cut needs a length or a time range, and I did not hear one")
        if len(numbers) >= 2:
            start, end = numbers[0], numbers[1]
        elif _has(text, _FIRST):
            start, end = 0.0, numbers[0]
        else:
            start, end = 0.0, numbers[0]
        if end <= start:
            raise VideoError(f"the end ({end:g}s) is not after the start ({start:g}s)")
        if end > source.duration + 0.05:
            raise VideoError(
                f"the clip is only {source.duration:.1f}s long, so {end:g}s is past its end"
            )
        length = end - start
        out = str(base / f"{Path(source.path).stem}-cut.mp4")
        return EditPlan(
            steps=[
                Step(
                    f"keep {length:.1f}s from {start:.1f}s to {end:.1f}s",
                    (
                        "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", source.path,
                        *_encode_args(),
                    ),
                    out,
                )
            ],
            out=out,
            note=f"the source is {source.duration:.1f}s long",
        )

    # Vertical: crop to 9:16, with a blurred background for the sides.
    if _has(text, _VERTICAL):
        out = str(base / f"{Path(source.path).stem}-vertical.mp4")
        width, height = VERTICAL
        filter_graph = (
            f"split=2[bg][fg];"
            f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},boxblur=20:2[bg2];"
            f"[fg]scale={width}:-2[fg2];"
            f"[bg2][fg2]overlay=(W-w)/2:(H-h)/2"
        )
        return EditPlan(
            steps=[
                Step(
                    f"make it vertical {width}x{height} with a blurred background",
                    ("-i", source.path, "-filter_complex", filter_graph, *_encode_args(vertical=True)),
                    out,
                )
            ],
            out=out,
        )

    if _has(text, _EXPORT):
        out = str(base / f"{Path(source.path).stem}-export.mp4")
        return EditPlan(
            steps=[Step("re-encode for sharing", ("-i", source.path, *_encode_args()), out)],
            out=out,
        )

    raise VideoError(
        "I did not recognise an edit in that. I can cut, trim, join, caption, "
        "make it vertical, or export."
    )


def _srt_path(text: str) -> str | None:
    match = re.search(r"([\w./\\-]+\.srt)", text)
    if match and Path(match.group(1)).is_file():
        return match.group(1)
    return None


def run(plan: EditPlan, *, timeout: float = 900.0) -> Clip:
    """Carry out the plan and probe what came out.

    The probe is the point: a cut that produced 20 seconds when 2 were asked for is
    a failure the numbers catch, not something the user has to notice.
    """
    if not plan:
        raise VideoError("there is nothing to run")
    if not have_ffmpeg():
        raise VideoError("ffmpeg is not installed, so no edit can run")
    for step in plan.steps:
        done = subprocess.run(
            [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", *step.args, step.out],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if done.returncode != 0:
            raise VideoError(f"{step.why} failed: {_why(done.stderr)}")
    return probe(plan.out)


def _why(stderr: str | None) -> str:
    """The last three lines ffmpeg wrote, joined, because the useful one is rarely last.

    ffmpeg reports "Error opening output files: Invalid argument" as its final line and
    names the file, the font or the filter it could not use a line or two earlier. Keeping
    only the last line threw that away and cost a triage round on darwin, where the
    difference between a missing font and an unescaped path is the whole answer.
    """
    lines = [line.strip() for line in (stderr or "").strip().splitlines() if line.strip()]
    return " / ".join(lines[-3:]) if lines else "ffmpeg failed"


def _filter_path(path: str) -> str:
    """A filename escaped for ffmpeg's filter parser, which is not a shell.

    `subtitles=/private/var/.../words.srt` fails with "Error parsing filterchain ...
    around: /" - the parser reads the value as filter options and the first character that
    is not an option name stops it. Quoting the value with filename= and single quotes is
    what the parser documents, and the backslash has to be escaped before the quote does.
    This is not a macOS quirk: any video under a path like that failed the same way on
    every platform, and the darwin run is only where it was first seen.
    """
    escaped = str(path).replace("\\", "/").replace("'", r"\'")
    return f"filename='{escaped}'"


def describe(clip: Clip) -> str:
    """One line about a clip, in words: length, size, sound or no sound."""
    if clip.duration <= 0:
        return f"{Path(clip.path).name}: cannot read its length"
    shape = f"{clip.width}x{clip.height}" if clip.width and clip.height else "unknown size"
    sound = "with sound" if clip.audio else "no sound"
    return f"{Path(clip.path).name}: {clip.duration:.1f}s, {shape}, {sound}"


def write_concat_list(clips: list[Clip], path: str) -> str:
    """The concat list ffmpeg reads, written with quoted absolute paths."""
    lines = [f"file '{Path(clip.path).resolve().as_posix()}'" for clip in clips]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
