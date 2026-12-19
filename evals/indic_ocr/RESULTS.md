# The numbers

Measured 2026-12-20 with the frames in `frames/` (GTK 3.24, Noto fonts, 1024x640, each
frame re-encoded at JPEG quality 70 before it is read), tesseract 4.1.1, and the three
packs in `src/drishti/structure/tessdata/` (tessdata_fast, Apache-2.0). 54 control names
per track. Reproduce with:

    python evals/indic_ocr/run.py

`ms` is the wall time of one frame's read, including the second pass a Telugu-configured
copy makes on a screen with no Telugu letters.

## The headline

| track | 15 pt before | 15 pt after | 11 pt after | 9 pt after |
| --- | --- | --- | --- | --- |
| `te` Telugu | 0/54 matched | **51/54** | 29/54 | 23/54 |
| `hi` Hindi | 0/54 | **51/54** | 51/54 | 37/54 |
| `te-en` mixed | 26/54 | **54/54** | 45/54 | 37/54 |
| `hi-en` mixed | 23/54 | **52/54** | 47/54 | 47/54 |
| `en` English | 50/54 | **50/54** | 48/54 | 47/54 |

Three things to read off it:

1. **Zero was the pack, not the product.** With the packs in the build and the language
   taken from the request, Telugu and Hindi go from 0 of 54 to 51 of 54 at a 15 pt label.
   The English pack never produced Indic text for the matcher to match; nothing was wrong
   with the matcher for these names.
2. **English pays nothing in accuracy.** 50 of 54 matched before, 50 after, at every size;
   the same two heading collisions ("Help" against the heading "Help centre") are in both.
   That is only true because a frame with no letters in the requested script is handed to
   the English pack; without that rule the Telugu-configured copy lost 2 of 54 at 9 pt.
3. **Label size is the next ceiling, and it is Telugu's.** Hindi holds 51 of 54 at 11 pt
   and 37 at 9 pt; Telugu drops to 29 at 11 pt and 23 at 9 pt. Telugu's glyphs carry more
   marks per em, so the same frame at the same point size is a harder read. A number for
   "can it read Telugu" without a size is not a number.

## Reading versus matching

`read` is the ceiling on `matched`, and the gap between them is the matcher's share of the
failure:

* Telugu 15 pt: read 52, matched 51. Hindi 15 pt: 52 and 51. Mixed 15 pt: 54 and 54. So on
  the Indic tracks the reader is the constraint and the matcher costs at most one name.
* English: read 54, matched 50, at every configuration and every size. The four-name gap
  is the matcher, not the reader, and it predates this change: two headings that contain
  the name being asked for win the score. It is the same on the shipped build.
* The one `wrong` on the Indic tracks is the same heading collision: "సహాయం" (Help) picked
  the heading "సహాయ కేంద్రం" (Help centre) instead of the button.

So: **the packs are a floor, not a ceiling.** At 15 pt, 51 of 54 is what this reader gives
once the script is available; at 9 pt it is 23 of 54, and the answer there is a larger
capture or the enlarge-and-read-again path, not another pack.

## Cost

* A screen with Telugu letters: one read at `tel+eng`, about 1.5x the English-only time
  (305 ms against 212 ms for a 1024x640 frame).
* A screen with no Telugu letters, on a copy set up for Telugu: two reads (the requested
  packs, then English), about 2.5x (531 ms against 212 ms). That is the price of the
  English numbers above and it is paid only when the tree has already failed.

## Every row

| track | size | configuration | read | matched | wrong | declined | ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| en | 9pt | after | 51/54 | 47/54 | 2 | 0 | 459 |
| en | 9pt | after-english | 51/54 | 47/54 | 2 | 0 | 175 |
| en | 9pt | before | 51/54 | 47/54 | 2 | 0 | 177 |
| en | 11pt | after | 52/54 | 48/54 | 2 | 0 | 460 |
| en | 11pt | after-english | 52/54 | 48/54 | 2 | 0 | 182 |
| en | 11pt | before | 52/54 | 48/54 | 2 | 0 | 183 |
| en | 15pt | after | 54/54 | 50/54 | 2 | 0 | 531 |
| en | 15pt | after-english | 54/54 | 50/54 | 2 | 0 | 212 |
| en | 15pt | before | 54/54 | 50/54 | 2 | 0 | 212 |
| hi | 9pt | after | 38/54 | 37/54 | 1 | 0 | 312 |
| hi | 9pt | after-english | 0/54 | 0/54 | 0 | 6 | 169 |
| hi | 9pt | before | 0/54 | 0/54 | 0 | 6 | 169 |
| hi | 11pt | after | 52/54 | 51/54 | 1 | 0 | 286 |
| hi | 11pt | after-english | 0/54 | 0/54 | 0 | 9 | 179 |
| hi | 11pt | before | 0/54 | 0/54 | 0 | 9 | 176 |
| hi | 15pt | after | 52/54 | 51/54 | 1 | 0 | 284 |
| hi | 15pt | after-english | 0/54 | 0/54 | 0 | 9 | 213 |
| hi | 15pt | before | 0/54 | 0/54 | 0 | 9 | 210 |
| hi-en | 9pt | after | 47/54 | 47/54 | 0 | 0 | 477 |
| hi-en | 9pt | after-english | 25/54 | 25/54 | 0 | 0 | 223 |
| hi-en | 9pt | before | 25/54 | 25/54 | 0 | 0 | 221 |
| hi-en | 11pt | after | 48/54 | 47/54 | 1 | 0 | 497 |
| hi-en | 11pt | after-english | 27/54 | 26/54 | 1 | 0 | 235 |
| hi-en | 11pt | before | 27/54 | 26/54 | 1 | 0 | 235 |
| hi-en | 15pt | after | 53/54 | 52/54 | 1 | 0 | 525 |
| hi-en | 15pt | after-english | 24/54 | 23/54 | 1 | 1 | 248 |
| hi-en | 15pt | before | 24/54 | 23/54 | 1 | 1 | 249 |
| te | 9pt | after | 23/54 | 23/54 | 1 | 0 | 344 |
| te | 9pt | after-english | 0/54 | 0/54 | 0 | 9 | 214 |
| te | 9pt | before | 0/54 | 0/54 | 0 | 9 | 213 |
| te | 11pt | after | 30/54 | 29/54 | 1 | 0 | 325 |
| te | 11pt | after-english | 0/54 | 0/54 | 0 | 8 | 219 |
| te | 11pt | before | 0/54 | 0/54 | 0 | 8 | 219 |
| te | 15pt | after | 52/54 | 51/54 | 1 | 0 | 305 |
| te | 15pt | after-english | 0/54 | 0/54 | 0 | 9 | 310 |
| te | 15pt | before | 0/54 | 0/54 | 0 | 9 | 310 |
| te-en | 9pt | after | 37/54 | 37/54 | 0 | 0 | 428 |
| te-en | 9pt | after-english | 22/54 | 21/54 | 1 | 1 | 225 |
| te-en | 9pt | before | 22/54 | 21/54 | 1 | 1 | 225 |
| te-en | 11pt | after | 45/54 | 45/54 | 0 | 0 | 480 |
| te-en | 11pt | after-english | 27/54 | 26/54 | 1 | 0 | 252 |
| te-en | 11pt | before | 27/54 | 26/54 | 1 | 0 | 253 |
| te-en | 15pt | after | 54/54 | 54/54 | 0 | 0 | 536 |
| te-en | 15pt | after-english | 27/54 | 26/54 | 1 | 0 | 270 |
| te-en | 15pt | before | 27/54 | 26/54 | 1 | 0 | 271 |

## What these numbers are not

The screen-element-vision measurement that found 5 of 27 Telugu names used a different
corpus: 30 GTK screenshots, 190 queries, a thin condensed Telugu face. This corpus is not
that one, and its numbers are not comparable to it name for name. What is comparable is
the shape: the same corpus at a smaller label size loses most of the Telugu names
(51 -> 29 -> 23 of 54 as the label goes 15 -> 11 -> 9 pt), so a smaller, thinner drawing is
where a 5-of-27 lives. Both measurements agree on the cause: with no Telugu pack, zero.
