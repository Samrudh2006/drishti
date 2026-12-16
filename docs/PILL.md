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

An eye whose lens is the pupil, driven by the real agent state and never by a
timer:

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
