# The OCR language packs that travel with the build

`structure/ocr.py` reads a window that publishes no accessibility tree by handing the
frame to tesseract. Tesseract needs a language pack for the script on that screen, and
the packs a machine happens to have installed are the machine's, not ours. These three
travel inside the package, so a build reads the screens it was built for on any machine,
with no network and nothing to install.

| Pack | Script | Bytes | SHA-256 |
| --- | --- | --- | --- |
| `eng.traineddata` | Latin | 4,113,088 | `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2` |
| `hin.traineddata` | Devanagari | 1,122,751 | `4c73ffc59d497c186b19d1e90f5d721d678ea6b2e277b719bee4e2af12271825` |
| `tel.traineddata` | Telugu | 2,769,654 | `d10691fddd5b67802e1c12800ebb321d3b8bcd8d24a2ac3ff206f93188c04ab5` |

7,808,481 bytes in total. The three files are byte for byte what upstream publishes:
nothing here was regenerated, retrained or edited, and `scripts/fetch_tessdata.py`
re-downloads each one and checks it against the hash above.

## Where they come from

* Project: <https://github.com/tesseract-ocr/tessdata_fast>
* Path: `eng.traineddata`, `hin.traineddata`, `tel.traineddata` at `main`
* Licence: Apache License 2.0, reproduced in `LICENSE` beside this file. The upstream
  repository carries no NOTICE file, so there is none to copy; the licence is the whole
  of what has to travel, and it travels in the wheel and in every build (the specs name
  it, and `tests/test_ocr_packs_shipped.py` fails if a build path stops carrying it).
* Unmodified: yes. A pack is a binary model, not code, and a patched one would no longer
  be the artefact whose accuracy was measured.

Fast rather than `tessdata_best`: on the same frames the best packs are two to three
times slower for a screen of UI labels, and the thing being read here is a button's name,
not a page of prose.

## Why English is in here too

`-l tel+eng` is one recogniser per pack and tesseract keeps the better reading per word,
which is what a Telugu desktop needs: Telugu labels and Latin ones on the same screen. A
private tessdata directory has to hold every pack a call names, because the directory is
given to tesseract with `--tessdata-dir` and one call cannot read two of them. So English
travels with the two Indic packs. The system's own copy is untouched: a pack this build
does not carry (`DRISHTI_OCR_LANG=fra`) still comes from the machine's tessdata folder.

## Refreshing them

    python scripts/fetch_tessdata.py            # rewrite the three files from upstream
    python scripts/fetch_tessdata.py --check    # verify what is here against the hashes

A pack that changes is a different reader, and the numbers in `structure/ocr.py`'s
docstring and in `evals/indic_ocr/RESULTS.md` were measured with these three files. Re-run
the eval before changing a hash here.
