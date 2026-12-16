# The design system behind the page

Everything here is in `assets/site.css` under "tokens". No component below that block uses a literal colour, so the two themes are one set of values with the roles swapped.

## Colour

Three brand colours and two ramps derived from them. There is no fourth hue.

| Token | Value | Role |
|---|---|---|
| `--ink` | `#151B2B` | the brand's black. Text in light, ground in dark |
| `--cream` | `#F7F9FB` | the brand paper token, cooled. Text on ink; no longer a ground |
| `--marigold` | `#E9A13B` | the accent. Marks, the live step, the click |
| `--ink-950 … --ink-200` | `#0C1119` → `#B9BEC9` | nine steps of the same ink, for surfaces and quiet text |
| `--cream-400 … --cream-50` | `#D5DBE3` → `#FFFFFF` | the same five steps, cooled: quiet surfaces, never a warm paper tone |
| `--marigold-text` | `#9A5C12` | marigold darkened until small text passes on paper |
| `--marigold-display` | `#C87F1F` | marigold for large display only, where 3:1 is the threshold |
| `--marigold-text-dark` | `#F0B45C` | marigold lifted one step, for text on ink |

The two derived marigolds exist for one reason: `#E9A13B` measures 2.14:1 on paper, which is fine for a 2px rule and not fine for a word. The hue is unchanged; only the lightness moves.

### Semantic tokens

| Token | Light | Dark |
|---|---|---|
| `--bg` | `#FAFBFC` | `--ink-950` |
| `--bg-sunk` | `#F2F4F7` | `--ink-900` |
| `--bg-raised` | `#FFFFFF` | `--ink-800` |
| `--fg` | `--ink-800` | `--cream-100` |
| `--fg-muted` | `--ink-400` | `#A7AEBC` |
| `--line` / `--line-strong` | ink at 14% / 26% | cream at 14% / 28% |
| `--accent-text` | `--marigold-text` | `--marigold-text-dark` |
| `--accent-display` | `--marigold-display` | `--marigold` |
| `--pill-bg` / `--pill-fg` | ink / cream | `#101623` / cream (the pill keeps its own dark surface in both themes) |
| `--code-bg` / `--code-fg` | ink / cream | ink-800 / cream |
| `--ok` / `--bad` | `#1E5B45` / `#B63B29` | `#63C39D` / `#E47763` |

Dark mode is not a second palette: it maps the same brand values to the opposite roles. The green and the red are the two exceptions, and they are lifted in dark so they still read as states rather than as mud.

## Contrast, measured on the rendered page

Measured with `getComputedStyle` on the live DOM in both themes, against the real composited background, not against the values I intended. Threshold is 4.5:1 for body text, 3:1 for large text (≥24px, or ≥18.7px bold).

| Pair | Light | Dark |
|---|---|---|
| Body text on ground | 16.57 | 16.26 |
| Muted text (section ledes, limits) | 5.92 | 7.70 |
| Small labels (12px, weight 500) | 5.92 | 7.70 |
| Marigold text, small | 5.18 | 9.31 |
| Marigold display (the periods in the h1) | 3.11 | 7.87 |
| Primary button (cream on ink, and inverted) | 16.26 | 16.26 |
| Pill text on the pill's own ground | 16.26 | 17.14 |
| Pill accent ("Got it.") | 7.87 | 4.79 |
| Code block | 15.32 | 15.32 |
| Footer text | 12.27 | 11.82 |
| Footer accent | 8.67 | 8.29 |
| Search result title inside the frame | 17.16 | 15.32 |

Every pair passes in both themes. The tightest is the pill accent in dark at 4.79:1, which is the cream pill with darkened marigold on it. Lighthouse agrees: accessibility 100 in both themes.

## Type

Two families, both OFL, both self-hosted and subset with `pyftsubset` to the 139 characters this page actually uses (`--flavor=woff2`, latin, kerning and the ligature features only):

- **Public Sans** for body and UI, variable `wght` 100–900, one `woff2`, **16,284 bytes**. It is a USWDS grotesque: plain, slightly narrow, generous at 13px, and not a 2024–26 default pick. Chosen over IBM Plex Sans because Plex's calligraphic terminals fight the product's plainness, and both were the only OFL faces on the shortlist that are not also the current default stack.
- **Bricolage Grotesque** for headings, variable `wght` 200–800 with `opsz` pinned at 72 and `wdth` at 88, one `woff2`, **25,264 bytes**. A serif on near-white still reads as the cream-editorial template, so the display face is a grotesque instead. The semi-condensed width and the ink traps at the joins are what give it character at 78px; at 100 width it reads like any other bold sans.

Licences in `assets/fonts/OFL.txt`.

Why this face, and not the obvious one: Raycast ships Inter (variable, 100–900) and Linear ships Inter Variable. Inter is the face of this category, which is exactly why a page set in it reads as a template. Instrument Sans is the same class of neo-grotesque, drawn tighter with a narrower aperture, so it holds at 78px without a second display face, and its 400 is quiet enough for 13px labels. Two weights, not a variable font: 26 KB for the pair instead of ~300 KB, and no weight axis to misuse.

Scale:

| Role | Size | Weight | Tracking |
|---|---|---|---|
| h1 | `clamp(42px, 5.4vw, 78px)` | 600 | −0.038em |
| h2 | `clamp(27px, 3.2vw, 40px)` | 600 | −0.028em |
| h3 | 18px | 600 | −0.015em |
| lede | `clamp(16.5px, 1.35vw, 18px)` | 400 | 0 |
| body | 16.5px / 1.62 | 400 | 0 |
| small | 13–15px | 400 | 0 |
| small label | 12–12.5px, sentence case | 500 | 0 |

**Monospace is only for text that is genuinely code**: the `code` element, shell commands (`.cmd`), the file tree (`.tree__*`), the repo card's file rows (`.repo__path`), and resolver names in the element list. It uses the **system monospace** (`ui-monospace, Cascadia Mono, SF Mono, Menlo, Consolas`), so no third family ships.

Everything else that used to be monospace is now Public Sans at 12–12.5px, weight 500, letter-spacing 0: nav items, the pre-alpha chip, stat labels, tags, the footer strip, image captions, legend labels. Not letterspaced uppercase either: that is the same tell in a hat.

## Space

One scale, in 4px steps: 4, 8, 12, 16, 24, 32, 48, 64, 96, 128 (`--s-1` … `--s-10`). Section rhythm is `clamp(56px, 7vw, 104px)`. Nothing on the page uses a padding or gap that is not on the scale.

## Motion

Two places, both showing the product rather than decorating it:

1. **The hero loop**, 11 seconds: the plan markers go pending → running → done in the product's own three colours, a cursor arrives on the Search button and the button takes a marigold ring, and the pill's line changes from `Got it. …` to `Done. 2 of 2`. It is the actual sequence, played.
2. **The repair scene** in card 06: the failed route is struck through, the second route lights up, the journal line appears. It plays once when the card first enters the viewport, then rests.

Both are CSS animations on the elements themselves. `prefers-reduced-motion: reduce` turns them off and leaves the still state, which is the informative one. No parallax, no scroll-jacking, no animation that moves layout.

## Images

There are none. Every visual on the page is either the brand mark (an inline SVG icon) or interface drawn in HTML and CSS: the app frame, the six capability scenes, the element tree. Nothing is stock, nothing is generated art, nothing is a blob.

When real material exists it goes in as images with width and height set, `loading="lazy"` below the fold, and this naming:

```
assets/hero.mp4        40s, 1440×900, h264, < 6 MB. The hero swaps to it on load.
assets/shots/*.png     app screenshots, 2× for retina, cropped to the window only
```

The hero frame already carries the video element; adding the file and one `src` attribute switches the whole first screen from the drawing to the recording, captions included.

## Icons

**The mark is Peak**, from the brand bundle (`tokens/`, `svg/`, `png/`). It appears in two forms and they are not interchangeable:

- The **lockup** (`assets/lockup-horizontal-light.svg`, `-dark.svg`) in the header and the footer. Header width is `var(--lockup-h-min)` = 120px (the brand's minimum is 120 in `tokens.css` and 112 in `USAGE.md`; 120 satisfies both). Footer uses the cream lockup at 132px on the ink panel. The two files swap with `prefers-color-scheme`; the artwork is never recoloured in CSS.
- The **mark alone**, once, as `<symbol id="mark">` at the top of `index.html`, carrying the Peak path from `svg/peak-mark-mono-ink.svg` with `fill="currentColor"`. The app frame's title bar and the floating pill use it through `<use href="#mark"/>`.

Clear space is half the mark's height on every side. Inside a 120px lockup the mark is ~18.8px tall, so the clear space is ~9.4px; the lockup's own artboard padding covers part of it and the header's 16px `padding-block` covers the rest. Nothing else is allowed in it. The mark alone holds down to 16px, the horizontal lockup to 120px, and a favicon is always the icon tile, never the lockup.

The icon set is generated from the same path:

```
assets/lockup-horizontal-{light,dark}.svg  the Peak lockup (header, footer)
assets/peak-mark-{ink,cream}.svg           the mark alone
assets/favicon.{ico,svg}, favicon-{16,24,32,48}.png
assets/apple-touch-icon.png, icon-{192,512}.png
assets/tokens.css, tokens.json             the brand tokens, copied verbatim
assets/apple-touch-icon.png 180×180
assets/icon-192.png         192×192, for the manifest
assets/icon-512.png         512×512, for the manifest
manifest.webmanifest        name, colours, the three icons
```

Icons are the bundle's, unmodified, and are generated by `src/build.py` in the brand project (geometry in `src/peak.py`, grid-snapped at 16/24/32/48 so the second peak survives). The head block is the bundle's `docs/favicon-snippet.html` verbatim, paths rewritten to `assets/`. Do not scale the 1024 master down to favicon sizes.

The mark is Peak, decided, and the bundle is vendored under `assets/`. The old repository mark is gone from the page.

## Deliberately absent

No gradients of any kind, no glassmorphism, no gradient text, no icon font, no drop shadows except the one on the app frame and the pill (they are floating surfaces, and that is what makes them read as floating), no border radius above 8px, no second accent colour, no dark-mode-only artwork.


## The type scale, and where it comes from

The brand's `tokens/tokens.css` is copied verbatim into the top of `assets/site.css`, and the page scale is derived from it rather than restated:

| token | value | page role | derivation |
|---|---|---|---|
| `--size-display` | 48px | hero | `clamp(0.875x, 5.4vw, 1.625x)` = 42 → 78px |
| `--size-h1` | 32px | section heading | `clamp(1.125x h2, 3.2vw, 1.25x h1)` = 27 → 40px |
| `--size-h3` | 20px | card heading | `0.9x` = 18px |
| `--size-body` | 16px | body | `1x`; the lead is `1.06x` = 17px |
| `--size-small` | 14px | small | `1x` |
| `--size-caption` | 12px | labels, captions | `1x` |

The token sizes are app-UI sizes; used literally the page headline would be 32px, smaller than the interface in the hero. The multipliers are the whole reconciliation, and they are stated here so the next person can change one number instead of hunting literals. Two literals survive below the token block on purpose: 11.5px and 9.5px inside the drawn app frame, which depict an application's chrome, not page type.

**Why the page is not set in the tokens file's font.** `tokens.css` names `Noto Sans` for `--font-body` and `Quicksand` for `--font-wordmark`. Both are the product's UI faces, chosen for Telugu and for the wordmark, and the landing page does not have to share them: the wordmark ships as outlined paths inside the lockup, so Quicksand is never loaded, and the page body stays Instrument Sans for the reasons above (it holds at 78px without a display face, and its 400 is quiet at 13px). This is a deliberate difference from the brand tokens, not drift: the token block at the top of `site.css` still records the brand's font names verbatim.


## Ink first

Dark is the default theme. The page ground is the brand ink itself, `#151B2B`; text is cream `#FBF1DE`; sunk surfaces step down to `#101623` and raised surfaces (the app frame, the pill) step up to `#1E2637`. Light mode is the alternative and is unchanged: the same tokens, inverted the other way, in a single `@media (prefers-color-scheme: light)` block.

Marigold is a surface in exactly two places, and a text colour in one:

1. **The hero action.** The Install button is marigold with ink text, 7.87:1 at 14.5px/600. It is the primary action, so it is the first place colour earns its keep.
2. **The install band.** One full-bleed marigold block at section 05, carrying the install call to action, the lede and the freefall credit line. Ink on marigold.
3. **The pill's running step** (text, not surface). The plan row that is running turns `#9A5C12` on the cream pill, 7.87:1, and goes back to ink when it completes. The change is driven by the same 11-second loop as the marker, so the row and its marker always agree. This one is kept because it is the cue that makes the phone fold read as the product reacting; it is the first thing to drop if the count must be two.

Everything else warm on the page is cream. The two tokens that used to carry the accent elsewhere were redefined for the ink theme rather than left to drift: `--accent-text` and `--accent-display` are cream steps, and `--accent` is cream too, so no component can leak marigold back in by accident. The proof strip lost its panel background and is one strip with hairlines. The six capability cards lost their boxes and their 1px-gap panel grid; they are separated by a top hairline and column space only.

### Contrast, measured in the browser on the built page

Ink theme, sampled from computed styles with the effective background resolved through the ancestor chain (WCAG 2.1, AA at 4.5:1 for body text):

| Pair | Size | Ratio |
|---|---|---|
| Cream `#FBF1DE` on ink `#151B2B` (hero lede, proof, limits, card headings) | 14–18px | 15.32 |
| Ink `#151B2B` on marigold `#E9A13B` (hero Install button) | 14.5px / 600 | 7.87 |
| Muted `#A7AEBC` on ink (eyebrow and proof labels, nav) | 11–14.5px | 7.70 |
| Cream pill `#FBF1DE` with ink text `#151B2B` | 12px | 15.32 |
| Running step `#9A5C12` on the cream pill | 10.5px | 7.87 |
| Ink `#151B2B` on marigold `#E9A13B` (band heading, button text inverse) | 44.8px | 7.87 |
| Ink-600 `#2A3142` on marigold (band lede, credit line, label) | 11.5–17px | 5.95 |
| Cream `#FBF1DE` on ink button in the band | 16px | 15.32 |
| Code on its block | 13px | 15.32 |
| Footer text on the sunk panel | 13.5px | 9.37 |

Light theme still passes everywhere it did before; the lowest pair is the same 4.55 → raised to 5.95 by using ink-600 for the band label.

### The phone fold

On a phone the first screen has to show the product reacting, not the top of a mock browser. Below 760px the pill leaves its absolute position and becomes the first item inside the frame's body (`order: -1`), and the mock page is cropped to its top 186px with `overflow: hidden`. The result is the frame's chrome, then the pill with what it heard and the plan it is running, then the cropped page. Desktop is untouched: the pill stays absolutely positioned over the bottom of the frame.


## Figures

Images are files in `assets/`, never CSS drawings, so a link preview or a README
can use the same picture. Each one sits in a `<figure>` with a caption that says
what it is and how it was made, in the same shape the fold uses for its
placeholder frame. The pill panel and the element list are generated from the
product's own code, so the page shows the widget's real geometry and the
renderer's real line format rather than an illustration of them.

The stepped section surfaces use `--sunk`, which flips to a pale tint in light
mode. The cool surface (`--cool-surface`) stays dark in both themes and is
reserved for product surfaces that carry cream text: the app frame, the pill and
the element list.


## Type

Two faces, both OFL and self-hosted as subset variable woff2, no font CDN at
runtime: **Bricolage Grotesque** for headings only (`wdth` 88, `opsz` 72, weight
600) and **Public Sans** for body and UI, 400 to 600. Geist went first, then
Instrument Sans: a sitepeel pass scored the page 36/100, "looks like a template",
naming Instrument Sans as this year's default and the cream ground as the named
editorial look. The ground is now a cool near-white (`#FAFBFC`) and marigold is
the only warmth on the page. Small labels are Public Sans, sentence case, no
tracked uppercase; monospace is kept for code, paths and the element list, where
it means something.
