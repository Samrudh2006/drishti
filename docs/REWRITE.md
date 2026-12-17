# Making the engine ours

The vendored engine is vendored. It is good work and it is not ours, and the goal is
to replace it feature by feature while the product keeps working.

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

Counted on 2026-12-17: **37,098 lines ours; 0 lines of vendored code the product
imports; 13,273 lines of reference Rust that nothing builds.** Three numbers, kept
apart: the middle one is the scoreboard and it is at zero. The Rust clients are kept
to read, so counting them as product code would say the product is less ours than it
is.

| Piece | Status | Parity |
|---|---|---|
| Line parser (`engine/decide.py`) | ours, not live | 58-line corpus against the vendored parser, passing |
| Change gate (`engine/gate.py`) | ours, not live | frame matrix against the vendored `_small_change`, passing |
| Core loop (`engine/loop.py`) | ours, not live | **same scripted session through both loops**, executed actions compared in order (`tests/test_engine_vendored_parity.py`) |
| Task store and queue | **ours, live** | 25 cases pinned against the vendored store before it was deleted, then run against ours (`tests/test_task_store_characterization.py`) |
| Providers | ours, live | every adapter is ours; `src/vendored/providers/` is deleted |
| Command line (`cli.py`) | ours, live | 87 cases pinned against the vendored CLI, then run against ours (`tests/test_cli_characterization.py`); `src/vendored/cli.py` is deleted |
| Run log (`telemetry.py`) | **ours, live** | 12 cases pinned against the vendored log before it was deleted, then run against ours, plus 5 for what ours does differently (`tests/test_telemetry.py`); `src/vendored/` is deleted |
| Stop key (`killswitch.py`) | **ours, live** | 6 cases pinned against the vendored switch before it was deleted, then run against ours, plus 5 for what ours does differently (`tests/test_killswitch.py`); `src/vendored/safety/` is deleted |
| Windows client | reference (Rust) | not built, imported or shipped; plan in `docs/OWN-WINDOWS-CLIENT.md` |

"Not live" means exactly that: nothing in the product calls it yet. Three pieces are
live and their vendored files are deleted: the task store, the provider adapters, the
command line, the stop key and the run log. `src/vendored/` no longer exists. The zip still runs the vendored loop for everything else.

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

`engine/select.py` is the selection point: the default is the vendored engine, `ours`
is selectable by name, an unknown name is an error rather than a silent default, and
`ready("ours")` returns False with the exact list of hooks still missing.

## What is still needed before ours can be the default

The hooks a session needs are implemented, the switch is wired (`DRISHTI_ENGINE=ours`),
and the four client-visible behaviours are ours: per-line stop and recover, the overlay
flight, Guide mode's pre-refusal, and the drawing limits. What is left:

* **a real session on a real desktop.** Ours has never run one. That is the acceptance
  test: the same three tasks, both engines, on his machine.

Element lines now reach the client as element commands, and drawing lines reach the
overlay with the arguments each shape needs. `ready("ours")` returns False and names the
one thing left, so nothing here can be mistaken for done.

## For anyone describing this product

Drishti is a layer on the upstream project until the engine is ours. That is the accurate
sentence today, and it should be used until the ratio reads 100% and the vendored
tree is gone. The number to quote is the one `scripts/engine_ratio.py` prints for
that commit, not an estimate, and the honest caveat is the row above: three modules are written and
parity-checked, and none of them is live.


## The Windows runner

`.github/workflows/windows-engine.yml` runs on `windows-latest`: it starts the brain with
`DRISHTI_ENGINE=ours`, captures the runner's own desktop with Pillow, and drives one
ordinary task through the protocol with `src/drishti/harness.py` standing in for the Rust
client. The report it uploads says what came back, and the job fails when no task reaches
done.

What it proves: a live session, on a real Windows screen, through our engine - element
lines landing, ink reaching the client, per-line stop and recover against a real session.
What it does not prove: that the shipped Rust client works with our engine. That still
needs the MSI on a machine.

Status: **written, not yet run.** This repository has no remote and `gh` is not
authenticated here, so nothing has been pushed and no run has happened. The workflow is
ready to run the moment it has a repository: `gh workflow run windows-engine`.
