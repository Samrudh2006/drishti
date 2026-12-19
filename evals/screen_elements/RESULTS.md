# Screen-element measurements and decisions

Local branch, no production change. No GPU or training. Captures are full-sized, verified PNGs. Scores are research measurements, not promises about the Windows laptop.

## Frozen Tk and real-desktop reference

| Same original corpus | Method | Safe center / positives | Strict top-1 / positives | Proposal recall at .5 | Correct abstentions / negatives | Wall precompute median / p95 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 32 Tk test frames, 232 queries | Shipped OCR + name matcher | 73/160 (45.6%) | 0/160 | 0/160 | 46/72 | 155 / 211 ms |
| 32 Tk test frames, 232 queries | Contour + cropped OCR | 72/160 (45.0%) | 72/160 | 150/160 | 66/72 | 205 / 343 ms |
| Six real Linux frames, 55 queries | Shipped OCR + name matcher | 17/46 (37.0%) | 0/46 | 0/46 | 9/9 | 156 / 220 ms |
| Six real Linux frames, 55 queries | Contour + cropped OCR | 4/46 (8.7%) | 4/46 | 19/46 | 9/9 | 350 / 494 ms |
| Same six real frames, diagnostic | Shipped matcher, then fixed local contour refinement | 17/46 (37.0%) | 1/46 | 1/46 | 9/9 | 165 / 215 ms including first query |

The strict box numbers are 0 because the OCR path produces glyph boxes, not control boxes; this measures the current path's fitness for a box interface, not its accuracy as a text matcher. The shipped test on real apps found 13/20 menu items, 2/12 buttons, 2/4 checkboxes, 0/2 fields and 0/8 icons. It wrongly abstained on 28/46 positives and chose one wrong location. On Tk, it abstained wrongly on 80/160 positives and on negatives correctly abstained for 32/32 absent, 1/8 ambiguous, 5/24 disabled and 8/8 unidentifiable controls.

The first Desktop OCR comparison went from 73/160 (45.6%) on generated Tk to 17/46 (37.0%) on real, a drop of 8.7 points. Generated native alone was 57/80 (71.3%), a 34.3-point gap to real. These are two applications, English only, 55 queries, an observed cohort difference rather than a universal transfer estimate; target types and query difficulty differ. No claim of live-app accuracy from generated screens.

### Close the contour replacement and refiner

- Independently developed crop OCR delivered 72 strict boxes on Tk but lost real safe-center performance: 45.0% generated to 8.7% real, a 36.3-point drop, or 28.3 points worse than shipped on the same real captures.
- Two different bottlenecks: Galculator tiled controls had 12/12 real button proposals but only 4/12 selected. That's a selection failure. Flat menu rows and shared toolbars in Mousepad did not have distinct contour candidates at all: 5/20 real menu proposals across both apps and 0/2 fields. The menu overlay visibly merges adjacent rows; the find toolbar became one strip. It's a segmentation failure, not a global size threshold. [Merged contour evidence](evidence/mousepad-contours.png).
- Confining contours to the pixels around shipped glyph hits refined only 1/17 of the original safe selections to a strict box, without losing safe hits, and no threshold was retuned. The one conversion was Galculator's AC button. [Refinement evidence](evidence/galculator-refinement.png). Do not replace shipped OCR or add this refiner.

## Menu bands, diagnostic on the same six captures

| Method | Menu proposals / 20 | Safe center / 20 | Strict / 20 | Important timing |
| --- | ---: | ---: | ---: | --- |
| Contour + cropped OCR | 5 | 0 | 0 | 350 ms median, 494 ms p95 per screenshot (all 6) |
| Vertical ink projection + whole-montage OCR | 12 | 2 | 2 | 223 ms median, 227 ms p95 CPU on the two popup frames |
| Vertical and horizontal bands, isolated per-band OCR, shipped name matcher | 20 | 18 | 18 | 495 ms median, 1,101 ms p95 per screenshot (all 6) |

The vertical method produces 12/12 actual popup boxes, with eight top-menubar controls out of scope. One visual band per item fixes Mousepad's Find Next, Find Previous and Find and Replace overlap, yielding three IoU 1.00 boxes instead of one shared contour. Per-band recognition with the shipped name matcher selected 10/12 popup rows (7/7 Mousepad, 3/5 Galculator) and 8/8 menubar items with the axes transposed. It had two wrong abstentions and no wrong menu selections. The other 35 queries are not evidence for menu performance. The PNGs show [merged contours](evidence/mousepad-contours.png), [popup bands](evidence/mousepad-bands.png), [matched popup](evidence/mousepad-matched.png) and [horizontal menu strips](evidence/mousepad-menubar.png). This diagnostic establishes a usable segmentation route, not a Windows accuracy finding or a default change. Validate with fresh apps and lower recognition latency before a release. No change to the icon-only reference of 0/48 Tk and 0/8 real.

## Multilingual GTK comparison

540 actual GTK raster captures across 12 families were frozen. Six untouched families provide 270 listed held-out screenshots; this measured comparison uses a predetermined 30-screen subset and 190 queries (135 positives). Each language has six screens and 27 positive queries. Cell format: safe center / strict top-1; median wall per screenshot before query.

| Held-out language (27 positives each) | Shipped English | OCR + Unicode/Indic packs | Contour + cropped OCR | TinyCLIP ranker |
| --- | --- | --- | --- | --- |
| English | 1 / 0; 142 ms | 1 / 0; 255 ms | 3 / 3; 202 ms | 2 / 2; 181 ms |
| Hindi | 0 / 0; 223 ms | 2 / 0; 196 ms | 10 / 10; 179 ms | 1 / 1; 175 ms |
| Hindi-English | 3 / 0; 130 ms | 5 / 0; 203 ms | 8 / 8; 217 ms | 0 / 0; 225 ms |
| Telugu | 0 / 0; 468 ms | 5 / 0; 247 ms | 9 / 8; 271 ms | 0 / 0; 174 ms |
| Telugu-English | 1 / 0; 146 ms | 2 / 0; 267 ms | 8 / 7; 263 ms | 0 / 0; 231 ms |

Held-out role breakdown by method. Each cell is proposal hits, safe centers, strict top-1; per-query median CPU including screenshot work.

| Role | Positive queries | Shipped English | Unicode/Indic OCR | Contour + crop OCR | TinyCLIP |
| --- | ---: | --- | --- | --- | --- |
| Button | 60 | 0, 3, 0; 144 ms | 1, 10, 0; 229 ms | 57, 31, 31; 229 ms | 57, 1, 1; 218 ms |
| Checkbox | 5 | 0, 0, 0; 138 ms | 0, 0, 0; 252 ms | 0, 2, 0; 232 ms | 0, 0, 0; 223 ms |
| Text entry | 5 | 0, 0, 0; 138 ms | 0, 0, 0; 252 ms | 5, 5, 5; 232 ms | 5, 1, 1; 223 ms |
| Icon only | 35 | 0, 0, 0; 134 ms | 2, 0, 0; 231 ms | 30, 0, 0; 202 ms | 30, 0, 0; 217 ms |
| Menu | 15 | 0, 2, 0; 163 ms | 0, 5, 0; 260 ms | 0, 0, 0; 207 ms | 0, 0, 0; 165 ms |
| Shape | 15 | 0, 0, 0; 128 ms | 1, 0, 0; 216 ms | 15, 0, 0; 207 ms | 15, 1, 1; 220 ms |

The crop method's robustness rows on this GTK subset: correct abstention on 30/30 absent, 5/5 unqualified duplicated, 10/10 covered by popup/tooltip and 5/5 clipped-unidentifiable. It falsely selected all 5 disabled controls, found 8/10 qualified duplicate centers, 0/5 visible clipped centers, and 0/15 open-menu centers. Localization gains don't transfer into deployment approval. The Unicode tokenization fix enables Indic names but alone does not solve disabled-state detection, English-only OCR, semantic localization or recognition of icons.

TinyCLIP used identical contour proposals, but reported only 3/135 strict hits, no icon hits, 15 wrong positive selections and 6 unsafe negatives on this GTK subset. A generic compact image/text ranker was not enough to name visible controls reliably.

## GoClick: closed

On the same 6 English GTK held-out screenshots (38 queries), GoClick correctly pointed at 16/27 present controls, returned a point for all 11 negative queries including all 6 absent targets, and took 4.82 s median to the first query (5.03 s p95). The checkpoint has no calibrated target-confidence field. The minimum of the two emitted coordinate-token softmax values is a debugging score, not such a field. In this subset it ranked true hits above absent false hits with pairwise AUROC 0.979; a post hoc threshold above all absent scores would retain 15/16 hits on that same data. Counting all false choices (wrong controls, absent, obscured, disabled, ambiguous) rejects this gate: the strongest false score 0.815 exceeded the strongest true score 0.808; a threshold removing every measured false choice keeps 0/16 true hits. No real-grounder or Indic-grounder accuracy is claimed. Do not ship a bare argmax or put a cosmetic confidence threshold in front of it.

## Denominator clarification

The **48 generated Tk icon-only queries** and the **8 real Linux icon-only queries** are two separate fixture indices. On the real 8, shipped English OCR (`2df1eb8` resolver through `d747c81` evaluator), contour + cropped OCR (`d747c81`), and actual Unicode resolver plus eng+hin+tel (`b6683bc`) each hit **0/8**. The original 0/48 shipped result applies to Tk, not real captures. See [Indic results](INDIC-RESULTS.md) for the follow-up and separate cohorts.
