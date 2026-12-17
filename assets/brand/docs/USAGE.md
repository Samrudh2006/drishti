# Drishti - the Peak mark

One shape: two peaks, one tall one low, chisel-cut tops. Ink on cream, cream on ink,
or ink on marigold. Nothing else.

## What to use where

| Need | File |
|---|---|
| Anything vector, light ground | `svg/peak-mark-mono-ink.svg` |
| Anything vector, dark ground | `svg/peak-mark-mono-cream.svg` |
| Transparent master, 1024 | `png/mark/peak-1024-transparent-ink.png` (also `-cream`) |
| App icon, any ground, any size | `png/app-icon/app-icon-{cream,ink,marigold}-{16..1024}.png` |
| Favicon | `png/favicon/favicon.ico` plus `favicon-16/24/32/48.png` and `svg/favicon.svg` |
| iOS home screen | `png/favicon/apple-touch-icon-180.png` |
| Android / PWA | `png/favicon/android-chrome-192.png`, `-512.png`, `site.webmanifest` |
| Header, horizontal | `svg/lockup-horizontal-light.svg` (or `-dark`) |
| Header, stacked | `svg/lockup-stacked-light.svg` (or `-dark`) |
| One colour, print, stamp, embroidery | `svg/lockup-*-mono-ink.svg` and `svg/lockup-*-mono-cream.svg` |
| Tokens | `tokens/tokens.json`, `tokens/tokens.css` |

## Rules

**Clear space.** Half the mark's height on every side of any lockup or mark, measured from
the artwork edge. Nothing enters it: no type, no rule, no edge of the page.

**Minimum size.** The mark alone holds to 16 px. The horizontal lockup needs 112 px of width;
below that the wordmark stops resolving and the mark has to carry it alone. The stacked lockup
needs 128 px. In a favicon, use the icon tile, never the lockup.

**The 16 px cut is drawn, not shrunk.** At 16, 24, 32 and 48 the geometry is snapped to that
grid (see `src/peak.py`, `peak_grid`). Do not scale the 1024 master down to 16 - it goes soft
and the second peak disappears.

**Icon grounds.** Cream tile with ink mark is the default. Ink tile with cream mark is for dark
docks and toolbars. Marigold tile with ink mark is the one that wins in a crowded dock; it is
the accent, so use it for the app icon and nothing else.

## Do not

- Do not add a third peak, a sun, a ray, or an eye.
- Do not outline it, add a stroke, or round the chisel tops.
- Do not put it on a gradient or a photograph.
- Do not rotate it, squash it, or stretch it. The peaks stay upright and the base stays level.
- Do not set it in marigold on cream: the contrast is not there.
- Do not put the mark inside a circle or a squircle of a different radius than the icon tile.
- Do not pair it with the Telugu letter mark. Only one mark at a time.
- Do not recolour the mark to Kumkum or Leaf. Those are UI state colours, not logo colours.

## Rebuild

`src/peak.py` holds the geometry and the grid snapping. `src/build2.py` writes every asset.
`python3 src/build.py` from the project root reproduces the whole set.
