# The listening pill

The surface the user actually looks at. It is drawn from one geometry-and-colour
table (`src/drishti/pill/theme.py`) by one function (`pill/draw.py`), and the
design preview image is that same function's output - so the preview is a picture
of the widget, not an illustration of it.

## The panel

The pill is a panel, not a strip. Its rows are fixed and in a fixed order, so the
same thing is in the same place every time it appears:

| Row | What is in it |
|---|---|
| header | the mark, the product's name, the state in one word, and the settings affordance |
| voice row | the microphone, the line you say or the line it says, and the hotkey as a key badge |
| mode row | the three modes the client can run in, one track with the active one filled, and one line under it saying what that mode does to the machine |
| task | `Now`, the task in the user's words, the elapsed time, Stop, and one row per step |

The panel sits at the **top centre** of the work area, `margin_top` below its top
edge, and its corners are **square**: the spacing separates the rows, not a
radius. The body is opaque rather than 88% ink, because a panel over a window's
title bar must read as its own surface rather than letting the title bar's words
through it.

The rows are laid out by one function, `draw.panel_geometry`, which is also what
the tests read: "the rows do not overlap", "the panel is as tall as it says" and
"the words fit" are questions about data rather than about a screenshot. The voice
row grows by one line when a transcript needs two, because the transcript is the
one line a wrong word has to be visible in, and cutting it to one line to keep a
constant height is the wrong trade.

## States, in the order the user meets them

| State | Header | Voice row | Why |
|---|---|---|---|
| Ready (hold) | `Ready` | `Tell Drishti what to do`, the mic, and the hotkey | the invitation, and the only place a mic mark earns its space |
| Muted | `Ready` | `Microphone muted`, the mic crossed out | the user must be able to see a dead mic |
| Listening | `Listening` | the live waveform, no words | driven by real microphone RMS: silence sits still |
| Heard (confirm) | `Heard you` | the transcript in quotes | the most important line in the UI: a wrong transcript has to be visible before it acts |
| Your turn (say) | `Your turn` | what it says back: a refusal, or a question | never a silent refusal |
| Working (plan) | `Working` | the invitation, dimmed | the task itself is in the `Now` card |
| Stopped | `Stopped` | why it stopped | never a silent disappearance |
| Error | `Something went wrong` | the reason | the reason appears once, not twice |

## The mode row

The three modes are the client's own (`--mode dry-run|background|drive`), and the
row shows the one the run is **actually in**: the session hands its mode to the
pill rather than letting the panel default to a guess. One line under the row says
what that mode means for the person:

| Mode | The line |
|---|---|
| Dry run | It shows the plan and changes nothing. Your screen stays as it is. |
| Background | Keys reach only the app in front. Your pointer stays yours. |
| Drive | It moves the pointer and presses keys itself. Keep off the mouse. |

The row is a **readout, not a control**: the window is click-through by design and
has no message pump, so nothing in the panel can be clicked. A segmented control
that does not respond would be the same false affordance the Stop control already
carries (see below).

## The step list

Each step carries the eye in the phase that matches it - done is the thinking eye,
running the acting eye in the live marigold, a pending step the HOLD eye dimmed,
failed the error eye - because the widget has one vocabulary and the seven marks
are the page's, not a second set of shapes.

The time column is measured, never invented: a finished step shows how long it
took (`0.9 s`), the running step shows the time left when the feed knows it is
about to act (`in 3 s`, in the live colour) or how long it has been running when it
does not, and a step nobody has reached shows nothing at all. A countdown on a step
that has not run is a promise about the future.

More steps than the panel shows are counted (`+4 more`), and instructions waiting
behind the task get their own line (`then 2 more · next: open the calendar`).

## What the panel does not do

- **Nothing animates at rest.** Idle, stopped and error are still pictures: the
  mark's drawing on those is not a function of the clock, so the frame clock does
  not run and an error panel is not repainted thirty times a second. Only the
  thinking sweep, a blink and a catchlight pulse move, and they follow the real
  state.
- **The controls are readouts.** The window is `WS_EX_TRANSPARENT` with no message
  loop, so Stop and the settings gear are drawn but cannot be clicked. Stopping a
  run is Esc twice, as it has always been. Making them real needs a message pump
  and hit-testing (`WM_NCHITTEST` returning `HTTRANSPARENT` outside the controls),
  which is a change to the window, not to the panel.

## The living mark

A round lens with an iris ring, a dark pupil and a catchlight, driven by the real agent state and
never by a timer:

| Agent state | Mark |
|---|---|
| idle | still. No animation at all |
| listening | the lens opens a little and the pupil drifts toward the cursor |
| thinking | the pupil makes a small circular sweep |
| acting | the pupil centres, and blinks once when the action completes |
| error | the pupil contracts and the mark takes a red tint |

Every one of those is a pure function of `(phase, elapsed, cursor)` in
`pill/mark.py`, which is what lets them be tested without a screen: idle is
asserted to be identical at t=0 and t=9, thinking is asserted to sweep at a
constant radius, and a blink is asserted to shut the lens and then reopen it.

## Colour

Every colour comes from the brand sheet through `pill/palette.py`: ink `#151B2B`
(the pill body), cream `#FBF1DE` (text and the marks that must stay legible),
marigold `#E9A13B` (the live listening state), kumkum `#C2402E` (error) and leaf
`#1E5B45` (the lens fill). Nothing is picked by eye, and a test walks every
colour field on the theme and every constant in the preview and fails if one is
not in the palette.

Two of those choices are measured rather than felt, against the ink body:

| Colour | Contrast on ink |
|---|---|
| cream | 15.32:1 |
| marigold | 7.87:1 |
| kumkum | 3.32:1 |
| leaf | 2.16:1 |

So the listening waveform and the listening mark are **marigold**, not leaf: a
3 px bar at 2.16:1 is not readable, and the waveform is information, not
decoration. Leaf keeps the lens, where the cream rim bounds it and leaf against
cream is 7.10:1; the pupil inside it is ink, and the cream iris ring and the
catchlight are the edges that make it read at every size. Thinking and the acting
blink are cream, and error is kumkum.
A test asserts the ratios, so a later "nicer green" cannot quietly come back.

## The window

`pill/win.py` is a layered window with four properties, each a style rather than a
promise:

- **Never takes focus**: `WS_EX_NOACTIVATE`, `SW_SHOWNOACTIVATE`, `SWP_NOACTIVATE`,
  and no call to `SetForegroundWindow` anywhere in the file.
- **Click-through**: `WS_EX_TRANSPARENT` on a layered window, so a click goes to
  whatever is behind the pill.
- **Never in its own capture**: `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`,
  falling back to `WDA_MONITOR` on older builds. This covers every capture path -
  ours, PrintWindow, BitBlt, Desktop Duplication - so the model cannot see its own
  status line.
- **Floats**: `WS_EX_TOPMOST` and `SetWindowPos(HWND_TOPMOST)`.

Per-pixel alpha comes from `UpdateLayeredWindow` with a premultiplied BGRA buffer.
Premultiplied matters: a straight-alpha buffer renders the soft shadow as a grey
halo.

## What is unexecuted

Everything that needs a Windows desktop: `CreateWindowExW`, `RegisterClassW`,
`UpdateLayeredWindow`, `SetWindowDisplayAffinity`, `ShowWindow`, `SetWindowPos`.
The DLL loader is a parameter, so the call sequence, the style flags, the
fallback from `WDA_EXCLUDEFROMCAPTURE` to `WDA_MONITOR`, and the premultiplied
pixel conversion are all tested here on Linux with fake DLLs; the test also
asserts that `SetForegroundWindow` is never called. What remains unproven is only
what Windows does with those calls.

The design preview is at `docs/drishti-pill-design-preview.png`, produced by:

```
drishti indicator --preview docs/drishti-pill-design-preview.png
```

## Where the mark may and may not appear

The mark is the brand. It is drawn by `pill/draw.py` (and `pill/mark.py` for the
living version) into the pill's own capture-excluded window, so it can never appear
in our own screenshots and confuse the next look at the screen.

It is deliberately **not** drawn by `annotate.py`: the ink that goes on the overlay
while explaining is shapes only - circle, box, arrow, underline, label - because an
annotation is about the thing being explained, and a logo in the middle of it would
be noise at the exact moment the user is trying to read the screen. A test asserts
the annotation module draws no mark.

The window icon, the installer's icon and any tray icon come from
`packaging/icons/drishti.ico`, built by `scripts/make_icons.py` from the brand
assets: 16, 24, 32, 48, 64, 128 and 256, with the drawn 16 and 24 frames kept as
drawn rather than downscaled.
