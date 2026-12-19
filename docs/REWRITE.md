# Making the engine ours

The vendored engine was vendored. It is good work and it was not ours, and the goal was
to replace it feature by feature while the product kept working. The replacement is
finished: `src/vendored/` is gone, the product imports none of it, and the loop that
runs a session by default has been ours since `afa4b34` (2026-12-17). This file is the
record of how that happened, so a section that says "not live" or "still needed" is
describing the moment it was written, and each one below says what closed it.

## The rules this rewrite follows

1. **The installable build never breaks.** At every commit the zip still runs. A
   module of ours ships only when it passes parity against the vendored one.
2. **Parity is a test, not an opinion.** For each module: script a scenario, run it
   through both paths, compare the observable outcome. Where ours is deliberately
   better, the difference is named in the test with its reason.
3. **Deleting is part of the change.** The vendored file goes in the same commit that
   makes ours live, and the ratio moves in that commit.
4. **The pinned commit and every patched file stay recorded** while any vendored code
   remains: `PINNED.txt` and `NOTICE`.
5. **The ratio is counted, not estimated.** `python scripts/engine_ratio.py` prints
   the three numbers for the tree you are in. Nothing is committed from it: a generated
   file that every change made stale was a tax on every commit and guarded nothing.

## Where it stands

Counted at `3ca80b4` on 2026-12-18: **53,635 lines ours; 0 lines of vendored code the
product imports; 13,428 lines of Rust under `clients/` that nothing builds.** Three
numbers, kept apart: the middle one is the scoreboard and it is at zero. The Rust
clients are kept to read, so counting them as product code would say the product is
less ours than it is. Re-run `python scripts/engine_ratio.py` in your tree; the
numbers move with it. Since the protocol phase `clients/protocol` is ours: at that
phase the script prints 2,538 lines of Rust in 11 files under ours, and 11,491 lines
in 50 files under reference.

| Piece | Status | Parity |
|---|---|---|
| Line parser (`engine/decide.py`) | ours, live | 58-line corpus against the vendored parser, passing |
| Change gate (`engine/gate.py`) | ours, live | frame matrix against the vendored `_small_change`, passing |
| Core loop (`engine/loop.py`) | ours, live, and the default | **same scripted session through both loops**, executed actions compared in order (`tests/test_engine_vendored_parity.py`) |
| Task store and queue | **ours, live** | 25 cases pinned against the vendored store before it was deleted, then run against ours (`tests/test_task_store_characterization.py`) |
| Providers | ours, live | every adapter is ours; `src/vendored/providers/` is deleted |
| Command line (`cli.py`) | ours, live | 87 cases pinned against the vendored CLI, then run against ours (`tests/test_cli_characterization.py`); `src/vendored/cli.py` is deleted |
| Run log (`telemetry.py`) | **ours, live** | 12 cases pinned against the vendored log before it was deleted, then run against ours, plus 5 for what ours does differently (`tests/test_telemetry.py`); `src/vendored/` is deleted |
| Stop key (`killswitch.py`) | **ours, live** | 6 cases pinned against the vendored switch before it was deleted, then run against ours, plus 5 for what ours does differently (`tests/test_killswitch.py`); `src/vendored/safety/` is deleted |
| Windows client | reference (Rust) | not built, imported or shipped; plan in `docs/OWN-WINDOWS-CLIENT.md` |

Every Python piece in the table is live: `src/vendored/` no longer exists, the product
imports none of it, and the loop a session builds by default is `engine/loop.py` (the
default moved in `afa4b34` on 2026-12-17). The vendored loop is still in the tree at
`src/drishti/server/dispatch.py`, and still runs when a checkout asks for it with
`DRISHTI_ENGINE=vendored`.

## The vendored-loop harness

`tests/test_engine_vendored_parity.py` runs the same scripted session through both
loops: a fake provider streams a fixed script, a fake ring hands out frames, a
recording sink says what was actually executed, and the task store, clock, safety gate
and killswitch are the real classes. The ordered list of executed actions must match.
Three scenarios are covered - one turn, two turns, and a turn that never ends - and the
two deliberate differences are asserted so they cannot drift:

* the vendored loop sends `done` and `say` to the executor as commands; ours ends the
  turn on `done` and keeps `say` for the user;
* our summaries are normalised (`click #12`), theirs are the raw model line.

## The bridge, and what it refuses

`engine/adapter.py` is our loop wearing the vendored constructor and returning the
vendored result shape, so the same task can be run by both engines and compared. It
refuses two things on purpose, with reasons the user can act on:

* **element lines**, because mapping an element id across the client boundary needs the
  element table the turn was shown, and a coordinate click at the wrong place is worse
  than a refusal;
* **drawing lines**, because the client's overlay protocol is not wired through the
  bridge yet.

`engine/select.py` is the selection point: the default is ours, `vendored` (or the
word a config saved before the rename carries) names the loop it replaced, a name it cannot read is answered
with the default rather than with an error or the old loop, and `ready()` returns True
because `MISSING_HOOKS` is empty - its one entry, "a real session on a real desktop",
was taken away by the two Windows runs.

## What was needed before ours could be the default, and what closed it

The hooks a session needs are implemented, the switch is wired, and the four
client-visible behaviours are ours: per-line stop and recover, the overlay flight,
Guide mode's pre-refusal, and the drawing limits. The one thing left was **a real
session on a real desktop**, and it happened: the packaged client drove our engine on a
real Windows desktop at `8015a1e` and again at `e4f046b`, with the done check live, and
`afa4b34` moved the default on 2026-12-17. Element lines reach the client as element
commands, and drawing lines reach the overlay with the arguments each shape needs.

What those two runs do not cover is a person at the keyboard: nobody has yet sat in
front of a Windows laptop and used it, which is the caveat `README.md` carries.

## For anyone describing this product

Drishti was a layer on the upstream project until the engine was ours; the engine is
ours now. The sentence to use is the one the tree supports: the product imports no
vendored code (`scripts/engine_ratio.py` prints 0 for that middle number), the loop that
runs by default is `engine/loop.py`, and what remains upstream's is text inside modules
that were rewritten from upstream's tests - per file, in `docs/ATTRIBUTION.md`. The
honest caveats are the ones `README.md` carries: it has not been driven by hand on a
real Windows machine, and a confirmation has not been answered by a person in this
build.


## The Windows runner

`.github/workflows/windows-engine.yml` runs on `windows-latest`: it starts the brain with
`DRISHTI_ENGINE=ours`, captures the runner's own desktop with Pillow, and drives one
ordinary task through the protocol with `src/drishti/harness.py` standing in for the
client. The report it uploads says what came back, and the job fails when no task reaches
done.

What it proves: a live session, on a real Windows screen, through our engine - element
lines landing, ink reaching the client, per-line stop and recover against a real session.
What it does not prove: that a person has used it. The client in that path is ours, but
a scripted planner drives it, and the hand run `docs/HANDRUN.md` describes is still the
thing that has not happened.

Status: **it has run.** `8015a1e` added the job that closes the gap the harness leaves,
`ours-through-the-client` in `.github/workflows/windows-session.yml`: it builds the
exe a person downloads with PyInstaller and drives our engine through it, so what is
proven is what ships, and the done check is live in that build. The runs at `8015a1e`
and `e4f046b` are what moved the default in `afa4b34`. What it still does not prove is
a slow screen: the runner's desktop reacts inside the 1.5 second wait, so the change
check meets its easy case, and a machine whose app is slow is still needed.
