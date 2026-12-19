# Structure over pixels, and skills you record

Two designs, both ours, both aimed at the same weakness: every one of the thirty
projects we looked at clicks coordinates, so a wrong transcript becomes a wrong
click.

## 1. Resolve the target through structure, not pixels

A target is a name, not a point. One interface, five resolvers, tried in order:

| Order | Resolver | What it gives | Fails when |
|---|---|---|---|
| 1 | App HTTP surface (opt-in adapter) | the exact object, no screen at all | the target app has no API |
| 2 | DOM over CDP, for Chromium browsers and Electron apps | selector, box, and a click that never touches the pointer | not a browser window |
| 3 | UIA or AT-SPI, for native windows | name, role, patterns, box | canvas apps that publish no tree |
| 3b | The frame read as text (tesseract, offline) | a label and a box, for windows that publish nothing | text under about 6 px of glyph height, or no tesseract installed |
| 4 | Pixel point from the vision model | something, at least | always, eventually |

3b is a reader, not a second table: `structure/ocr.py` turns a frame into the same
`Element` rows the tree readers make, with role `text` and a click action on the row
itself, and `structure/ocr_read.py` reads a picture only when the tree has nothing a
person can press - or when a name the person used is nowhere in the tree. A row read from
a picture carries `subrole: "ocr"` on the wire, so the recovery ladder can find it by name
while a tree's static label stays unpressed, and the table id says which readers answered.
The Live resolver tries the picture between the tree and the vision model, so a spoken
name that is drawn rather than published is found for free.

**The language packs travel with the build, and the language asked for picks one.**
`src/drishti/structure/tessdata/` carries English, Hindi and Telugu (tessdata_fast,
Apache-2.0, 7.8 MB with the licence), in the wheel and in all three PyInstaller specs, so
an installed copy reads a Telugu or Devanagari control with no network and nothing to
install. A Telugu request reads with `tel+eng` - one recogniser per pack, the better
reading per word - because a Telugu desktop holds Telugu labels and Latin ones on the same
screen. A request typed in Latin letters (Tenglish is) says nothing by its script, so the
language the copy is set up for decides. Measured on this repository's own corpus
(`evals/indic_ocr/RESULTS.md`): 0 of 54 Telugu names found before the packs, 51 of 54
after at a 15 pt label, and English unchanged at every label size.

**On a screen no pack can read, this is an honest miss.** A Telugu window read with the
English pack measured ten words at a median confidence of 41 (the real labels at 35 and
47) and one junk fragment that cleared the per-word floor; the frame is refused as a whole
when its median confidence is below the floor, and the sentence names the pack
(`DRISHTI_OCR_LANG`), the line that installs it, and the script the reader did see. One
sentence covers a frame with no words and a frame full of rubbish, because from a person's
side those are one problem. When the requested packs find no letters in their own script,
the frame is a Latin screen and the English pack reads it, so a copy set up for Telugu
loses nothing on an English window. tesseract's script detector cannot help here: on a
sparse UI frame it answers "Too few characters" and no script at all.

Two things make this worth more than the pixel path:

- **A wrong transcript survives.** "Save" typed badly still matches the Save
  button by name in the tree; a point does not.
- **CDP clicks do not move the cursor.** `Input.dispatchMouseEvent` on a
  background tab is structure *and* background input in one step, which is the
  cleanest answer to "drive the app without stealing focus".

Interface, ours:

```python
class Target:            # what a step points at
    kind: str            # "dom" | "uia" | "http" | "point"
    selector: str        # "#save", "role=button name=Save", "/orders/42", "640,360"
    box: tuple[int, int, int, int] | None

def resolve(name: str, *, window: str, timeout_s: float) -> Target | None
def act(target: Target, action: str, value: str = "") -> None
```

Cost: **3.5 days**. UIA resolver 1 day (on top of item 4's vocabulary), CDP
resolver 1.5 days including attach/launch and the box query, the HTTP adapter
interface 0.5 day, wiring and tests 0.5 day. The CDP part is testable against a
headless Chromium on Linux CI, so it is not a Windows-only gamble.

## 2. Skills: a directory, and a recording inside it

A skill is a folder:

```
skills/save-a-file/
  SKILL.md      name, when-to-use phrases, human steps, guidance
  replay.json   the recorded steps: kind, selector, value, window
  run.py        optional scripts
```

`SKILL.md` is the readable half; `replay.json` is the exact half. Both are ours
and deliberately plain.

**Record mode.** He does the job once with the app watching. The recorder
captures the events (a low-level input hook) and, for each one, resolves what
was under the pointer *through the structure layer above*, so a recorded step
names an element rather than a point. Values typed are kept with the step. The
result is written as `replay.json`.

**Replay.** Steps run in order. A step is deterministic when its selector
resolves; the model is consulted in exactly two places: a value is missing, or
the target cannot be found and the screen no longer matches the recording. That
is what makes a skill reliable instead of a prompt.

Cost, split by what it depends on:

| Piece | Depends on | Cost | Done? |
|---|---|---|---|
| Skill format, loader, matcher | nothing | 0.5 day | **done** (`skills.py`, 7 tests) |
| Recording format, replay engine, gap-asking | nothing | 0.5 day | **done** (`record.py`, 9 tests) |
| The recorder itself (hook + selector resolution) | structure layer | 1.5 days | no |
| Skills wired into `do`: match, then replay, then model | recorder | 0.5 day | no |

## Ordering, answered

Recording is **not** cheap enough to do before the capture ladder, but it does
not have to wait for all of it either:

- What is cheap is done: the format, the loader, the matcher, the replay engine
  and the rule that the model is only asked at a gap. All tested here.
- What is expensive is the recorder, and it is expensive for one reason: a
  recorded step is only stable if it names an element, so the recorder needs the
  structure layer. Structure needs the UIA work (item 4) and, for browsers, CDP.
- So the order becomes: capture ladder (item 3) → structure layer (item 4 +
  this design, 3.5 days) → recorder (1.5 days) → skills wired into `do`
  (0.5 day) → streaming ASR (item 5).

Total for these two additions: **5.5 days**, of which 1 day is already written
and tested.

## The UIA resolver, as built

`src/drishti/structure/elements.py` is the platform-free half:

- `Snapshot` turns a tree into the numbered vocabulary the model reads
  (`[2] edit "Search" value='rock' (click, focus, type)`), collapses repeated
  identical elements past three, cuts long names, and caps the whole thing by
  lines and characters so a 400-element window cannot flood the prompt.
- `parse_action` reads the model's answer (`click(3)`, `type(3, "text")`,
  `scroll(2, down)`).
- `Snapshot.resolve` checks that action against the element it names: an unknown
  index, an action the role does not support, a disabled element, and typing
  nothing into an empty box are each refused with the reason. An action carrying
  an older snapshot's token is refused rather than resolved against the new tree,
  where index 3 is a different element.

`src/drishti/structure/uia_win.py` is the Windows reader: a depth- and
size-capped walk over the UI Automation tree through `uiautomation` (pinned in
the `uia` extra), turning `ButtonControl` into `button`, reading a value where
the control has one, and skipping offscreen, zero-area and nameless-unusable
nodes. One unreadable control is counted and skipped, because Windows throws on
elements that vanish mid-walk.

Unexecuted here: the real UI Automation call and the `uiautomation` client.
Everything around it - the walk order, the caps, the skipping, the role mapping,
the value reading, the JSON dump and its render - is tested on Linux with fake
controls (95.42% of the reader's lines). A Windows box reads a real window with
`drishti elements --dump tree.json --title Notepad`, and any other box renders
that dump with `drishti elements --from-json tree.json`.

## The walk runs in its own process

`src/drishti/structure/win_helper.py` is the element walk, and everything else that
touches another program's window, run as a child process:

| Request | What runs in the helper |
|---|---|
| `read` | the UI Automation walk of one window (`UiaReader`) |
| `windows` | the window list, titles included (`win_windows.list_windows`) |
| `dump` | the walk written to a file, for `drishti elements --dump` |
| `field` | the focused field's text and caret, for undo |
| `focused` | the focused control's handle, for a second line of typing |
| `focused_value` | what the focused control holds, for the read-back after typing |
| `ping` | that it is up, and the DPI awareness it set before reading |

The reason is not style. The Windows lane died three times inside one Win32 call -
the title read in the window list - with three different native codes: `0xc0000005`
access violation, `0xc000001d` illegal instruction, `0xc0000096` privileged
instruction. A native fault is not an exception; no `except` in the process can see it,
and the process is gone before a sentence can be said. The ctypes signatures are pinned
now (`win_windows._SIGNATURES`, with a test that fails on an unpinned call), and that was
a real bug. But a fault of that kind must not be able to end the product even when the
next one arrives, so the call leaves the process that must survive it.

`src/drishti/structure/reader_process.py` is the parent half, and four rules keep it
honest:

- **Started when it is asked something.** A session that never reads a screen never pays
  for a process. One long-lived helper per reader, one request in flight, one JSON object
  per line - not a process per read, which would pay interpreter and COM startup on every
  turn and every 1 Hz frame.
- **A dead helper is never an empty screen.** `read` raises `ReaderDied`, carrying the
  exit code (raw, in hex, and the fault's name), the restart count and one sentence saying
  what it means for the step. `[]` is a claim that the screen has no controls; a death
  makes no claim about the screen at all. The session turns it into the sentence it
  already has for a screen nobody read (`engine/unread_screen.py`), so the plan path says
  it before planning and the action path refuses the line by name.
- **Restarted, and not for ever.** Deaths are counted inside a one-minute window: three
  in that window and no new process is started until the window passes, and every read in
  it raises with the length of the window in the sentence. A helper that dies once a day
  is not a fault loop; one that dies three times in a minute is.
- **A read that does not answer is killed, not abandoned.** The helper is a process, so
  the wedged call inside it goes with it, and the next read gets a fresh one rather than
  queueing behind a call that may never return.

What a person can read afterwards: the helper's own stderr - including faulthandler's
"Windows fatal exception" dump - goes to `element-helper.log` (in `runs_dir` for a
session, in Drishti's own folder for the reads that belong to no session), and a session
writes one line into the action journal with the verb `inspect`, which `engine.undo`
already passes over. `drishti journal` shows it; `drishti undo` is not stopped by it.

DPI is the one silent wrongness in moving this out of process: a helper that is not
per-monitor aware gets virtualised rectangles from Windows, and every click would land
off by the scale factor at anything but 100 percent, with nothing in the table looking
wrong. The helper sets it before its first read, `ping` reports what is in force, and
`tests/test_element_helper_windows.py` asserts it on a runner.

What is still read in this process: `drishti elements --from-json` (a file, not a
window). Everything else - the watch, the handoff, undo's field read, the read-back
after typing, the session's table and the client's push - asks the helper, and
`tests/test_element_helper.py` fails if a module imports the window-reading calls by
name again.

## The browser click path, and what it costs

Measured on X11 with two windows and `xdotool getwindowfocus`, one primitive at a
time, with the second window holding the keyboard:

| Primitive | Keyboard focus |
|---|---|
| `Runtime.evaluate` | unchanged |
| DOM `focus()` | unchanged |
| `Input.insertText` | unchanged |
| `Input.dispatchMouseEvent` `mouseMoved` | unchanged |
| `Input.dispatchMouseEvent` `mousePressed` | **moves to the browser** for about two seconds |

So reading and typing are clean and clicking is not. That is why the default is
now the DOM click - `element.click()` through `Runtime.evaluate`, which is a real
click to the page and sends no mouse event - and the synthetic mouse is an
explicit fallback.

The fallback rule is measured too. After a DOM click the page is compared against
a signature taken before it: URL, title, focused element, scroll, text length, and
every form field's value and checked state, plus a MutationObserver count. If
nothing changed **and** the element or an ancestor listens for `pointerdown`,
`mousedown`, `pointerup`, `mouseup`, `contextmenu` or `pointerover`, the mouse
path runs; otherwise the DOM click was the whole job and the mouse would only
steal focus for nothing.

What each element type does, measured on Chrome 159:

| Element | Path | Why |
|---|---|---|
| button with a click handler | DOM | the handler runs, the page changes |
| link | DOM | navigation happens |
| checkbox, radio | DOM | `checked` changes; a state change is not a DOM mutation, so the signature has to include form state |
| `details` / `summary` | DOM | opens |
| inert element | DOM | nothing to do, and no pointer listener |
| `pointerdown` / `mousedown` only | mouse | the DOM click never produces those events |
| native `select` | DOM | neither path opens a native dropdown through CDP; drive it by typing or by keyboard |

`tests/test_focus_x11.py` asserts the first two rows of the first table: a DOM
click leaves the focus exactly where it was, and a mouse click moves it, so the
measurement is known to be sensitive rather than merely quiet.

## Coverage: what "it can drive anything" actually means

The honest answer to "can it open everything" is a table of tiers. Each tier is a
different way of finding a target, and the tier decides how reliable the action is.

| Tier | What it covers | How it finds the target | Reliability |
|---|---|---|---|
| Media | whatever is playing, any app | Windows media keys, SMTC for what is playing | high - no window, no focus, no pixels |
| Direct builders | documents, decks, sheets, code, images, video | our own writers (python-docx, python-pptx, openpyxl, Pillow, ffmpeg) | high - the file is the result |
| App launcher | anything installed | Start Menu entries, App Paths registry, install roots | high - and it says which app it matched |
| Browser | pages in Chromium | DOM selectors, clicks through the page's own API | high - exact element, no focus change |
| Native apps | desktop apps with a UI Automation tree | UIA role and name | good - fails on canvas-only apps |
| Canvas and games | anything that publishes no tree | pixels, through the vision model | low - a wrong transcript becomes a wrong click |
| Never | anything that needs elevation, or a secure desktop | - | refused, with the reason |

Two consequences worth stating plainly:

- "Open everything" is true in the sense that matters: every installed app can be
  launched by name, and every document, deck, sheet and script can be produced
  without touching a screen.
- It is not true that everything can be *driven*. A game or a canvas app gets the
  pixel tier, and the pixel tier is the one that can be wrong. Saying so is better
  than letting someone expect it to play a game.
