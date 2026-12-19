# Can the product read its own language?

The product is Telugu first. Its OCR fallback - the reader that names a control in a
window that publishes no accessibility tree - shipped with the English pack only, so on a
Telugu screen it produced fragments and declined. This eval is what says how much of that
was the reader and how much was everything after it.

    python evals/indic_ocr/run.py                       # every track, every configuration
    python evals/indic_ocr/run.py --track te --size 11   # one track at one label size
    python evals/indic_ocr/run.py --render               # re-draw the frames (GTK + Xvfb)

## What is measured

Five tracks, nine screens each, six controls a screen: **54 control names per track**.

| track | the screen | the name asked for |
| --- | --- | --- |
| `te` | Telugu labels | the Telugu label |
| `hi` | Devanagari labels | the Devanagari label |
| `te-en` | a Telugu application with an English toolbar | each label as drawn |
| `hi-en` | the same for Hindi | each label as drawn |
| `en` | Latin labels | the Latin label |

Every track is drawn at three label sizes, 15 pt, 11 pt and 9 pt, because the reader's
accuracy follows glyph height and a number without the size it was measured at says
almost nothing.

Three counts per control name, and they are three different failures:

* **read** - the label's own words came out of the reader at all;
* **matched** - the resolver's `match_ax` picked the row whose box is inside that control;
* **wrong** - it picked a different row, which in the product presses the wrong button.

`declined` counts frames the reader refused (the confidence floor): an honest miss, and
not a wrong answer.

Configurations: `before` is what shipped - the system's tessdata, `-l eng`. `after` is
this build: the packs in the package, read in the language asked for. `after-english` is
the same build read as English, which separates "the packs are present" from "the packs
are used".

Frames are rendered by `fixture.py` (GTK 3, Noto fonts) and committed, so the numbers do
not move when a font or a toolkit version does. Every frame is re-encoded at JPEG quality
70 before it is read, which is what the capturer hands the reader.

## Results

See [RESULTS.md](RESULTS.md). The short version: Telugu and Hindi went from 0 of 54 to 51
of 54 at 15 pt, the mixed screens from about 25 to 53, and English is unchanged at every
size - once a Latin screen is read by the English pack even when the copy is set up for
Telugu.

## What this eval does not cover

* Windows. The frames are GTK on Linux; a Windows window's fonts and DPI are not in here.
* Tenglish names. A name typed in Latin letters for a Telugu control needs
  transliteration, which is a different lane (`voice/`), not this reader.
* Screens that are photographs of screens, or scaled 4K captures. `read_frame` has its own
  enlarge-and-read-again path for those, and it is measured in `tests/test_structure_ocr.py`.
