# Drawing a picture in a paint app

His ask, word for word: "Nenu ippudu paint open CHESI mawa oka donkey image veyyi ante em chestadi / Alanti intelligence add avvali" (Dec 18, 22:45). Open Paint and put a donkey on the canvas - not a scribble, and not a plan a model invented.

A planner cannot answer that one. Where a donkey's ear goes is a hundred coordinates, and a model that guesses them draws something that is not a donkey. So the decision lives in code, in `src/drishti/paint.py`, and the lines that carry it out are the ones every client already draws.

## What it decides

Two things, and only these two.

**What to draw.** A subject named in the sentence becomes a figure: a set of strokes in a unit square, so the same drawing fits any canvas. Four figures are in the tree, each ours, each drawn as line art because a filled shape needs a fill tool and a brush width we do not own on someone else's canvas:

| Figure | Answers to |
|---|---|
| donkey | donkey, ass, burro, gadidha, gaadida, గాడిద, गधा |
| cat | cat, kitten, pilli, billi, పిల్లి, बिल्ली |
| house | house, home, illu, ఇల్లు, घर |
| star | star, nakshatram, చుక్క, तारा |

A subject outside those four is not guessed at: `paint.request()` returns None and the sentence goes to the planner as it always did. Drawing the nearest thing we have and calling it a dragon would be worse than saying nothing.

**Where.** The page is found in the captured pixels, not assumed from the window size: the biggest rectangle in the picture that is one flat colour throughout. The colour is read from the picture, so a dark page is a page too - the classic X11 paint app's own new canvas is black. The figure is then fitted inside that rectangle with its aspect kept and an 8% margin, and centred.

## The lines it writes

One `drag` per straight piece of every stroke:

```
drag 512 348 561 316
drag 561 316 623 305
...
```

Nothing new reaches the wire: `drag` is a verb the client, the safety gate and the sink have carried since the vendored tree. That is why the budget is 36 strokes and not more. A `drag` is one desktop action and the cap is 40 in any 60 seconds (`engine/limits.py`), so 36 leaves room for the `open` that put the app on screen and a click on a colour. Two figures asked for inside one minute is the one case this does not cover: the second is cut off at the cap, and the check below says so from the pixels rather than reporting a half-drawn animal as done.

## How it checks itself

The verdict comes from two captures, not from the acknowledgements. A pixel counts as this drawing's ink when it was the page's colour before and is not after. Each planned segment is then sampled along its length and has to find ink within 5 pixels of it, and the box the ink landed in has to agree with the box the plan drew. So a scribble somewhere on the canvas does not pass for a donkey, and neither does half a donkey.

The check has to be able to fail, and the proof script makes it fail on purpose: it runs the same check against the unchanged capture and requires a refusal. A check that cannot fail is not a check.

## In the session

"paint open chesi donkey veyyi" is answered without a model: `Session.paint_request()` recognises it, and `run_paint` opens the app, waits for a frame that has a page in it, plans the drawing from that frame's pixels, posts the strokes, waits for the frame after them, and records the task as done, unverified or stopped from what the pixels say. Guide mode never draws, because the lines go through the same gate as any other.

## What it does not do

- **Any subject outside the four figures.** It says nothing and the planner takes the sentence.
- **Colour, brush width, fills, text.** It draws with whatever brush the app has selected. On MS Paint that is a 2-4 px black pencil on white; on xpaint a 1 px black pencil.
- **Undo its own drawing.** The strokes are real input; taking them back is the app's own undo, which is a separate ask.
- **Two figures in one minute.** The action cap, described above.

## Proving it

```
python scripts/ci/paint_donkey.py --report paint-donkey-report.txt
```

It starts the paint app (`mspaint` on Windows, `xpaint` on X11), finds the page, plans the drawing, posts the strokes through the platform's own input backend, and reads the page back. Exit 0 only when every check passed. It writes four captures next to the report: the screen before, the screen after, the page cropped, and the after capture with the planned strokes drawn over it in red, so a reader can see the plan and the result at once.

What has actually run:

- **X11 against xpaint, on a 1280x900 Xvfb screen** - 36 strokes posted in 5.9 s, 36 of 36 strokes found ink on them, the ink box within one pixel of the planned box, and the unchanged-capture check refused as it should. The captures from that run are the ones described above.
- **Windows against MS Paint** - not yet. The `.github/workflows/windows-engine.yml` `paint-donkey` job runs exactly this script on a `windows-latest` runner, and it needs a dispatch on the branch to answer. Until that run is green, the Windows claim is a claim.
