# Indic OCR pack option (design only)

> The matcher had a real Indic bug for otherwise-readable names; fixing it alone does not recover the English-only screenshot fallback, and reading does improve once the Indic packs are installed.

Neither packaging nor runtime routing changes are in this research branch. The `ocr.language()` default in main `2df1eb8`/patch `b6683bc` is `eng`; normal runtime looks for an installed Tesseract executable and documents `DRISHTI_TESSERACT` and `DRISHTI_OCR_LANG`. Merely placing a `traineddata` file beside the app won't make it read Telugu. The language code and usable search path must both be provided.

## Distribution choice

Use the Apache-2.0 [official Tesseract fast data](https://github.com/tesseract-OCR/tessdata_fast) at tag `4.1.0`, with the individual verified hashes in [ASSETS.md](ASSETS.md). The observed build of Tesseract was 4.1.1.

| Pack | Raw bytes |
| --- | ---: |
| `hin.traineddata` (Hindi) | 1,122,751 |
| `tel.traineddata` (Telugu) | 2,769,654 |
| Both | 3,892,405 |
| Both in a separately measured ZIP, Deflate level 9 | 2,160,532 |

The ZIP is a pack-only size, not a total Windows installer size and not a measurement of the project's actual installer compression. Retain ASF licence and any applicable upstream notices with distribution. `tel`, not `telu`, is the measured Tesseract code. Do not bundle an unverified lookalike pack.

- **Preferred Telugu-first distribution:** include the two pinned packs as optional-path data in the Windows build with English and Tesseract's needed config, particularly `configs/tsv`. Use app-owned/readable storage and a scoped per-subprocess `--tessdata-dir` or `TESSDATA_PREFIX`; don't overwrite a user's global Tesseract directory or environment. Verify Windows package contents and fresh offline launch. The compatible OCR binary/dynamic dependencies need a separate source and distribution decision; the language packs are not an engine. Where the binary is not bundled or installed, do not imply that shipping language data enables OCR.
- **Alternative for lean builds:** an explicit one-time download via setup from the pinned public source or a verified mirrored release asset. Verify hash, version and both required files before atomic install; keep last-known-good packs. No fetch on each query and no paid/API dependency. With no network, use present pinned data and installed engine. If one is missing, leave accessibility features working and explain that localized pixel OCR is unavailable; do not fall back to an English lookalike.
- Make a per-language first-run status visible: `eng` available, `tel` available, `hin` available. Check the exact executable, data directory, actual listed languages and one TSV smoke read; language files alone are insufficient because missing TSV configuration can result in plain text and a misleading empty table.

## Language routing and refusal

Keep English requests on `eng` only. For target names containing Telugu/Devanagari letters or digits, route according to the actual target wording and supported installed packs, not the screen's locale. Evaluate targeted `tel+eng` and `hin+eng` ordering on fresh real bilingual screens before adopting it; the benchmark Indic OCR arm ran `eng+hin+tel`, not those narrower combinations. Routing does not translate a user query into a localized label.

Keep the existing conservative confidence floor: normal untrusted OCR pixels cannot authorize an action, and a language-level confidence score is not an enabled-state signal. Don't rely on Tesseract orientation/script detection on sparse screenshots; Drishti's current reader documents why it abstains on this input. Use script evidence from the named target and the candidate label returned by OCR. If expected script is missing from the candidate label, confidence is below the floor, the label is ambiguous, or a requested region cannot be confidently identified, abstain with a reason and never choose another label to bypass the refusal. Explicitly keep the join-control printability issue separate from this packaging change; don't solve it by lowering the global confidence floor. Test screen readers and ordinary text input independently from research OCR.

## Why not enable every pack for English?

Configuration and commit were isolated in actual `b6683bc`, both modes on one CPU thread and the same queries. The four-strata research report mirrors the same tokenizer, but the rows here were run directly against the patched resolver.

| Frozen English cohort | `eng` only, actual b6683bc | `eng+hin+tel`, actual b6683bc |
| --- | --- | --- |
| Generated GTK, 54 test frames / 342 queries | 33/243 safe centers, 141 / 169 ms wall median/p95, 0/9 unqualified duplicate selections | 31/243 safe centers, 242 / 299 ms, 3/9 unqualified duplicate selections |
| Real Linux, 6 recorded frames / 55 queries | 17/46 safe centers, 157 / 217 ms wall median/p95 | 17/46 safe centers, 374 / 666 ms wall median/p95 |

The English generated test is not evidence of a universal loss of two selections, but latency got worse on both small cohorts while accuracy did not improve. Preserve the current English route for English queries. For real Indic validation, freeze novel app families with both enabled and genuinely disabled controls, query by eye, identify templates and record per-query latency before considering the guarded crop path as a production change.
