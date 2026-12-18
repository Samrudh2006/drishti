# site/

The Drishti landing page. Plain HTML, one stylesheet, one 70-line script, two self-hosted font files. No framework, no build step, no analytics, no third-party requests.

`DESIGN.md` is the other half of this: the tokens, the contrast numbers, the type and image decisions.

## Run it

```
python3 -m http.server 8000
# then open http://127.0.0.1:8000/
```

Or drop the folder on any static host. `index.html` is the only page; every path is relative, so it works from a subdirectory too.

## The recording the page does not use yet

The hero is a still now: `assets/hero-run.png`, a Windows desktop with Notepad open on the
four lines the product typed and the pill showing the plan and the two tasks queued behind
it, in the laptop frame. There is no `<video id="hero">` element on the page and no
`Placeholder frame` caption. The two recordings in `docs/assets/` are unreferenced, as
`## Before it went live` says.

The spec below is what a recording would have to be, and what the page would need before
it could show one: a `<video>` element, its `src`, and the caption it swaps to.

What the recording has to be, because it is the only honest hero asset:

| | |
|---|---|
| Length | 40 seconds. 30–50 is fine; under 25 is too fast to read the pill. |
| Frame | The app window only, 1440×900 or 1920×1080, 30 fps. No wallpaper, no other windows. |
| Audio | None needed. The page autoplays muted and loops. |
| Edits | One take. No speed-up, no zoom, no burned-in captions, no music, no hidden cursor. |

The beats, in order:

1. **0:00** Chrome open on a plain page. Nothing staged.
2. **0:04** Hold Ctrl+Alt+Space. The pill appears with `Hold Ctrl+Alt+Space to talk`.
3. **0:06** Say it in Telugu-English, which is the whole point: "chrome open chesi hyderabad weather search chey". Let the waveform run on the real microphone level.
4. **0:10** Release. Hold on `Got it. <the transcript>` for two full seconds. This frame is the product.
5. **0:13** The plan appears with its steps. Let the first step run.
6. **0:16** The click lands, the query is typed, the results appear, the pill closes the task.
7. **0:24** Second beat, for the part nobody expects: `drishti make "make a poster about the demo" --format png`. The file appears with no app window opening and the pointer never moving.
8. **0:36** End on the pill's done state.

Export it:

```
ffmpeg -i raw-capture.mkv \
  -vf "scale=1440:-2:flags=lanczos,fps=30" \
  -c:v libx264 -preset slow -crf 26 -pix_fmt yuv420p \
  -movflags +faststart -an assets/hero.mp4
```

Aim for under 6 MB.

## Before it went live

- **The domain.** Done: `<link rel="canonical">`, `og:url` and the absolute `og:image`
  URL all name `https://drishti-windows.pages.dev/`. A domain of our own replaces them.
- **The repository link.** Done: the nav and the footer link
  `https://github.com/Samrudh2006/drishti`, and the repository is public.
- **The recording.** Not done. The hero is a still, `assets/hero-run.png`, and the page
  has no `<video>` element. Two recordings sit unused in `docs/assets/` -
  `drishti-hero.mp4` (12,112,674 bytes) and `drishti-hero-sound.mp4` (14,124,995 bytes)
  - and nothing in the tree references either: not `index.html`, not a script. They are
  dead weight until the page carries a player, and the spec below is what a recording
  would have to be.
- **The mark.** Peak, from the brand bundle. The header and footer use the real lockups (`assets/lockup-horizontal-light.svg` and `-dark.svg`, swapped by `prefers-color-scheme`); the app frame and the pill read from one `<symbol id="mark">` in `index.html`, which carries the same Peak geometry. Do not redraw the mark in CSS or recolour it.
- **Favicons and app icons.** From the bundle, unmodified: `favicon.ico`, `favicon-16/24/32/48.png`, `favicon.svg`, `apple-touch-icon.png` (180), `assets/icon-192.png` and `assets/icon-512.png` for the manifest. The head block is the bundle's own `docs/favicon-snippet.html` with the paths rewritten to `assets/`. Regenerate from `src/build2.py` in the brand project, never by scaling a PNG.

## What is on the page, and where it came from

Every claim traces to the repository, not to a marketing template:

- The three states in the strip under the hero (proven / written with the first run pending / not written) are the README's own three tables, and the dots use the colours the pill uses for the same meanings.
- `502 tests collected, 497 passing, 5 skipped as Windows-only` was the count in the README's status section at `573077e`; the README has printed no count since `fb4faec`, and the page carries none.
- The element vocabulary in section 02 is the format from `docs/STRUCTURE-AND-SKILLS.md`, and the four resolvers are its table in its order.
- The install commands are the ones in `README.md` and `docs/WINDOWS.md`, unchanged.
- The engine is credited as MIT in the footer (`MIT licence, ours and the engine's`) and in the hero's check line (`Open Source (MIT)`); the page does not name the upstream project, which `NOTICE` and `docs/ATTRIBUTION.md` do.
- No testimonials, no user counts, no benchmarks, no star counts. There are none to report yet, so there are none on the page.

## Measured

Lighthouse, mobile preset (slow 4G, 4× CPU), served locally:

| | |
|---|---|
| Performance | 100 |
| Accessibility | 100 |
| Best practices | 100 |
| SEO | 100 |
| First contentful paint | 1.1 s |
| Largest contentful paint | 1.5 s |
| Total blocking time | 60 ms |
| Cumulative layout shift | 0 |
| Transferred | 102 KiB |

Two of the remaining opportunities are the local server, not the page: `python3 -m http.server` sends no gzip and no cache headers. `_headers` carries the cache policy for a real static host; gzip brings the CSS to about 5 KB.

## Files

```
index.html                  the page
manifest.webmanifest        name, colours, icons
robots.txt, llms.txt        crawler basics, and a plain summary for answer engines
_headers                    cache and security headers for Netlify / Cloudflare Pages
DESIGN.md                   tokens, contrast, type, motion, image policy
assets/site.css             one stylesheet, tokens first
assets/site.js              the recording swap, the repair scene, the copy buttons, the year
assets/lockup-horizontal-light.svg, -dark.svg   the Peak lockup, header
assets/peak-mark-ink.svg, -cream.svg             the mark alone
assets/favicon.svg, favicon.ico, favicon-16/24/32/48.png
assets/apple-touch-icon.png, icon-192.png, icon-512.png
assets/tokens.css, tokens.json                   the brand tokens, verbatim
assets/apple-touch-icon.png 180×180
assets/icon-192.png         192×192
assets/icon-512.png         512×512
assets/og.png               1200×630 social card
assets/fonts/public-sans.woff2, bricolage.woff2, telugu.woff2
assets/fonts/OFL-Bricolage.txt, OFL-PublicSans.txt, OFL-NotoSansTelugu.txt, OFL.txt
```

Total page weight on a cold load at 1440: about 300 KB, images and fonts included (58 KB HTML, 64 KB CSS uncompressed, 41 KB of fonts, 77 KB for the one real render).

## Images

Every picture on the page is a file in `assets/`, and each one carries its own
honesty line in the figure caption. The page carries no picture of the widget
itself. The three widget states it shows are the run's own record instead - the
element the brain found, the box it occupied and the line it posted - because the
harness that produces them sends a single frame, so no second picture of the same
state exists.

| File | Where it comes from | What it is |
| --- | --- | --- |
| `window-hero.png` | a real Windows desktop capture | the hero frame: Notepad with text typed into it, read back out of the window |
| `favicon.ico`, `favicon-16/24/32/48.png`, `apple-touch-icon.png`, `icon-192.png`, `icon-512.png` | his eye, from `assets/icon/eye-tight.png`, the tight crop his Windows icon's 16 and 24 frames use | the icon set |
| `lockup-word-light.svg`, `lockup-word-dark.svg` | the wordmark, with the borrowed triangle glyph cut out | the wordmark beside his tile |
| `brand/state-<state>.png`, `brand/drishti-tile.png` | his own drawings, sliced from the sheet he sent and only ever scaled down | the seven state tiles on the page, and his tile in the header and footer |

Every one of these is referenced from `index.html` or `site.css` with a `?v=<hash>`
stamp, the first eight hex digits of the file's own sha256: the host caches
`/assets/*` for a week (`docs/_headers`) and no filename here ever changes, so
without the stamp an edited stylesheet stays invisible to a visitor who already
has the old one. Run `python scripts/stamp_assets.py` after changing anything in
this folder; `tests/test_site_assets_are_versioned.py` fails if a URL and its file
disagree.

Removed because they were pictures of text we typed rather than captures of anything:
`cap-elements.png` and `cap-inbox-triage.png`, with the capture strip and the two
console figures that carried them. They come back only as captures of real output.

Files the page no longer requests, kept only until someone is sure nothing points at
them: `pill-plan.png`, `pill-error.png`, `mark-eye.png`, `peak-mark-ink.svg`,
`grain.png`, `tokens.css`, `tokens.json`.

The eight drawn widget frames are deleted, not kept: `pill-plan-2x.png`,
`pill-listening-2x.png`, `pill-transcript-2x.png`, `pill-error-2x.png` and the four
composites over a real capture, `band-pill-plan.png`, `band-pill-confirm.png`,
`band-pill-listen.png`, `band-pill-error.png`. Nothing references any of them, and a
drawing of a state is the same lie as a stale screenshot of it.

