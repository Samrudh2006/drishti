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
| decision | while asking permission: seconds left, the Esc shortcut, and No and Yes |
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
| Permission (confirm) | `Waiting for you` | the exact action and control, with clickable No and Yes below | it never runs without a fresh Yes to that control |
| Your turn (say) | `Your turn` | what it says back: a refusal, or a question | never a silent refusal |
| Working (plan) | `Working` | the invitation, dimmed | the task itself is in the `Now` card |
| Stopped | `Stopped` | why it stopped | never a silent disappearance |
| Error | `Something went wrong` | the reason | the reason appears once, not twice |

That table is data, not prose. `pill.model.STATES` names the same nine rows in the
same order, `PanelState.model()` builds each one, and `tests/test_pill_states.py`
parses this table, checks every header word against what the code says, and renders
each state. Muted and Heard are states in the code for that reason: they share a
phase with Ready and Permission, and the difference a person sees is the one this
table prints. A state here that nothing can build fails that test rather than being
kept for the look of the table.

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

The mode row is a readout, not a control. During a permission question the pill
accepts clicks on No or Yes without taking keyboard focus from the target app.
When there is no question, the window remains click-through.

## The step list

Each step carries his drawing for the state it is in - done is his settled lid,
running his arc above the lid, a pending step his eye at rest dimmed, failed his
red-rust rim - because the widget has one vocabulary and the seven drawings are the
page's, not a second set of shapes.

The time column is measured, never invented: a finished step shows how long it
took (`0.9 s`), the running step shows the time left when the feed knows it is
about to act (`in 3 s`, in the live colour) or how long it has been running when it
does not, and a step nobody has reached shows nothing at all. A countdown on a step
that has not run is a promise about the future.

A row can also carry one sentence under it, in the same dim type: a failed step's
reason, or - in Background mode - how the step reached the app, from the client's own
report ("no pointer moved" or "took the mouse: the app ignored posted text"). The
note is a fact about the row, not a second state: the row keeps its mark and its time,
and the note is what stops a person believing their pointer never moved when it did.
A failure's reason wins the line if both exist, because why the run stopped is the
thing to read first.

More steps than the panel shows are counted in steps (`+4 steps`), and the
instructions waiting behind the task get their own line, which is about what comes
next rather than another count of steps (`next: open the calendar · 2 more
queued`).

## What the panel does not do

- **Nothing animates, ever.** Every state of the panel is a still picture, because
  the mark is his artwork and his artwork does not move. The frame clock therefore
  paints only when something the panel draws has changed: a running task's elapsed
  time and countdown change once a second, as does the permission countdown while a
  question is open. An idle, stopped
  or error panel is not repainted at all, and neither is a working one with no task
  in it.
- **Stop and settings are readouts.** Stop the task by pressing Esc twice, including
  when a permission question is open. Use a physical mouse to answer the question:
  simulated mouse input does not count as a person's Yes. After 60 seconds the
  question expires, and nothing runs. A client that cannot display or answer it
  refuses instead. If the named control or focus changes while you answer, Drishti
  does not act.

## The marks

The pill draws Samrudh's own artwork and nothing of ours. The header is his eye on
his white tile, 36px at 100% and 48px at 125%, which are the sizes he named. The
step rows are his seven state drawings, one per state:

| Pill state | His drawing |
|---|---|
| hold | the eye at rest, pupil centred |
| listen | a marigold ring around the iris |
| confirm | the lid lowered, the iris to the right |
| say | the lid half down, the iris brighter |
| plan | an arc above the lid |
| stopped | two bars in the pupil |
| error | a red-rust rim and a broken arc |

A row shows the drawing for the row's own state: the eye at rest, dimmed to 150 of
255, while a step waits; the arc above the lid while it runs; the settled lid when
it finished; the red-rust rim when it failed. Nothing is thickened, darkened or
redrawn. The size is set on the drawing instead of on the square file it sits in:
the file is 506 px square with the eye in a 460 px band, so a 26 px square box drew
the eye 24 by 13 and it read as a bead. The row's box is the eye's own 44 by 26,
which draws it 44 by 24 (the arc 44 by 28), and the row is 30 px tall so the arc
has a pixel clear above and below.

Every one of those is a still picture. Nothing in the mark moves, which is why the
frame clock follows what is drawn rather than the state's name. `pill/mark.py` names
the seven states, maps the pill's phases onto them one to one (`fetch` borrows the
working arc, because a download is work in flight) and draws nothing: the geometry
of the lens the pill used to draw - five moods of one ellipse - is deleted, so
there is no second vocabulary left for anything to fall back to.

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

The mark is the brand. `pill/draw.py` places his drawings into the pill's own
capture-excluded window, so they can never appear in our own screenshots and confuse
the next look at the screen.

It is deliberately **not** drawn by `annotate.py`: the ink that goes on the overlay
while explaining is shapes only - circle, box, arrow, underline, label - because an
annotation is about the thing being explained, and a logo in the middle of it would
be noise at the exact moment the user is trying to read the screen. A test asserts
the annotation module draws no mark.

The window icon comes from `packaging/icons/drishti.ico`, built by
`scripts/make_icons.py` from his eye tile: 16, 24, 32, 48, 64, 128 and 256, with the
16 and 24 frames taken from `assets/icon/eye-tight.png` so the eye fills the frame.
There is no installer icon (the installer is `install.bat`, a script) and no tray icon.
The favicon is built from that same crop by `scripts/make_favicons.py`, so the tab and
the exe show the same drawing.
