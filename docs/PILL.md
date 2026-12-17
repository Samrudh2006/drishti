# The listening pill

The surface the user actually looks at. It is drawn from one geometry-and-colour
table (`src/drishti/pill/theme.py`) by one function (`pill/draw.py`), and the
design preview image is that same function's output - so the preview is a picture
of the widget, not an illustration of it.

## States, in the order the user meets them

| State | What it shows | Why |
|---|---|---|
| Hold | `Hold Ctrl+Alt+Space to talk`, the living mark, and the mic mark | the prompt, and the only place a mic icon earns its space |
| Muted | the mic mark crossed out, `Microphone muted` | the user must be able to see a dead mic |
| Listening | the live waveform, `Listening…` | driven by real microphone RMS: silence sits still |
| Heard | `Got it. <what it heard>` | the most important line in the UI: a wrong transcript has to be visible before it acts |
| Plan | the steps with done/running/pending marks, and a stop control | the pill grows taller only for this |
| Stopped / error | what happened, and why | never a silent disappearance |

The waveform is not decorative. A bar's height is the microphone's RMS for that
sample, with a floor so room hiss reads as silence and a decay so the bars settle
instead of hanging in the air. When the mic is dead the waveform is flat, which is
exactly how the user sees it.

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
