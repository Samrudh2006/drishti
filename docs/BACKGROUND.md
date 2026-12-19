# Background mode: acting in an app without taking the machine

Background mode is the answer to one sentence a person says: **do that in that window
while I keep working.** Everything here exists to make that sentence true, and to make
the product honest on the days it cannot be.

## What the mode is

`drishti-client --mode background --target-app Notepad` opens a session limited to one
app. The brain is told the same thing (`session.create` carries `mode` and
`target_app`), the prompts get the background hint, and the gate refuses lines that
would act anywhere else.

The promise has three parts, and each one is checkable:

| The promise | How it is kept | Where it can be seen |
|---|---|---|
| The pointer does not move | no `SendInput` at all: the line becomes window messages | the client's ack (`pointer: untouched`), the step's detail, the pill's note |
| The keyboard focus does not change | keys go to the target's own focus, caret or active window, read from its UI thread | the same ack, and the `open` path never calls `SetForegroundWindow` |
| Nothing is posted to another app | every mouse message is resolved from its point and the window must belong to the target (pid **and** process creation time) | a refusal that names both programs |

## What it posts

`act/background.py` turns a line into the messages a real mouse and keyboard produce,
and `act/win_post.py` posts them with `PostMessageW`:

| Line | Messages |
|---|---|
| `click X Y` / `double X Y` | `WM_LBUTTONDOWN`, `WM_LBUTTONUP`, at the window under the point |
| `scroll X Y dx dy` | `WM_MOUSEWHEEL` / `WM_MOUSEHWHEEL`, pixel deltas converted to wheel lines the same way the drive path converts them |
| `type "text"` | one `WM_CHAR` per UTF-16 unit, so a character outside the basic plane arrives as its two surrogates |
| `press <key>` | `WM_KEYDOWN`, `WM_KEYUP`, with the scan code, the extended bit and the up bit packed the way Windows unpacks them |

The lparams are packed in the pure module rather than at the OS call, because packing is
arithmetic and arithmetic can be tested on a machine with no Windows on it.

## The three answers

Every line ends as exactly one of these, and the caller must pass it on:

1. **posted** - every message went to a window the target owns. The ack says
   `pointer: untouched`, names the window, and the step reads
   `sent click (posted to notepad.exe (pid 4242); no pointer moved, no focus taken)`.
   The pill shows `no pointer moved` under the row.
2. **input** - the app would not take the messages. Two ways to find out: Windows
   refused the post (error 5 is an elevated target, which UIPI will not let a normal
   process drive), or a typed field never showed the text. The line then runs with real
   input - and the ack says `pointer: moved` with `because`, the step says
   `took the mouse and the keyboard (…); the real pointer moved`, and the pill says
   `took the mouse: <why>`. A fallback that is not said out loud is a lie by omission,
   which is the whole reason this mode is written down here.
3. **refused** - the line cannot be carried out without the machine. A chord
   (`ctrl+s`) because posted keys carry no keyboard state, a drag and a bare `move`
   because the pointer is the gesture, a point over another app, an app with no window
   open. Nothing is posted, nothing moves, and the sentence names the app and the
   reason, with the next action (`Run that step in Drive mode`). The run stops there
   rather than quietly doing it the other way.

## What it cannot prove, and does not claim

- **A posted message is not an effect.** `PostMessageW` returning true means the message
  reached the window's queue. The step is `sent` and unverified unless something read
  the result back, exactly like any other action lane. The one lane that can read its
  own effect is typing, and that is what the fallback above uses.
- **A window with no readable edit control says nothing either way.** The step stays
  posted and unverified rather than being called a success.
- **The Win32 half has not run on a real Windows desktop yet.** Everything above is
  tested on Linux against a fake desktop (`tests/test_background_input.py`), the
  Windows calls are type-checked, and `docs/OWN-WINDOWS-CLIENT.md` item 6 is the
  runner check that closes it: invoke the fixture button with the window unfocused,
  assert the click landed and the foreground window never changed.
- **Windows still brings a newly launched window forward.** `open` in background mode
  launches without calling `SetForegroundWindow`, and the ack says what this program
  did; the shell's own decision to raise a new window is not something this program
  controls, and the docs say so rather than pretending otherwise.

## Why the mode is refused rather than approximated

A client whose only input path is `SendInput` used to accept a background session and
then take the pointer for every line. That is the one failure this mode exists to
prevent, so it is now a refusal with a code (`no_background_input`), the mode is only
offered when the client can post (`Dispatcher.posts_input`), and
`tests/test_background_input.py` fails if that branch is removed.

## The test that matters

`tests/test_background_input.py` asserts on **which path ran**, not only on what was
said: a background click must leave the drive path untouched, a drive click must still
use the real pointer, a field that ignores posted text must fall back and say the
pointer moved, and a client that cannot post must refuse. Removing the mode branch in
`DesktopActor.run` fails four of them.
