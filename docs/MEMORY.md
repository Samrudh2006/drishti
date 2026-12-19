# What this machine remembers doing

A skill replays a workflow and a lesson remembers what went wrong. Neither answers the
question a person asks the day after: what did it actually do, in which app, and where
was that control. This page is the record that answers them, and the two things built on
it - a repeat that refuses rather than substitutes, and a correction that reaches the
next attempt.

**What it is for, in one line:** the machine knows what it has done, so it can do it
again, and so a correction lands on the next attempt instead of being lost.

`src/drishti/workmemory.py` is the store, the resolver and the replay planner.
`drishti memory` reads it, `drishti again` says what a repeat would be, and the live
session answers "do that again" from it before any plan is formed.

## What one record holds

| field | what it is | why |
|---|---|---|
| `asked` | the words that asked for the work, redacted and cut to 512 characters | it is how a person recognises the run afterwards, and how a correction is attached to it |
| `app` | the app the client reported in front, in the spelling `lessons.same_app` already compares ("Notepad" and "notepad.exe" are one app) | a memory that matches the wrong app is worse than no memory |
| `window` | the window title the run started from, redacted | it is the difference between two documents in the same app |
| `steps` | every line that reached the screen, as a step | the replay is built from these and nothing else |
| `result` | `done`, `unverified`, `stopped` or `failed`, with the sentence that explains it | "do that again" only repeats a run that finished |
| `corrections` | a stop the person made, or words they gave about what to do instead | the next attempt starts from it |

A step is one of five things: `open` (an app or a file), `press` (a key chord), `wait`,
`press_control` (a control named by its role and its name), `type_control` (a control, and
how many characters went into it), or `plan` - the honest record of a step that cannot be
repeated, which is what a coordinate click, a drag, a scroll and typing into whatever had
focus all become.

## What it never keeps

**It never keeps what was typed.** A step that typed into a control records the control
and how many characters went into it, and nothing else - not the characters, not a hash of
them, not a fragment. A memory that kept keystrokes would be a keystroke log of everything
anyone ever typed into Drishti: passwords, messages, whatever was in the box. This file is
plain text on the person's own disk, and `drishti memory show` prints it back.

The same rule for a key chord: a chord is navigation and is kept (`ctrl+s`), and a "key"
that is really a word is content and is not. A stored record that carries typed characters
is refused on read rather than loaded, so a hand-edited or older file cannot turn into a
keystroke log by being read.

It also keeps no pixels, no screenshots and no frames: a coordinate is true of one window
for one minute, and a stored one is a click waiting to land in the wrong place.

**The memory knows where and what, not the words.** A run that typed is still repeatable:
the control it typed into is stored, the characters are not, and a repeat asks for them.
So the archetypal task - open Notepad, write a note, save it - repeats, and the person
supplies the one thing that must not be on disk.

## The retention rule

At most **200 records**, nothing older than **30 days**, and the **newest 10 are always
kept** even when they are older than that - a machine used twice a month still remembers
the last thing it did. Trim runs on every write, oldest first. Each record is bounded too:
40 steps, 300 characters per string, 5 corrections; a run longer than that is stored with
the excess dropped and says so in its own record (`dropped_steps`).

The file is `<data_dir>/work-memory.jsonl`, one JSON object per line, the folder created
`0700` and the file `0600` from the moment it exists, written through a temp file and an
atomic replace under the journal's own append lock, and every string through `redact` at
the write - the same door the action journal uses.

`drishti memory forget <id|app|all>` deletes, and it is loud about it: how many records
went and from which apps, or a sentence saying nothing was forgotten. Forgetting is
immediate and is not undoable.

## Recalling it

```
drishti memory                          # the last runs: when, app, result, what was asked
drishti memory show <id>                # one run: its steps, whether it can repeat, its corrections
drishti memory find "save the note"     # the runs whose words or controls carry these words
drishti memory forget <id|app|all>      # delete, and say what went
drishti memory correct <id> "…"         # the person's own words for what to do instead
```

`drishti again` exists to say one thing and refuse: repeating drives a screen, and a
terminal has no screen to drive, so the command is the window's. It names the run it would
repeat and says to say it there - it does not print the steps and call that the feature.

"do that again" resolves to the newest run that finished in the app in front; when there is
none, to the newest run that finished anywhere - and the session says which one it picked,
with its time and its app. When there is nothing recorded it says there is nothing to
repeat. It never forms a fresh plan under those words and lets it be presented as the same
work.

`drishti do "do that again"` answers the same question from the same record; it has no
screen to drive, so it names the run and says so.

## The rule a repeat keeps

A repeat is built by `workmemory.plan`, which re-finds every control in the table the
screen is showing now, through `structure/ladder` - the same ladder, with the same rules:
a control that is gone, two controls that both carry the name, a greyed-out control, or
one inside a dialog is a refusal that names the step and stops. Nothing falls back to a
coordinate, a nearest name or a different app, and the record's own app has to be the app
in front unless the record's first step is the one that opens it. Every resolved line is
posted through the same gate and the same confirmations as a line the model wrote.

A record with a step that cannot be repeated is not replayable at all, and says which
step: repeating half of it and improvising the rest is the failure this design exists to
avoid.

A step that typed is a gap rather than a refusal. The plan carries the control it goes
into, already found on this screen, and the repeat asks for the words before anything is
posted - one question, answered by the next thing the person says. A line whose first word
is a command the grammar knows is a new instruction and is never eaten by that question.

## The correction

A run the person stops is recorded as stopped at that step, automatically, because the
loop's own ending says `interrupted (user input)`. A run that stopped for another reason
(a kill switch, a dead client) is not a correction: nobody said the work was wrong.

The next task in that app is given one line in `intelligence.brief()`, beside the skill and
the lessons:

> Last time in Notepad, on "save the note", the person stopped this at step 2 (press button
> "Save"). Do not repeat that step without asking; they may have done it themselves.

When the person gives words instead - `drishti memory correct <id> "the save button is in
the File menu"` - those words are what the next task is told. The grammar, the gate and
the confirmations are untouched: memory reaches the planner the way lessons already do.

## What is proven

Run here, on Linux, against the tree this page ships with:

| claim | test |
|---|---|
| a record survives a restart, and a broken line is skipped rather than losing the file | `tests/test_workmemory.py` |
| the retention rule: the cap, the window, and the newest ten kept through it | `tests/test_workmemory.py` |
| what was typed is not in the file, and a record carrying it is refused on read | `tests/test_workmemory.py` |
| a coordinate becomes `plan`, a chord is kept, and a typed string is not | `tests/test_workmemory.py` |
| "do that again" picks the run in the app in front, then the newest, and never a stopped one | `tests/test_workmemory.py` |
| a control that moved is recovered; one that is gone, doubled or in another app refuses | `tests/test_workmemory.py` |
| a typed step is a gap, filled where it sat in the record rather than at the end | `tests/test_workmemory.py` |
| the real `SessionOurBrain` writes a record: its app, its steps, its ending, and not the lines the gate refused | `tests/test_workmemory_wiring.py` |
| a stop is kept as a correction, and the next task is told about it | `tests/test_workmemory_wiring.py` |
| repeating posts the lines, and refuses before posting anything when a control is gone or the app is wrong | `tests/test_workmemory_repeat.py` |
| `memory` lists, shows, finds, corrects and forgets loudly; `again` refuses in one sentence naming the run; `do "do that again"` says it is an app command | `tests/test_memory_commands.py` |

Not proven here, and not claimed:

- **A repeat on a real Windows desktop.** The resolution and the refusal are tested
  against element tables built by the suite; a live UIA tree on Windows has not driven one.
- **A correction changing the next real run.** The line reaches the prompt builder, which
  is tested; that a model then behaves differently is not.
