# The capture ladder

One ordered list of ways to read pixels off a Windows screen, with the client
walking down it when a rung fails and back up when the better rung recovers.

## Why a ladder, and not one call

Each Windows capture call fails in its own conditions, and each one fails in a
way that looks like success:

| Rung | What it gives | How it fails |
|---|---|---|
| `printwindow` | A window rendered by the window itself, even when another window covers it | Refuses to render some GPU-composited windows; returns an empty bitmap |
| `bitblt` | The display rectangle copied straight out of the screen device context | Returns an all-black frame on some drivers for hardware-accelerated content |
| `dxgi` | Desktop Duplication: the fast path, newest frame only | Stops on display sleep, secure desktop, driver reset, or no new frame at all |
| `mss` | The backend the engine already ships | Works, but it is BitBlt underneath, so it inherits BitBlt's black-frame case |

A black frame is the case that matters. A capture call that returns black has
succeeded as far as the caller can tell, and a screen agent working from a black
frame will click on nothing, forever, while reporting that it is looking at the
screen. So the ladder checks every frame before it is returned.

## How the ladder decides

`src/drishti/capture/ladder.py` holds the decision logic and no Windows API, so
it runs and is tested on any OS.

- Try rungs in order, starting at the rung that served the last frame.
- A rung that reports itself unavailable is skipped without an attempt.
- A rung that raises is recorded and the next rung is tried in the same grab.
- A rung that returns a dead frame is recorded and the next rung is tried.
- The first usable frame wins, and the ladder stays on that rung.
- After `reprobe_after` good frames on a lower rung (default 60), the top rung is
  tried once more, because the conditions that killed it are usually temporary: a
  window comes back to the front, the display wakes, the driver reset finishes.
- If no rung produces a usable frame, the ladder raises `CaptureUnavailable` with
  every rung's reason in the message. It never returns a black frame.

`grab(display, max_edge)` matches the engine's backend contract, so the ladder can
be handed to the engine's `Capturer` in place of `mss`.

## What counts as a dead frame

A frame is dead when it is dark on average *and* almost entirely black:

- mean luma <= 3.0 out of 255, and
- at least 99.5% of pixels at luma <= 8.

Both, not either. A dark-mode window has a low average and must not be thrown
away; a real black frame is black everywhere.

## Measured cost of the check

Measured on this build box (Linux, CPython 3.11.18, Pillow from the pinned set),
on a synthetic 1920x1080 RGB frame, 300 runs after a warm-up:

| Approach | Cost per frame |
|---|---|
| Full-resolution histogram | 5.72 ms |
| BOX resize to 64 px, then histogram | 2.89 ms |
| **`Image.reduce`, then histogram (what ships)** | **1.48 ms** |

At the engine's default 4 fps this is 0.6% of the frame budget. At 30 fps it
would be 4.4%. The sample is a box-reduced copy rather than a resize because
`Image.reduce` averages in one C pass and skips the resampling kernel.

## What is unexecuted

Everything that touches a Windows DLL. `src/drishti/capture/win_capture.py` holds
the ctypes calls for `printwindow`, `bitblt` and `dxgi`; none of them has run,
because this build box is Linux with no display. They are written to import
anywhere and to touch a DLL only when grabbed, and the `windows` CI job is where
they get their first real execution.

Executed and proven here:

- The whole ladder: order, demotion on error, demotion on a black frame, skipping
  unavailable rungs, re-probe promotion, stats, downscaling, the
  `CaptureUnavailable` message. `tests/test_capture_ladder.py`.
- The dead-frame test on synthetic black, near-black, dark-mode and bright
  frames, and its cost. `tests/test_capture_ladder.py`.
- `drishti capture-probe` on a machine with no screen: it names all four rungs,
  marks the three Windows ones unavailable, records mss's X error, and exits 1.
  `tests/test_capture_probe.py`.

## Trying it on his machine

```
drishti capture-probe            # what each rung reports here
drishti capture-probe --grab     # grab one frame and say which rung served it
```

The ladder is opt-in: `--capture-backend ladder` on the engine's CLI. `auto` still
selects `mss`, so the ladder is never the reason capture stops working. It becomes
the default only after it passes its swap test on a real Windows desktop.
