# The mark in the product

The mark is **Peak**: two peaks, one tall one low, chisel-cut tops. Ink on cream,
cream on ink, or ink on marigold.

## What ships, and what it is built from

| Piece | File | Built by |
|---|---|---|
| Windows window icon, installer icon | `packaging/icons/drishti.ico` | `scripts/make_icons.py` |
| Icon sizes in the file | 16, 24, 32, 48, 64, 128, 256 | - |
| Ground | marigold tile, ink mark | brand choice |
| Colour tokens | `docs/tokens.css` | copied from the brand bundle |

Marigold is the ground for the app icon because in a crowded dock it is the only
solid high-contrast square in the row. The page ground is a cool near-white,
`#FAFBFC`, not cream.

**The small sizes are drawn, not shrunk.** 16, 24, 32 and 48 come from the brand's
per-grid frames; 64, 128 and 256 are downscaled from the 1024 master with a good
filter. Scaling the 1024 down to 16 goes soft and the second peak disappears, which
is why the drawn frames exist.

Rebuild it:

```
python scripts/make_icons.py --brand <brand folder> --out packaging/icons
```

The script says which sizes came from drawn frames and which came from the master, so
the output can be checked rather than assumed. If the brand folder is not present it
stops and says what it looked for.

## Where the mark may and may not appear

- **In the pill**, drawn by `pill/draw.py`, inside the capture-excluded window: it can
  never appear in our own screenshots.
- **Not in the annotation ink.** `annotate.py` draws shapes only. An annotation is
  about the thing being explained, and a logo in the middle of it is noise at the
  moment the user is reading the screen. A test asserts it.
- **No tray icon and no about screen yet.** They go in when there is a reason for
  them, not for the logo's sake.
