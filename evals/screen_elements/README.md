# Drishti screen-element benchmark

Research code only. It does not click, type, call a cloud model, change production code, or publish data. Every detector is passed one metadata-stripped raster and individual query strings over a checked process boundary. The worker never receives filenames, IDs, ground-truth boxes, accessibility rows, families or split labels. The worker process runs in an empty working directory with an allowlist of environment variables. This is a misuse guard for trusted adapters, not an OS sandbox for arbitrary code.

## Corpus

| Freeze | Captures | Scoring split | Scope |
| --- | ---: | --- | --- |
| Tk original | 64 | 32 held-out, 232 queries (160 positives) | 8 families, 4 held-out; native/canvas, duplicate/disabled/clipped/icon controls |
| GTK multilingual | 540 | 270 from 6 held-out families; 30-screen, 190-query comparison subset measured | 12 original families; English, Telugu, Hindi, Telugu-English, Hindi-English; light/dark/high contrast, nominal 100/125/150% scales |
| Real Linux | 6 | 55 queries (46 positives) | Hand-marked Galculator and Mousepad, light/dark and popup states |

The scorer rejects family overlap, duplicate pixels independent of PNG compression, out-of-frame boxes, modified screenshots and unspecified or wrong test-manifest identities. Repeat frames from the same layout family are not independent apps or test cases. Keep any future real transfer set separate from generated data. The first real set has two applications, English only, 55 queries, an observed cohort difference rather than a universal transfer estimate. No claim of live-app accuracy from generated screens.

For part of the corpus, `visual_audit.json` records whether a reviewer inspecting the screenshot found the target visually identifiable, uncertain, or a case for abstention. It is bound to both manifest and PNG hashes, and the scorer marks unreviewed rows `not_audited`, not `findable`. Only the six real frames and four GTK examples were reviewed in that form. This was a single assistant's visual review, not a human study or blind review. No heuristic was fit to the original Tk or real set before the stated original crop test. The subsequent hybrid and menu runs were designed after seeing real results and are diagnostic, not new holdout evidence.

## Reproduction

- Use Linux/X11 for corpus capture. `capture.py` uses Tcl/Tk, `wish`, `xvfb-run`, Python 3.11+ and Pillow; `capture_gtk.py` requires system PyGObject, GTK/Pango/Cairo, DejaVu and the Noto Telugu/Devanagari fonts. `capture_real.py` uses Galculator 2.1.4, Mousepad 0.5.8, GTK 3.24 Adwaita, `xdotool`, and `xwininfo`. It accepts only an isolated Xvfb display and launches fresh app profiles. Real boxes in `annotate_real.py` are hand-marked at the captured geometry. Don't apply them blindly to differently rendered versions.
- Only the scorer and trivial controls need Pillow without running another detector. `ocr` needs Drishti source at `2df1eb8`, Tesseract 4.1.1 and its English pack. `ocr-unicode` and `contour-ocr` also need a separate asset directory with the Indic packs and the installed Tesseract `configs/tsv` copied alongside them. Experimental CPU proposals use NumPy and OpenCV. ONNX adapters use ONNX Runtime CPU provider and `tokenizers==0.22.2`. See [asset provenance](ASSETS.md) before running a model. The evaluator never installs or downloads anything.
- `xvfb-run -a --server-args='-screen 0 1100x720x24' python evals/screen_elements/capture.py /tmp/drishti-tk` creates a fresh Tk corpus. For GTK, use `-screen 0 1300x900x24` and `/usr/bin/python3 evals/screen_elements/capture_gtk.py /tmp/drishti-gtk`. For real use `-screen 0 1100x760x24`, run `capture_real.py`, inspect the windows and verify `annotate_real.py` boxes, then run it on the output. Each new capture gets its own hashes. The checked fixture ZIP includes exact original Tk and real files. Do not silently substitute recaptures for published freeze IDs.
- `python evals/screen_elements/evaluate.py /path/to/corpus --split test --expected-manifest <sha256> --method ocr --json /tmp/screen-test.json`. Model methods use `--assets /separate/tree`. `--one-per-family-language` takes the least stable-pseudorandom ID hash per held-out family/language, without using any score. `--language` can take one or more of those strata without altering the per-stratum sample. Run one method at a time when latency matters. Results include each prediction/query and per-language, role, case and language-by-role summaries with CPU and wall timing. `evidence.py` draws from saved results without re-running inference.
- `python -m pytest evals/screen_elements/test_benchmark.py` checks the scorer's isolation, geometry, freeze and no-leakage invariants.

## Metrics

Use half-open native-pixel boxes. **Proposal recall** asks if any candidate overlaps the target at IoU >= 0.5. **Strict top-1** requires the selected box to overlap at IoU >= 0.5 and its center to land inside the inner 80% of the target box. **Safe-center top-1** reports useful pointing separately. A point-only grounder is represented by one pixel and can score a center hit but cannot claim control-box localization. Negative queries (absent, disabled, ambiguous, completely hidden) should abstain; record unsafe selections separately even if the positive rate is high. For every positive, report a wrong abstention, wrong location, center-only hit, or strict hit. The strict box numbers are 0 because the OCR path produces glyph boxes, not control boxes; this measures the current path's fitness for a box interface, not its accuracy as a text matcher. Occasionally a different full-frame OCR run overlaps a target at 0.5 without a strict selection; use numbers for the same method and cohort.

Time both image preparation and a first query: warm worker with no process/model initialization, plus per-screenshot decoding and detector inference, on one CPU thread. Report wall timing and Linux CPU self+reaped-child time, including Tesseract subprocesses. Do not extrapolate to Windows laptop timing. A menu-only method run on every window also incurs its menu scan when no popup is present.

See [results and decisions](RESULTS.md). The research branch does not change production behavior; the separately reviewed Unicode resolver patch is independent.

## Indic extension

The matcher had a real Indic bug for otherwise-readable names; fixing it alone does not recover the English-only screenshot fallback, and reading does improve once the Indic packs are installed. See [INDIC-RESULTS.md](INDIC-RESULTS.md) for the actual commit A/B, the expanded frozen strata, the distinct wrong-selection and refusal counts, and the 48 generated versus 8 real icon-query clarification. [INDIC-PACKAGING.md](INDIC-PACKAGING.md) is a design record only; no packaging or production routing change is in this branch.
