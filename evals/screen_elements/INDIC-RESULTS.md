# Indic screen OCR: frozen measurements and blockers

This was an offline, research-only comparison. No pack, resolver, release, or menu behavior changed in the production project. The underlying corpus is generated GTK saved at manifest `611658b2fd495365194a68198149131dbb1efcc57f6839fac0c43904887d4cff`. No claim of live-app accuracy from generated screens.

> The matcher had a real Indic bug for otherwise-readable names; fixing it alone does not recover the English-only screenshot fallback, and reading does improve once the Indic packs are installed.

## Separate reproduction: original comparison subset

Each column below was measured on the same predetermined 30 screenshots / 190 questions from the GTK freeze, six screenshots and 27 positive queries of each track. These rows are not pooled with the expanded stratum below.

| Query cohort | Main `2df1eb8`, English OCR and ASCII matcher | Actual `b6683bc`, English OCR and Unicode matcher | `d747c81`, Indic packs and mirror of Unicode patch | Actual `b6683bc`, Indic packs and Unicode matcher |
| --- | ---: | ---: | ---: | ---: |
| Telugu UI | 0/27 | 0/27 | 5/27 | 5/27 |
| Hindi UI | 0/27 | 0/27 | 2/27 | 2/27 |
| Telugu-English UI | 1/27 | 1/27 | 2/27 | 2/27 |
| Hindi-English UI | 3/27 | 3/27 | 5/27 | 5/27 |
| English UI | 1/27 | 1/27 | 1/27 | 1/27 |

The ASCII matcher at `2df1eb8` tokenizes identical Telugu and Hindi titles to no words, even when a caller supplies a perfectly readable title. Patch `b6683bc` fixes that and preserves combining signs. With the identical actual patch in both OCR arms, English-only still emitted no useful Indic screen labels on the inspected samples. Hebrew, Tamil and other scripts are not benchmarked here. The reader also has a distinct ZWNJ issue: its printability filter rejects words containing ZWNJ, which is a legitimate part of some displayed names such as Telugu Download; not established as the dominant cause of zero or swept into the tokenizer fix.

For screenshot recognition, pack support is the first requirement for reach. Unicode matching is needed once the reader emits the label. Full-frame Indic OCR can still miss a word or put text in the wrong place. In a direct sample of four Indic interface frames, the English pack did not clear the current threshold on any; all three packs returned some usable text on three, not all the required control labels. The model didn't fail because the supplied Telugu typography was unreadable to the eye.

## Expanded original freeze: all 216 Indic-bearing test frames

54 untouched-by-training frames per UI track, 216 total and 1,368 queries. Mixed UI rows below count **only the Indic-name queries**, not the English questions on those same screens. Telugu/Devanagari detection is by target letters or digits, not screen language, subtitle, accessibility properties, or the corpus label. English always takes the English-only path in the crop experiment. The b6683bc-equivalent tokenization in the research harness was verified against the actual patch on the original subset. Scoring commits: `144e2ad` for pure OCR, ungated pure crop and pure hybrid; `fe571fa` for the guarded runs and all mixed runs. Safe center is a pointing hit; strict requires IoU >= 0.5 and a safe center. A center-only hit is not a wrong click.

| Frozen track | English pack + Unicode, safe | eng+hin+tel full-frame, safe | Indic-only crop, ungated safe / strict | Indic-only crop, guarded safe / strict | Guarded: cold wall median / p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Telugu names on Telugu UI | 0/243 | 28/243 | 83/243 / 77/243 | 83/243 / 77/243 | 252 / 328 ms |
| Hindi names on Hindi UI | 0/243 | 26/243 | 65/243 / 65/243 | 65/243 / 65/243 | 170 / 278 ms |
| Indic names on Telugu-English UI | 0/162 | 10/162 | 56/162 / 50/162 | 56/162 / 50/162 | 263 / 326 ms |
| Indic names on Hindi-English UI | 0/162 | 12/162 | 43/162 / 43/162 | 43/162 / 43/162 | 214 / 334 ms |

At `144e2ad`, the diagnostic recall-first hybrid (exact Indic full-frame read first, then contour OCR only for unresolved Indic queries) had Telugu 100/243 safe, **66/243 strict**, and Hindi 85/243 safe, **59/243 strict**. It added wrong positive selections and retained the disabled failure, at 555/1,033 ms and 384/492 ms cold median/p95 respectively. It is not the guarded candidate and was not rerun as one.

### Guard decisions, reported separately

The guarded candidate is the direct crop, not the hybrid. At `144e2ad`, the worker read the muted Delete label exactly; text cannot distinguish it from an enabled label. The corpus renderer knows widget state, but no such flag is passed to the pixels-only detector. Contrast is a visual proxy, not actual disabled-state recognition. Train-family interior contrast measurement (the mean of the 16 strongest linear luminance contrast ratios against the crop's median background): enabled 10.86–16.86 in 180 text buttons, disabled 3.76–6.83 in 45. `fe571fa` freezes a cutoff of 8:1 inside the train interval. As a transfer check within the generated palette family, the 90 enabled and 45 disabled test-family labels fell into the same ranges. The configured synthetic palettes are not evidence this gap exists on low-contrast or remote desktops. A detector should decline with a reason, never click another control to evade a refusal. Test frames were examined for diagnosis; the additional guard run is not a blinded evaluator or real-app trial.

For the one unqualified Telugu duplicate false selection, both outlined controls survived proposal generation but only one copy of the label survived OCR. An independent shape similarity check on cropped ink prevents the sole-surviving OCR string from authorizing a choice, without accessing ground truth. Ordinal choices are checked against visibly similar proposals instead of trusting the only decoded string.

| Indic-name track | Disabled wrong, ungated to guarded | Unqualified duplicate wrong, ungated to guarded | Guarded wrong positive locations | Guarded wrong refusals / enabled positives | Extra enabled refusals among previously correct crop hits |
| --- | ---: | ---: | ---: | ---: | ---: |
| Telugu | 9/9 → 0/9 | 1/9 → 0/9 | 0/243 | 160/243 | 0/83 |
| Hindi | 4/9 → 0/9 | 0/9 → 0/9 | 0/243 | 178/243 | 0/65 |
| Telugu-English, Indic names | 9/9 → 0/9 | 0/9 → 0/9 | 0/162 | 106/162 | 0/56 |
| Hindi-English, Indic names | 4/9 → 0/9 | 0/9 → 0/9 | 0/162 | 119/162 | 0/43 |

At `fe571fa`, guarded absent and occluded negative queries had no false choices in these four cohorts. English-label query output equality within both mixed tracks was exact (81 each) versus the English-only arm at the same commit. The unchanged English branch still chose the wrong positive location twice on Hindi-English; don't attribute those to the Indic guard or imply the whole product had zero wrong selections.

### Where errors occur

| Track, same positives | Full-frame packs: no nearby glyph / different nearby text / matching lost after exact label / no rendered text | Guarded crop: missing proposal / empty or wrong reading / matching lost after exact label / no rendered text |
| --- | --- | --- |
| Telugu | 114 / 11 / 0 / 90 | 36 / 34 / 0 / 90 |
| Hindi | 113 / 14 / 0 / 90 | 42 / 46 / 0 / 90 |
| Telugu-English, Indic names | 74 / 6 / 0 / 72 | 12 / 22 / 0 / 72 |
| Hindi-English, Indic names | 67 / 11 / 0 / 72 | 18 / 29 / 0 / 72 |

These are mutually exclusive diagnostic misses, not a general model error taxonomy. Full-frame OCR does not output control proposals, so “no nearby glyph” cannot be separated into a control-outline failure versus a reading failure with this adapter. Crop failures count a missing rectangle at IoU 0.5; if geometry was available, the scorer checks whether recognized text matches the true label, using truth only on the scorer side. Strong gains persist when restricted to visible-text targets: guarded 83/153 Telugu, 65/153 Hindi, 56/90 Telugu-English and 43/90 Hindi-English. Those denominators deliberately exclude textless icons/shapes, not disabled/negative abstention reports.

Geometry is relevant, but of 36 Telugu missing proposals, 27 were menu targets excluded from further work, leaving 6 buttons and 3 checkboxes. Of 42 Hindi missing proposals, 27 were menus, leaving 6 buttons and 9 checkboxes. Except for deferred menus, reading is now the larger actionable category. No icon or menu algorithm tuning was performed in this phase; run fresh native Indic and Windows controls for external validation before changing thresholds or shipping.

## Icon denominator correction

The held-out generated Tk index is **48 icon queries**. The real Linux index is **8 icon queries**. They are not interchangeable. On the real eight, main `2df1eb8` with shipped English OCR measured through `d747c81` hit 0/8; `d747c81` contour + cropped OCR hit 0/8; actual `b6683bc` Unicode + eng+hin+tel full-frame OCR hit 0/8. The original generated Tk 0/48 shipped result remains a generated result only. No real Indic icon result was measured here.

Packaging choices and the English regression are in [INDIC-PACKAGING.md](INDIC-PACKAGING.md).

## Real applications: first validation, and it does not transfer

Four screens from **two** real applications in their real partial-translation state, hand-labelled by visual inspection before any detector ran: Mozilla Firefox ESR 128.14 (Telugu settings, Hindi search) and LibreOffice Writer 7.3.7 (Telugu, Hindi), official builds in isolated offline profiles with their own official Telugu and Hindi localization. Both are genuinely partly translated: Indic chrome with real English strings left inside it (Styles, Table, Form, Default Paragraph St, Import Data). 40 positive targets, 5 negatives, frozen manifest `7072e13241e62a957b85c09a90c914ab1aad8dc7e2448a65f0afdfe898e17858`. Frames stay out of the repository; provenance and licences are in the capture `DATA-LICENSES.md` recorded with the freeze.

| Route at `fe571fa` | Safe center | Strict | Wrong positive | Disabled wrong | Refused |
| --- | ---: | ---: | ---: | ---: | ---: |
| Shipped English-only OCR (`ocr`) | 0/40 | 0/40 | 0/40 | 0/1 | 40/40 |
| All-pack full-frame Unicode (`ocr-unicode`) | 8/40 | 2/40 | 17/40 | 1/1 | 15/40 |
| Guarded Indic crop (`indic-crop-safe`) | 2/40 | 0/40 | 1/40 | 1/1 | 37/40 |

Indic-name subset of the guarded route: 0/15 Telugu, 2/15 Hindi. The generated 83/243 and 65/243 do not carry over. The accurate-looking full-frame route is the unsafe one here: 17 of 40 real positives got a wrong selection.

**The guard is not validated on real frames.** It selected the one genuinely disabled control present (1/1), against 0/9 on generated. The 8:1 luminance cutoff was frozen from the generated palette family, and real Firefox and LibreOffice chrome does not share that palette. Generated separation is not a general disabled-state detector, and this is the measurement that shows it.

**English inside Indic chrome routed correctly and found nothing.** All 11 English-name queries on those screens took the English route; none entered the crop route. Neither route found any of the 10 English positives, so the routing rule is clean and the accuracy is not.

Real misses are dominated by geometry and reading: of the guarded crop's misses, 21 were missing control proposals and 6 were empty readings. Forty positives across four screens is small and hand-marked: enough to falsify the generated numbers, not to estimate real accuracy. Nothing was tuned on these frames.
