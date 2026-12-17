"""Draw docs/assets/drishti-hero.png, the first screen of the README.

One spoken sentence, and the three things the pill does with it. The pill is
drawn by `drishti.pill.draw`, the same code that draws it on screen, at its real
geometry and colours. No window chrome is drawn or faked anywhere.

Run with `python scripts/make_hero.py`.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from drishti.pill.draw import render_scaled
from drishti.pill.model import PillModel
from drishti.pill.palette import rgb as _rgb, INK as _INK

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "assets" / "drishti-hero.png"

W, H = 1440, 1000
PAPER = (250, 251, 252)  # the page ground; it was cream (251, 241, 222) before the redesign
INK = _rgb(_INK)  # the one ink, from the pill's palette
MARIGOLD = (233, 161, 59)
MUTED = (104, 106, 118)
HAIR = (*INK, 26)

SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
SANS_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"

SPOKEN = ["make a poster about the demo,", "then write a report about the launch"]
TRANSCRIPT = "make a poster about the demo, then write a report about the launch"
STEPS = ["make a poster about the demo", "write a report about the launch"]

CAPTIONS = [
    ("Listening.", "The waveform is the real microphone level. A dead mic shows a still line, not a looping animation."),
    ("Got it.", "The transcript is on screen before anything acts, so a wrong one is caught before it clicks. Long ones clamp."),
    ("Working.", "Both steps, in order, with the one that is running marked and a stop control always in reach."),
]


def f(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def eyebrow(d: ImageDraw.ImageDraw, xy: tuple[int, int], text: str) -> None:
    font = f(SANS_BOLD, 13)
    x, y = xy
    for char in text:
        d.text((x, y), char, font=font, fill=MARIGOLD)
        x += d.textlength(char, font=font) + 2.2


def wrap(text: str, font: ImageFont.FreeTypeFont, width: int, d: ImageDraw.ImageDraw) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if d.textlength(trial, font=font) <= width:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def pills() -> list[Image.Image]:
    listening = PillModel().listening()
    for level in (0.05, 0.12, 0.22, 0.31, 0.18, 0.09, 0.06, 0.14, 0.26, 0.19, 0.08, 0.11, 0.24, 0.29, 0.15, 0.07):
        listening.level(level)
    heard = PillModel().heard(TRANSCRIPT)
    plan = PillModel().plan(STEPS).step_done(0)
    return [render_scaled(m, 1.35) for m in (listening, heard, plan)]


def build() -> Image.Image:
    canvas = Image.new("RGBA", (W, H), (*PAPER, 255))
    d = ImageDraw.Draw(canvas)

    eyebrow(d, (80, 84), "ONE SENTENCE, SPOKEN")
    y = 118
    for line in SPOKEN:
        d.text((80, y), line, font=f(SANS_BOLD, 40), fill=INK)
        y += 54
    d.line((80, y + 26, W - 80, y + 26), fill=HAIR, width=2)

    images = pills()
    py = y + 84
    caption_x = 700
    for index, (image, (head, body)) in enumerate(zip(images, CAPTIONS)):
        canvas.alpha_composite(image, (80, py))
        d.text((caption_x, py + 8), head, font=f(SANS_BOLD, 21), fill=INK)
        body_font = f(SANS, 16.5)
        by = py + 44
        for line in wrap(body, body_font, W - 80 - caption_x, d):
            d.text((caption_x, by), line, font=body_font, fill=MUTED)
            by += 24
        py += image.height + 30

    # what came out
    chip_y = py + 22
    eyebrow(d, (80, chip_y), "AND TWO FILES ON DISK")
    x = 80
    for name in ("the-demo.png", "the-launch.docx"):
        width = d.textlength(name, font=f(MONO, 16)) + 28
        d.rounded_rectangle([x, chip_y + 26, x + width, chip_y + 66], radius=8, outline=(*INK, 55), width=2)
        d.text((x + 14, chip_y + 35), name, font=f(MONO, 16), fill=INK)
        x += width + 14
    d.text((x + 6, chip_y + 38), "written by that run, on this machine", font=f(SANS, 15), fill=MUTED)

    note = (
        "The pill is Drishti's own drawing code at its real geometry and colours. "
        "No Windows machine has run the app yet, and this image says so instead of pretending otherwise."
    )
    note_y = chip_y + 66 + 46
    d.text((80, note_y), note, font=f(SANS, 13.5), fill=MUTED)
    return canvas.convert("RGB").crop((0, 0, W, note_y + 40))


def main() -> None:
    image = build()
    image.save(OUT, optimize=True)
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size} bytes, {image.width}x{image.height})")


if __name__ == "__main__":
    main()
