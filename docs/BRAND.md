# The mark in the product

The mark is **Peak**: two peaks, one tall one low, chisel-cut tops. Ink on cream,
cream on ink, or ink on marigold.

## What ships, and what it is built from

| Piece | File | Built by |
|---|---|---|
| Windows window icon | `packaging/icons/drishti.ico` | `scripts/make_icons.py` |
| Icon sizes in the file | 16, 24, 32, 48, 64, 128, 256 | - |
| Ground | his eye on the cream tile | his drawing |
| The eye, tight | `assets/icon/eye-tight.png` | cropped from his tile, shared with the favicon |
| Colour tokens | `docs/tokens.css` | copied from the brand bundle |

**The app icon is his eye, not a redraw.** Every frame in the .ico is his drawing
made smaller, and nothing is upscaled. 32 and up carry the whole tile
(`src/drishti/pill/assets/drishti-tile.png`); 16 and 24 carry `assets/icon/eye-tight.png`,
the same drawing with the tile's margin cropped away so the eye fills the frame. The
whole tile at 16 pixels is a dark blob - the pupil merges with the lid line and the
lashes go - and the tight crop still reads as his eye. Both files ship, so the icon
can be rebuilt from the tree rather than from a folder on someone's disk.

Rebuild it:

```
python scripts/make_icons.py --out packaging/icons
```

The script says which sizes took the tight crop and which took the whole tile, so the
output can be checked rather than assumed. If either drawing is missing it stops and
says what it looked for.

Peak stays the mark for the page and the lockups; it is no longer the app icon.

## Where the mark may and may not appear

- **In the pill**, drawn by `pill/draw.py`, inside the capture-excluded window: it can
  never appear in our own screenshots.
- **Not in the annotation ink.** `annotate.py` draws shapes only. An annotation is
  about the thing being explained, and a logo in the middle of it is noise at the
  moment the user is reading the screen. A test asserts it.
- **No tray icon and no about screen yet.** They go in when there is a reason for
  them, not for the logo's sake.
