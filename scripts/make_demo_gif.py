#!/usr/bin/env python3
"""Draw docs/images/drishti-demo.gif from a real run.

    python scripts/make_demo_gif.py

The transcript below is the output of an actual run, captured on this machine:

    $ drishti do "make a poster about the demo, then write a report about the launch" --out .

and the poster shown at the end is the file that run produced. The animation is
that run replayed slowly enough to read; nothing in it is invented. The Windows
half of the product has not run, which is why the demonstration is the file
builder rather than a click.

The card is drawn rather than screen-recorded so it stays crisp at README width
and under a megabyte.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1120, 470
INK = (18, 26, 43)
CARD = (23, 33, 54)
CREAM = (247, 241, 227)
MUTED = (150, 158, 176)
ACCENT = (224, 151, 47)
GREEN = (126, 200, 148)

MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
SANS_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

COMMAND = [
    'drishti do "make a poster about the demo,',
    '  then write a report about the launch"',
]
LINES: list[tuple[str, tuple[int, int, int]]] = [
    ("[1/2] make a poster about the demo", CREAM),
    ("[2/2] write a report about the launch", CREAM),
    ("  ok: make a poster about the demo - png: the-demo.png", GREEN),
    ("  ok: write a report about the launch - docx: the-launch.docx", GREEN),
    ("All 2 done.", MUTED),
    ("", CREAM),
    ("$ ls", CREAM),
    ("the-demo.png    the-launch.docx", CREAM),
]


def card(size: tuple[int, int]) -> Image.Image:
    img = Image.new("RGB", (W, H), INK)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([14, 14, W - 14, H - 14], radius=18, fill=CARD, outline=(40, 52, 78), width=2)
    d.rounded_rectangle([14, 14, W - 14, 52], radius=18, fill=(28, 39, 63))
    d.rectangle([14, 40, W - 14, 52], fill=(28, 39, 63))
    for i, colour in enumerate([(226, 96, 88), (224, 173, 74), (120, 190, 130)]):
        d.ellipse([34 + i * 22, 26, 44 + i * 22, 36], fill=colour)
    d.text((W // 2, 31), "drishti — linux", font=ImageFont.truetype(SANS, 13), fill=MUTED, anchor="mm")
    return img


def draw_prompt(d: ImageDraw.ImageDraw, typed: int, cursor: bool) -> None:
    """Type the command across two lines, so it never runs under the poster."""
    font = ImageFont.truetype(MONO, 16)
    d.text((44, 78), "$", font=ImageFont.truetype(MONO_BOLD, 16), fill=ACCENT)
    remaining = typed
    for index, line in enumerate(COMMAND):
        shown = line[: max(0, min(len(line), remaining))]
        remaining -= len(line)
        d.text((66, 77 + index * 28), shown, font=font, fill=CREAM)
        if cursor and remaining <= 0 and shown == line[: len(shown)]:
            width = d.textlength(shown, font=font)
            if (index == 0 and typed < len(COMMAND[0])) or (index == 1 and typed >= len(COMMAND[0])):
                d.text((66 + width, 77 + index * 28), "▌", font=font, fill=CREAM)
                break


def draw_lines(d: ImageDraw.ImageDraw, count: int, cursor: bool) -> None:
    font = ImageFont.truetype(MONO, 16)
    y = 172
    for index, (text, colour) in enumerate(LINES[:count]):
        if text:
            d.text((44, y), text, font=font, fill=colour)
        y += 30
    if cursor and count >= len(LINES):
        d.text((44, y), "▌", font=font, fill=MUTED)


POSTER = Path(__file__).resolve().parent.parent / "docs" / "images" / "demo-poster.png"


def paste_poster(img: Image.Image, alpha: int) -> None:
    poster = Image.open(POSTER).convert("RGB")
    poster.thumbnail((368, 206))
    x = W - poster.width - 44
    y = 92
    d = ImageDraw.Draw(img)
    mat = 12
    frame = Image.new("RGB", (poster.width + mat * 2, poster.height + mat * 2), (247, 241, 227))
    frame.paste(poster, (mat, mat))
    img.paste(Image.blend(Image.new("RGB", frame.size, CARD), frame, alpha / 255.0), (x - mat, y - mat))
    if alpha > 200:
        chip_y = y + poster.height + 22
        for text in ("the-demo.png", "the-launch.docx"):
            width = d.textlength(text, font=ImageFont.truetype(MONO, 12)) + 18
            d.rounded_rectangle([x, chip_y, x + width, chip_y + 24], radius=6, fill=(31, 43, 68), outline=(52, 66, 96))
            d.text((x + 9, chip_y + 5), text, font=ImageFont.truetype(MONO, 12), fill=CREAM)
            chip_y += 30
        d.text((x, chip_y + 4), "written by that run, on disk", font=ImageFont.truetype(SANS, 11), fill=MUTED)


def frames() -> list[Image.Image]:
    out: list[Image.Image] = []
    # typing the command
    total_chars = sum(len(line) for line in COMMAND)
    for i in range(0, total_chars + 1, 3):
        img = card((W, H))
        d = ImageDraw.Draw(img)
        draw_prompt(d, i, True)
        out.append(img)
    # lines appearing, one every 5 frames
    for count in range(0, len(LINES) + 1):
        for blink in (True, False, False, False, False):
            img = card((W, H))
            d = ImageDraw.Draw(img)
            draw_prompt(d, total_chars, blink)
            draw_lines(d, count, blink)
            if count >= len(LINES) - 3:
                paste_poster(img, min(255, (count - (len(LINES) - 3)) * 90))
            out.append(img)
    # hold with the poster fully in
    for blink in (True, False, True, False, True, False):
        img = card((W, H))
        d = ImageDraw.Draw(img)
        draw_prompt(d, total_chars, blink)
        draw_lines(d, len(LINES), blink)
        paste_poster(img, 255)
        out.append(img)
    return out


def main() -> int:
    out = Path(__file__).resolve().parent.parent / "docs" / "images" / "drishti-demo.gif"
    shots = frames()
    palette = shots[0].convert("P", palette=Image.ADAPTIVE, colors=64)
    quantised = [shot.quantize(palette=palette, dither=Image.NONE) for shot in shots]
    quantised[0].save(out, save_all=True, append_images=quantised[1:], duration=80, loop=0, optimize=True)
    print(f"wrote {out} ({out.stat().st_size / 1024:.0f} KB, {len(shots)} frames)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
