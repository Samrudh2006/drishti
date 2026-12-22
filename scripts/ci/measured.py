"""Whether a picture is evidence, and what to say when it is not.

Three checks in this folder used to treat "the artifact exists" as "the thing was seen":
a first-run log that ended `wrote []`, a 160x96 frame that was one flat colour, and a step
that printed `COULD NOT PROVE` and exited 0. Green while proving nothing is worse than red,
because red gets fixed and green gets trusted.

A picture is evidence when it has more than one colour in it. That is a low bar on purpose:
it does not say the picture shows the right window, only that it is a picture of something
rather than a rectangle of one value that a capture returned when it could not read the
window at all.
"""

from __future__ import annotations

from pathlib import Path


def one_colour(path: Path) -> bool:
    """Whether every pixel in a picture is the same colour, or it cannot be read at all."""
    from PIL import Image

    try:
        with Image.open(path) as image:
            colours = image.convert("RGB").getcolors(maxcolors=1 << 20)
    except Exception:  # noqa: BLE001 - a picture that cannot be opened is not evidence
        return True
    if colours is None:  # more colours than the cap, so certainly not one flat value
        return False
    return len(colours) <= 1


def photograph(path: Path, what: str) -> str:
    """'' when `path` is a picture of something, otherwise the sentence saying why it is not.

    The sentence names the artifact and the fault, so a reader can tell a missing
    measurement from a product failure without opening anything.
    """
    if not path.is_file():
        return f"{what}: nothing was written to {path}"
    if one_colour(path):
        return f"{what}: {path.name} is one flat colour, so it is not a photograph of anything"
    return ""
