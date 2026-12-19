# Watching for something, and handing a task back

Two features that are about the session belonging to the person rather than running on
its own: a watch that speaks when something appears, and a handoff that lets him take
the machine mid-task and give it back without the work being done twice.

## Watch: "tell me when this appears"

    drishti watch "download complete" --window Chrome
    drishti watch "build finished" --title
    drishti watch report --file ~/Downloads
    drishti watch "error" --repeat --timeout 600

A watch is a condition on the screen, not a clock. Three kinds:

| kind | flag | what it reads |
|---|---|---|
| a phrase | (default) | the accessible text of one window, or of the window in front |
| a window title | `--title` | the titles of the windows on the desktop |
| a file | `--file FOLDER` | the names and sizes in a folder |

The rule lives in `src/drishti/engine/watch.py` and it is the same rule in the CLI and
in a session.

### A match is confirmed, not taken on first sight

A watch that fires on a false positive is worse than one that misses: it interrupts
for nothing, and the next time it speaks it is believed less. So a sighting has to
survive:

* **It has to persist.** Two independent reads, at least `--confirm` seconds apart
  (default 2), both showing it.
* **It has to have been absent before.** The first read is a baseline. A condition
  true in the baseline is reported once as already there and the watch ends: telling
  him about the state he was looking at when he asked is not news.
* **A file has to have stopped growing.** A download appears at byte zero and arrives
  minutes later, so a file whose size changed between two reads is still arriving.
* **The words have to match whole.** "error" does not fire on "errors" or on "terror";
  "the file is done" is not "file done". Telugu words are matched as words, including
  their combining marks, so a Telugu phrase matches a Telugu status line.

A sighting that comes and goes is counted and not spoken. The ending says how many
there were, which is the number that says whether the rule was doing anything on that
screen.

### What it cannot see, and why that is said out loud

The text comes from what a window reports through accessibility (UI Automation on
Windows). Text that exists only as pixels - a drawing on a canvas, a video frame, a
scanned page, a PDF an app renders itself - is not readable this way, and a watch does
not read a picture: a phrase in such a window is a miss. That is stated here because a
watch that quietly cannot see half the screen is worse than one that says which half.

What did change is the element table a task is planned from. `structure/ocr.py` reads a
frame as text with a box per label, offline, through tesseract, and
`structure/ocr_read.py` uses it only when the tree has nothing a person can press - so
a canvas, a game or a remote desktop is no longer a screen with no controls on it. The
watch is untouched: it asks `structure.reader.read_elements`, which is still the tree.

### It never takes the screen

Every read is passive: the window list, an accessibility walk, a folder listing.
Nothing in the module imports the input backend, posts a key, moves the pointer or
brings a window forward, and a test checks the module's own imports rather than
trusting the docstring. The announcement goes to the caller's `notify`, which is the
terminal in the CLI and the product's own speaking channel in a session.

Stopping is a state, not an exception: `stop()` wakes the sampling wait immediately,
so a stop returns in milliseconds rather than at the end of the interval, and the
watch answers with the ending that says which way it ended: `fired`, `already`,
`stopped`, `timeout`, `gone` (the window it was reading closed), or `unreadable`
(three failed reads in a row).

## Handoff: he takes over, then gives it back

Undo is the half that takes an action back. This is the other half.

When a run stops without finishing and at least one line went out, the run's own
record is kept in the runs folder as `handoff.json`: the task in his words, the ending
that stopped it, every line that ran with the two facts that matter (did it reach the
client, did anything confirm it), and a reading of the desktop at that moment - the
window in front, the window titles, the text of the field that had focus, the files in
the folder the session writes to.

Then he says "continue" (or "nuvvu continue chey", "inka chey", "resume") and the
resume rule decides one of three things:

| kind | when | what happens |
|---|---|---|
| `continue` | nothing on the desktop moved | the task runs again from the screen as it is; a line that already ran verified is dropped, never repeated |
| `revise` | anything moved: a window opened or closed, a different window is in front, the field no longer reads what the agent left in it, a file appeared | the remaining plan is dropped and the planner decides again from the current screen, with the drift said in words |
| `refuse` | the journal does not follow, there is no task, or the screen cannot be read | nothing is resumed, and the reason is said |

The distinction that makes this worth having: a resume is not a replay. A plan written
for a screen that has since changed is the way a handoff becomes a second mistake, so
the plan is dropped when anything moved, and the lines that already worked are never
run again in either case.

`drishti handoff` shows what is waiting and what changed since, in the same words the
model will be told; `drishti handoff --clear` forgets it.

## What is proved, and where

Proved on any machine, in `tests/test_watch.py`, `tests/test_handoff.py`,
`tests/test_handoff_wiring.py` and `tests/test_watch_cli.py`: the confirmation rule,
the word matching in English and Telugu, the file rule, the endings, the stop, the
checkpoint round trip, the drift, the three resume kinds, the refusal on a broken
journal, the CLI verbs, and the fact that the watch module cannot touch the desktop.

Proved only on Windows, in `tests/test_live_watch_and_handoff_windows.py`, which runs
when `DRISHTI_LIVE_DESKTOP=1`: that a real window title changing is seen, that the
foreground window is unchanged after a watch has spoken, that a window already open is
answered as already there, that Notepad's edit control can be read back, and that real
keystrokes in that field are reported as drift and turn the resume into a decision.

Not proved by either: his laptop, a screen that reacts slowly, or a person at the
keyboard. A runner's desktop is a runner's desktop.
