# Skills, and what this machine learns

Two files make the second attempt at a job better than the first, and neither of them
is the model: a **skill** (a fixed sequence for a job that has one) and a **lesson**
(a failure this machine has already had, with what to do instead). Both are read per
task and handed to the planner as a few lines. This page says what exists, where it
lives, and what has actually been run.

## Skills

A skill is a folder with a `SKILL.md`: a name, the phrases that select it, and the
steps to run. The format is in [SKILL-FORMAT.md](SKILL-FORMAT.md), and nine skills ship
in `skills/` - `make-a-deck`, `daily-report`, `inbox-on-autopilot`, `instant-expert`,
`read-a-form`, `read-a-label`, `draw-while-talking`, `video-editor`,
`fix-its-mistakes`.

**Where they are read from**, most specific first (`intelligence.roots()`):

1. `DRISHTI_SKILLS`, if a person keeps their own;
2. `<data_dir>/skills` - where an imported skill lands, and it survives an update;
3. the skills beside the package: the repo's `skills/` in a source checkout, and the
   copy `packaging/drishti.spec` bundles into the brain exe;
4. `./skills`.

The first root wins for a name, so an imported or edited skill replaces the one that
shipped. `drishti skills` lists every skill this machine can see, with the folder it
came from; `drishti skills "<a request>"` shows the one that matches.

**How a skill reaches the planner.** When a request matches a skill, its steps are put
in front of the plan as the order to follow:

```
A skill on this machine covers this task: make-a-deck. Follow its steps in order:
1) make a presentation about {topic}; 2) open the file. If a step cannot be done, say
which one and stop; do not improvise around it.
```

The gate is deliberately stricter than `skills.match()`: a trigger phrase has to be in
the request whole, or every content word of one has to be. Loose overlap is right for
`drishti do` - a person asking for a skill and getting the nearest one is better than
"nothing found" - and wrong for the live planner, where a two-thirds overlap put the
form-reading skill on "what is the weather". A plan that reads a receipt in a weather
window is worse than no plan at all.

A skill with a recording (`replay.json`) still replays exactly, through `skillrun`, when
`drishti do` matches it. The live planner is given the steps, not the clicks: replaying
recorded clicks under a request that only resembles the one they were recorded for is
how a script types into the wrong window.

## Lessons

Every failed line is written down: one entry per (app, verb, error code), with a count,
when it was last seen, and one line saying what to do instead. It lives in
`<data_dir>/lessons.json`, owner-only, written through a temp file and an atomic
replace, capped at 6 entries per app and 20 apps.

**Where a lesson comes from.** The session is the one place that sees a line fail and
the retry that follows it (`engine/session.py`, `_execute`):

- a line that fails and is not retried, or is retried and fails again, records its
  error code;
- a line that fails and **succeeds on the retry** records that, and that becomes the
  lesson - the only evidence about what actually fixes that code.

**What a lesson says.** The error code is turned into a move by a table written from the
engine's own recovery rules (`engine/recover.py`, `engine/repair.py`), so a code the
client sent becomes an instruction the planner can act on:

| code | what the lesson says to do instead |
|---|---|
| `stale_target`, `element_moved`, `control_changed` | read the screen again and use the element's new number; do not click the same coordinates twice |
| `element_gone` | look for the new name or the dialog that replaced it; never click where it used to be |
| `element_disabled` | find what has to be filled or ticked before it can be pressed |
| `off_target_element` | use the element number, not coordinates |
| `no_ack`, `timeout` | check the client is answering, then retry once - a second unacknowledged line is a stuck client, not a stuck screen |
| `dry_run_only`, `no_pointer` | say so; never report it as done |
| anything else | say what happened; do not repeat the same line |

**What a lesson never keeps: the client's sentence.** Only the error code is stored. The
sentence can carry what was typed into a field, and a file that keeps what was typed is
a file that has to be protected like one. `tests/test_lessons.py` checks this by putting
a password-shaped string in the detail and asserting it is not in the file.

**What a lesson is not.** It is not the user's notes (`app_notes`), and it is not a
rule. The prompt labels it as the machine's own record and says it is never a reason to
skip a confirmation, a send, a delete or a payment. The gate, the confirmations and the
modes never read the lessons file at all - the only reader is the prompt builder.

## Seeing and forgetting

```
drishti skills                     # every skill, and where it came from
drishti skills --import-from DIR   # validate, then copy into <data_dir>/skills
drishti lessons                    # what this machine has learned, per app
drishti lessons --json             # the same, machine-readable
drishti lessons --forget Notepad   # forget one app's lessons (--forget all for every one)
```

## What is proven, and what is not

Run here, on Linux, against the tree this page ships with:

- `tests/test_lessons.py` - the store: counting, per-app isolation, caps, a retry that
  worked replacing the table's guess, a broken file, a hand-edited row, and the client's
  sentence never being kept.
- `tests/test_intelligence.py` - the matching gate, the roots and which one wins, and
  the skill-then-lessons order.
- `tests/test_learning_in_the_prompt.py` - the same section rendered by **both** prompt
  builders, sanitised, and absent when nothing has been learned.
- `tests/test_learning_from_a_failed_line.py` - the session recording a failure, a
  working retry, a broken store, and a wire that refuses the line.
- `tests/test_learning_wiring.py` - the vendored brain handing the planner its lines,
  and the `skills` and `lessons` commands.

Not proven here, and not claimed:

- **A desktop run.** No test in this file touches a real window. That a lesson learned
  on a Windows desktop reaches the next task's prompt is the same code path the tests
  above cover, but it has not been driven on the runner.
- **A skill matching on his own phrasing.** The nine shipped skills carry the English
  and Telugu-English phrases they were written with; whether his own words select the
  right one is a measurement nobody has taken.
