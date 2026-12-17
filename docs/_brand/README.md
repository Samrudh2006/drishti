# Brand assets

`assets/og.png` and the README hero are both rendered from `card.html` and `hero.html`
in this folder: 1200x630 and 1600x800, using the page's own fonts
(`assets/fonts/`) and wordmark (`assets/lockup-word-light.svg`). Open either file
from a server rooted at `site/` so those paths resolve.

The mark is his eye. One file per state in `assets/brand/state-<state>.png`: hold,
listen, confirm, say, plan, stopped, error. His own drawings, one file each, at
128px, sliced from the sheet he sent and only ever scaled down. Those are the phases
in `src/drishti/pill/model.py` (`PHASES`), not a list of our own.

The header and footer show his tile, `assets/brand/drishti-tile.png`: the eye on its
white ground, the same image the pill's header shows at 36px.

The favicon and the app icons are his eye too, from `assets/icon/eye-tight.png`, the
tight crop of his own drawing that the Windows icon's 16 and 24 frames also use. It
is cropped, never redrawn.

His eye is the brand mark at every size now. The old drawn orb survives only in
`og.png` and the social card until those are re-rendered from his file.
