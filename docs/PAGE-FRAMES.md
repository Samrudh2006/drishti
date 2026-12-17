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
| desktop | 1600x900 (`Set-DisplayResolution`), 1440x800 if the runner refuses that mode |
| why | the laptop panel in the photograph is 1756x982, which is 1.7878; 1600x900 is 1.7778, six tenths of a percent off, so the capture maps onto the panel without being stretched, and 1440x800 (1.8000) is the fallback rather than 1440x900 (1.6000), which is eleven percent off and shows in the pill and the taskbar. The pill is 420px wide at 100% scale, 26% of a 1600 frame, so it reads as a product rather than a widget |
| window | one real Notepad at the size Windows gave it, moved to the upper left, with four lines typed by the product, one line per `type` step with a real Enter between them. The panel keeps the product's own position, centred at the top of the work area, one margin below its top edge, and the Explorer window's left edge is placed clear of it: the thing that hides the watermark must not be the thing that clips the product's own panel |
| typed | `release notes, draft` / `the pill shows the plan` / `then the queue behind it` / `next: the hand-run` |
| plan | the engine's own preview, shown before acting and approved by the harness: 8 steps (open, then type/Enter three times, then the fourth line) |
| queue | one instruction - "open Notepad, then type the release notes, then save them as notes.txt" - which the engine's splitter turns into three tasks; the first runs, two wait, and the pill's row reads "then 2 more · next: type the release notes" |
| shutter | not a sleep: it fires on the moment the last typed line is in Notepad, which is the only moment the frame can hold text, a running plan and a waiting queue at once |
| pill panel | `shot-07-pill-panel.png`: the panel at rest - header, voice row, mode row and the line that says what the mode does - painted by the product's own renderer into its own window on the same 1600x900 desktop. No task ran for this frame and the report says so; the mode it shows is the one the harness asked the brain for |
| watermark | both hosted Windows images boot with test signing on and the shell paints a test-mode block in the bottom-right of the desktop. It is desktop text, so a real window in front of it hides it: the run locates the block in a baseline frame taken before anything opens, opens a real Explorer window on a real folder, places it over that corner and keeps it out of the shutter's minimising. The check asks two questions and answers each with the thing that can answer it. Whether a real window is in front of the block comes from `window_covers()`, read from Windows at shutter time, not from the pixels: a dark-themed window over a dark desktop is still a window, and a colour test called exactly that frame 80% covered and failed it. Whether any of the watermark is still legible comes from the saved frame: the watermark's own letters, found as the bright pixels of the baseline block, must not still be text-bright against the frame's own background. A pixel-for-pixel comparison against the baseline is not the check, because the desktop colour can move between the two frames - it moved from (38,40,44) to (50,52,56) once - and every pixel "changes" while the words stay on screen. The block is inside the picture the page ships rather than outside it: mapped through the panel's corners it lands at (1730,1062)-(1930,1150) of the 2280x1847 asset, about nine pixels a line at the 678px the hero is shown at, so it has to be covered in the frame and cannot be cropped away. Nothing is cropped, painted or retouched |
| icons | the runner's own launchers down the left edge are hidden the way the shell hides them: HideIcons for the next session, and the toggle sent to the window that really owns the icon view (Progman on some builds, a WorkerW on others). Whether it worked is read back out of a frame, not out of the registry, and a frame with icons still on the desktop fails the run |
| dpi | the process sets per-monitor DPI awareness before any window exists, so the pill is drawn at the size it lands at and the frame's coordinates are the windows' coordinates. If Windows still reports the pill as stretched by the display scale, the run fails rather than shipping a softened pill |

If `Set-DisplayResolution` fails on the runner the job continues at the default
resolution and the report's first line says which desktop it actually got, so a
frame is never labelled with a size it was not taken at.

The report also prints the display scale the runner ran at: the system DPI, the
factor Windows applies on top of a 100% layout, whether this process is DPI aware,
and so whether the pill's 420px is drawn at 420 physical pixels or stretched to
420 times that factor. A 125% runner would change the pill's size in the frame, and
that is a line in the report rather than something to notice in the picture.
