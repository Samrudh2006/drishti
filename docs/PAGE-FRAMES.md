# The page's frames

Every picture of Drishti on the landing page is a photograph of a real Windows
desktop, taken by a Windows runner while the product was running on it. There is
no compositing step: the pill in a frame is the pill's own window, painted by
`src/drishti/pill/draw.py` from the session's own events, and the text in the
window beside it is there because the product typed it.

`scripts/ci/windows_page_shots.py` takes them, and
`.github/workflows/windows-engine.yml` runs it in the `page-shots` job, which only
runs when the workflow is dispatched with `page_shots=true`. The job uploads
`frames-page/` with a `report.md` that says, per frame, what ran, what the window
held, what the pill showed, and why a frame is missing when it is.

**Unexecuted off Windows.** The script refuses to run anywhere else (`sys.platform
!= "win32"` exits 2), so nothing in it is exercised on a Linux box. What *is*
checked on any machine is the content it is asked to photograph: the plan the
engine will show, the split that queues the second and third instructions, and
the pill state built from both - `tests/test_page_hero.py`.

## The hero

| | |
|---|---|
| desktop | 1440x900 (`Set-DisplayResolution`), down from 1920x1080 |
| why | the pill is 420px wide at 100% scale: 22% of a 1920 frame and 29% of a 1440 one, so it reads as a product rather than a widget; the frame is shown at the 1440 the page uses, so it is one to one and nothing is resampled; and 16:10 is the shape of the laptop panel the photo goes into, so the page does not squeeze it |
| window | one real Notepad, four lines typed by the product, one line per `type` step with a real Enter between them |
| typed | `release notes, draft` / `the pill shows the plan` / `then the queue behind it` / `next: the hand-run` |
| plan | the engine's own preview, shown before acting and approved by the harness: 8 steps (open, then type/Enter three times, then the fourth line) |
| queue | one instruction - "open Notepad, then type the release notes, then save them as notes.txt" - which the engine's splitter turns into three tasks; the first runs, two wait, and the pill's row reads "then 2 more · next: type the release notes" |
| shutter | not a sleep: it fires on the moment the last typed line is in Notepad, which is the only moment the frame can hold text, a running plan and a waiting queue at once |
| watermark | both hosted Windows images boot with test signing on and the shell paints a test-mode block in the bottom-right of the desktop. It is desktop text, so a real window in front of it hides it: the run locates the block in a baseline frame taken before anything opens, places Notepad to reach that corner (not maximised, desktop still visible), and then re-reads the saved frame's block and reports how many of its pixels changed. Nothing is cropped, painted or retouched |

If `Set-DisplayResolution` fails on the runner the job continues at the default
resolution and the report's first line says which desktop it actually got, so a
frame is never labelled with a size it was not taken at.

The report also prints the display scale the runner ran at: the system DPI, the
factor Windows applies on top of a 100% layout, whether this process is DPI aware,
and so whether the pill's 420px is drawn at 420 physical pixels or stretched to
420 times that factor. A 125% runner would change the pill's size in the frame, and
that is a line in the report rather than something to notice in the picture.

## What an outside tool can and cannot confirm

Each frame is read back by two tools that share no code: the actor, through our own
ctypes calls, and `pywinauto` (BSD 3-clause, pinned in the `uia` extra), which has no
stake in this product. The report carries both readings as `outside:` and
`outside_pill:`, and a frame fails when the two disagree - a disagreement is worth
more than either reading alone.

**The window's text is confirmed from outside.** Notepad's edit control is a standard
one, so `pywinauto` reads the same characters we say the product typed.

**The pill's window is.** The first run with the outside tool on it reported
`outside_pill: DrishtiPillWindow at (510,622) 420x166` - a second library, with no
stake in this product, finding the pill's own window class on a real Windows
desktop at the size and place the run expects.

**The pill's contents are not, and cannot be.** The pill paints its own surface and
exposes no automation providers, so an outside tool sees the window - its class,
`DrishtiPillWindow`, and its geometry - and nothing inside it. What is confirmed
from outside is that the window exists at the size and place the run expects. What
the pill shows is the product's own report of its state, checked against the task
lines by `tests/test_page_hero.py` and by the per-frame tick check in the script,
not by a second tool. Nobody should read a green frames run as an outside
confirmation of the pill's pixels.
