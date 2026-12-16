# The camera

One more frame source behind the same vision interface, with three rules that are
enforced in code rather than trusted to the caller.

## The rules

1. **Never automatic.** `Camera.open()` is the only way on, it must be given a
   reason, and nothing in the tree calls it on its own. `use_camera()` without the
   user's yes returns the question and leaves the lens shut.
2. **Visible while on.** `Camera.indicator()` is true exactly while the device is
   open, and the pill draws a camera mark from it in every state - hold, listening,
   plan. A lens that is open is on screen, or it is not open.
3. **Off when the task ends.** `TaskCamera` closes it in a `finally`, so a task
   that raises still leaves the camera off. `close()` is idempotent.

## The refusal

A request that needs the camera while it is off asks once, in the user's language,
and does nothing else:

| Language | Question |
|---|---|
| English | The camera is off. Shall I turn it on for this? |
| Tenglish | Camera off lo undi. Idi chudataniki on cheyyala? |
| Telugu | కెమెరా ఆఫ్‌లో ఉంది. దీని కోసం ఆన్ చేయాలా? |
| Hindi | कैमरा बंद है। इसके लिए चालू करूँ? |

A skill declares the need in its own file (`needs: camera`), so the refusal comes
from the skill's own declaration rather than from a guess about the request.

## The same interface as the screen

`ScreenSource` and `Camera` both satisfy `VisionSource`: `grab()` returns a PIL
image and `describe()` says what the frame is. The model gets the same call either
way, with no branch in the prompt - a picture of a medicine strip and a picture of
a spreadsheet are both just a picture to it.

## The two skills

- `skills/read-a-label` - read a label or a medicine strip: what it is, the
  strength, how often the pack says to take it, the expiry date. It refuses to
  guess a dose: an unreadable line is named and asked for again.
- `skills/read-a-form` - read a form or a receipt: the field names as printed and
  the values as printed, in the order they appear, with the empty ones named.

Both answer in the user's language and both end by turning the camera off.

## What is unexecuted

The camera itself. There is no lens on the build box, so `FfmpegBackend` (DirectShow
on Windows, v4l2 on Linux) and `OpenCvBackend` have never read a real device; they
are written, importable and selected by `default_backend()`, and they are labelled
unexecuted in the README like the rest of the Windows surface.

What is executed here: the whole state machine, the indicator, the refusal in four
languages, the close-on-task-end rule including the raising case, the frame
interface being identical for screen and camera, and both skills loading and
declaring the need - all against a synthetic device that hands back a 320x240 frame.
