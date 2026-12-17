# What is in this folder

Everything `README.md` references, plus the PNG copies of each asset. Drop the whole folder at the repository root and commit; the paths in the README are relative to it.

## Files

| File | What it is |
|---|---|
| `README.md` | The README. Every number in it is measured on commit `a4de241`. |
| `assets/header.svg` | The header: wordmark, marigold full stop, one-line claim, and the animated typing line. 1200x320. |
| `assets/header.png` | The same header at 2400x640 for places that cannot take an SVG. Static: it shows the typing line fully typed. |
| `assets/states/seven-states.svg` | The seven marks as a family, on the pill's ink ground. 920x140. |
| `assets/states/seven-states.png` | The same strip at 2x. |
| `assets/states/state-<name>.svg` | One mark per state, each on its own ink tile: hold, listen, confirm, say, plan, stopped, error. 96x96. |
| `assets/states/png/state-<name>-96.png` | The same tiles as PNG, 96 px. |
| `assets/states/png/state-<name>-192.png` | The same tiles as PNG, 192 px for retina. |

## The screenshot slot

`assets/screenshot-windows.png` is referenced in `README.md` only inside an HTML comment. The file does not exist and must not exist until it is a real capture of the client running on a Windows desktop. Nothing drawn or composed goes in its place. When the capture arrives, drop it in as `assets/screenshot-windows.png` and swap the paragraph in the "What it looks like" section for the commented-out image line beneath it.

## Colours and geometry

The marks use the product's own palette, taken from `docs/PILL.md`, not colours picked by eye:

- ink `#151B2B` (the ground)
- cream `#FBF1DE` (the mark)
- marigold `#E9A13B` (the one accent, on confirm only)

Geometry: a 24 px grid, stroke 2.2, round caps and joins, no fills except the marigold dot, no gradients, no shadows, no glow, no text inside any mark. The wordmark in the header is Quicksand Bold converted to paths, so it renders the same on every machine without shipping a font.

One note for whoever wires these into the pill: an earlier set of these marks was drawn in `#EDE6DA`. The files here are `#FBF1DE`, which is the palette cream. Use these, and check against `tests/test_pill_contrast.py`, which fails on any colour that is not in the palette.

## Badges

Five are static, because the numbers they show are counted rather than served: tests, mypy, python versions, coverage, licence. They carry the values from commit `a4de241` and have to be edited when the numbers move.

The ci badge is live and reads `failing`, because the coverage floor is not met. That is the truth and it should stay until the gate is green.

The licence badge is static `MIT` because GitHub's licence detector reports "not identifiable" for this repository: `LICENSE` carries the upstream MIT notice as a second block, which the detector cannot read. Moving that notice to `THIRD-PARTY-NOTICES.md` would let the detector find MIT and let the dynamic badge work.

## One caveat

`pyproject.toml` points at `README.md` as the project description, so this file is also what PyPI would render. PyPI cannot resolve the relative `assets/...` paths, so the images would be missing there. Either publish with absolute `https://raw.githubusercontent.com/Samrudh2006/drishti/<commit>/assets/...` URLs, or keep the images out of the PyPI description.
