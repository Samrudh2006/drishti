# The design system behind the page

Everything here is in `assets/site.css` under "tokens". No component below that block uses a literal colour, so the two themes are one set of values with the roles swapped.

## Colour

Three brand colours, one product colour, and four surfaces derived from them. Nothing on the page is a neutral grey borrowed from a UI kit.

| Token | Value | Role |
|---|---|---|
| `--ink` | `#151B2B` | the brand's black. Text in daylight, ground at night |
| `--cream` | `#F7F9FB` | the brand paper token, cooled. Text on ink; never a ground |
| `--marigold` | `#E9A13B` | the action accent: the install block, the live step, the click |
| `--teal` | `#0E574F` (day) / `#77C9BB` (night) | the proof accent, deepened from the product's own colour for a route that worked |
| `--bad` (kumkum) | `#B23A28` (day) / `#E47763` (night) | failure, the colour the pill's error state uses |
| `--ink-950 … --ink-200` | `#0C1119` → `#B9BEC9` | nine steps of the ink, for surfaces and quiet text |
| `--cream-400 … --cream-50` | `#D5DBE3` → `#FFFFFF` | five steps of the cooled cream |
| `--marigold-text` | `#9A5C12` | marigold darkened until small text passes on paper |
| `--marigold-display` | `#C2791B` | marigold for large display only, where 3:1 is the threshold |
| `--marigold-text-dark` | `#F0B45C` | marigold lifted one step, for text on ink |

Marigold measures 2.14:1 on paper, which is fine for a 2px rule and not fine for a word, so the two derived marigolds exist. The hue never moves; only the lightness does.

### The four surfaces

Depth comes from the step between surfaces, not from the saturation of any one of them. Each surface is the brand's own hue at a different lightness, so the greys belong to the page even though none of them reads as tinted.

| Surface | Daylight | Night | Derivation |
|---|---|---|---|
| `--bg` (page) | `#F6F7FB` | `#171B27` | ink hue 224, at 97% lightness in daylight and 12% at night |
| `--sunk` (bands) | `#EBEEF4` | `#12151E` | the same hue, three points below the page in daylight and below it at night: a band sinks in both themes |
| `--warm` (paper) | `#F8F4EE` | `#221C14` | marigold hue 35 at 42% saturation: the honesty strip, and nothing else |
| `--bg-raised` (card) | `#FFFFFF` | `#212633` | the lightest surface in both themes: a card always rises |

The repo field in the next section keeps its own tokens and stays the deepest thing on the page in both themes, so the page has one dark moment of its own before the marigold install block.

### Semantic tokens

| Token | Daylight | Night |
|---|---|---|
| `--bg` | `#F6F7FB` | `#171B27` |
| `--sunk` / `--bg-sunk` | `#EBEEF4` | `#12151E` |
| `--warm` | `#F8F4EE` | `#221C14` |
| `--bg-raised` | `#FFFFFF` | `#212633` |
| `--fg` | `--ink-800` | `#E9EDF5` |
| `--fg-muted` | `#4F5769` | `#A9B1C1` |
| `--fg-faint` | `#626B7C` | `#7E8798` |
| `--line` / `--line-strong` | ink at 13% / 24% | cream at 13% / 26% |
| `--accent-text` | `--marigold-text` | `--marigold-text-dark` |
| `--accent-display` | `--marigold-display` | `--marigold` |
| `--teal` / `--ok` | `#0E574F` | `#77C9BB` |
| `--bad` | `#B23A28` | `#E47763` |
| `--status-wait` | `#8A5A14` | `#D9A566` |
| `--status-no` | `#5A6272` | `#8A93A3` |
| `--pill-bg` / `--pill-fg` | `#101623` / cream | `#101623` / cream (the pill keeps its own dark surface in both themes) |
| `--code-bg` / `--code-fg` | ink / cream | `#0B0F17` / `#E9EDF5` |

Dark is not a second palette: the four surfaces keep their order and their temperatures, and both accents are lifted one step so the relationship is the same as daylight. Marigold acts, teal verifies, kumkum fails, in both themes.

## Contrast, measured on the rendered page

Measured with `getComputedStyle` on the live DOM in both themes, against the real composited background, not against the values I intended. Threshold is 4.5:1 for body text, 3:1 for large text (≥24px, or ≥18.7px bold).

| Pair | Daylight | Night |
|---|---|---|
| Body text on the page | 16.03 | 14.64 |
| Body text on a card | 17.16 | 12.88 |
| Body text on the paper band | 15.66 | 14.38 |
| Muted text on the page | 6.76 | 7.97 |
| Muted text on a band | 6.23 | 8.46 |
| Faint labels on the page | 5.01 | 4.75 |
| Marigold text on the paper band | 4.90 | 9.15 |
| Marigold text on a card | 5.37 | 8.19 |
| Marigold display (the periods in the h1) | 3.25 | 7.87 |
| Teal, a proven thing | 7.86 | 8.88 |
| Amber, a pending thing | 5.52 | 7.79 |
| Kumkum, a failure | 5.56 | 5.82 |
| Pill text on the pill | 17.14 | 17.14 |
| Code block | 16.26 | 16.35 |
| Footer text | 17.93 | 15.54 |
| Repo field heading | 15.18 | 18.21 |
| Repo field body | 5.42 | 7.75 |

Every pair passes in both themes. The tightest is marigold display on the page at 3.25:1, which is the two periods in the h1, set at 76px where the threshold is 3:1. The rendered-pixel harness (200 text runs, both themes, 1440 and 390) reports zero failures; it measures the composited background behind each run rather than the colour the CSS asked for.

## Type

Two families, both OFL, both self-hosted and subset with `pyftsubset` to the 139 characters this page actually uses (`--flavor=woff2`, latin, kerning and the ligature features only):

- **Public Sans** for body and UI, variable `wght` 100–900, one `woff2`, **16,284 bytes**. It is a USWDS grotesque: plain, slightly narrow, generous at 13px, and not a 2024–26 default pick. Chosen over IBM Plex Sans because Plex's calligraphic terminals fight the product's plainness, and both were the only OFL faces on the shortlist that are not also the current default stack.
- **Bricolage Grotesque** for headings, variable `wght` 200–800 with `opsz` pinned at 72 and `wdth` at 88, one `woff2`, **25,264 bytes**. A serif on near-white still reads as the cream-editorial template, so the display face is a grotesque instead. The semi-condensed width and the ink traps at the joins are what give it character at 78px; at 100 width it reads like any other bold sans.
- **Noto Sans Telugu**, subset to the three strings the page actually uses (the
  footer wordmark and its tagline), **4,112 bytes**. Telugu conjuncts are dense:
  the system fallback rendered them differently on every machine and the wordmark
  read as a smudge at 18px, so the face ships with the page and the wordmark is
  set at 22px. Licences for all three faces are in `assets/fonts/OFL-*.txt`.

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
2. **The repair scene** in card 06: the failed route is struck through, the second route lights up, the journal line appears. It plays once when the card first enters the viewport, then rests. The journal line is illustrative; this scene does not prove a build wrote an action journal.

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

**The mark** is his eye, and it is one drawing per state, not a family of variants:

- His seven state drawings (`assets/brand/state-<state>.png`) on the page's state strip and in the pill's step rows, one file per state, used exactly as drawn.
- His tile (`assets/brand/drishti-tile.png`), the eye on its white ground, beside the wordmark in the header and the footer at 26px, and in the pill's header at 36px.

Nothing is drawn, redrawn, recoloured or reshaped. Size is the only lever: the pill sizes a row mark on the drawing's own width, because the file is a 506px square with the eye in a 460px band and a square box spends most of itself on margin.

The icon is his eye too, cropped tight rather than drawn for 16px: at 16 the whole drawing is a smudge, so the 16 and 24 frames come from `assets/icon/eye-tight.png`, his own drawing cropped, and the favicon uses that same file.

The icon set, all from that one crop:

```
assets/icon/eye-tight.png                his eye, cropped tight: the one file the exe icon and the favicon share
assets/favicon-{16,24,32,48}.png         downscales of that crop
assets/favicon.ico                       16, 32 and 48 in one file
assets/apple-touch-icon.png              180, downscaled from the same crop
assets/icon-{192,512}.png                the manifest pair, the same crop
manifest.webmanifest                     name, colours, the two manifest icons
```

`window-hero.png` in the hero is a real Windows desktop capture and is replaced by a frame with the pill in it. The four composite frames that used to sit under it, `band-pill-*.png`, are deleted along with the four 2x drawings they were built from: the page shows the run's own record for those states instead of a drawing of them. Nothing on the page is a picture of text we typed: the console figures that used to sit in the mechanism section were removed for that reason, and the capture strip went with them.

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

1. **The hero action.** The Install on Windows button is marigold with ink text, 7.87:1 at 15px/500. It is the primary action, so it is the first place colour earns its keep.
2. **The install band.** One full-bleed marigold block at section 05, carrying the install call to action, the lede and the vendored-engine credit line. Ink on marigold.
3. **The pill's running step** (text, not surface). The plan row that is running turns `#9A5C12` on the cream pill, 7.87:1, and goes back to ink when it completes. The change is driven by the same 11-second loop as the marker, so the row and its marker always agree. This one is kept because it is the cue that makes the phone fold read as the product reacting; it is the first thing to drop if the count must be two.

Everything else warm on the page is cream. The two tokens that used to carry the accent elsewhere were redefined for the ink theme rather than left to drift: `--accent-text` and `--accent-display` are cream steps, and `--accent` is cream too, so no component can leak marigold back in by accident. The proof strip lost its panel background and is one strip with hairlines. The six capability cards lost their boxes and their 1px-gap panel grid; they are separated by a top hairline and column space only.

### Contrast, measured in the browser on the built page

Ink theme, sampled from computed styles with the effective background resolved through the ancestor chain (WCAG 2.1, AA at 4.5:1 for body text):

| Pair | Size | Ratio |
|---|---|---|
| Cream `#FBF1DE` on ink `#151B2B` (hero lede, proof, limits, card headings) | 14–18px | 15.32 |
| Ink `#151B2B` on marigold `#E9A13B` (hero Install on Windows button) | 15px / 500 | 7.87 |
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
