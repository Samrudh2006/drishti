# Brand assets

`assets/og.png` and the README hero are both rendered from `card.html` and `hero.html`
in this folder: 1200x630 and 1600x800, using the page's own fonts
(`assets/fonts/`) and wordmark (`assets/lockup-word-light.svg`). Open either file
from a server rooted at `site/` so those paths resolve.

The mark is `assets/brand/orb.svg`, with one file per product phase in
`assets/brand/state-<state>.png`: hold, listen, confirm, say, plan, stopped, error. His own drawings, one file each, at 128px.
Those are the phases in `src/drishti/pill/model.py` (`PHASES`), not a list of our
own. Each SVG is the same object; only the colour, the lens opening, the pupil
position and the rings around it change.

The orb is the brand mark at 200px and up: the social card, `og:image`, the README
hero. Below that it stops working. At 48px the iris and the marigold ring are gone
and at 24px it is a grey dot, so the favicon, the app icons and the header keep the
code-drawn eye that `src/drishti/pill/draw.py` draws, which is also what the pill
shows in the captures on the page.
