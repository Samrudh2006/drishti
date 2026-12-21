# The roadmap: what closes each gap, in the order we close them

This file is the work that follows from the comparison. It is written without the name
of any other project in it, on purpose: the product and its documents stand on their
own, and where an idea came from a neighbour the reading is recorded in
`docs/RESEARCH-NOTES.md`, which exists for that and for nothing else. A row here says
what a person needs and what we will build.

**The order.** User-visible gaps first, then trust gaps, then capability gaps. Within a
group, the row that a person meets soonest comes first. A row leaves this file when the
work is in the tree with a test that fails without it, not when it is planned.

**Sizes.** S is under a day, M is one to three, L is more than three. A size is the work,
not the waiting: a row that needs a Windows desktop or a Mac to prove it says so.

## A. What a person meets

### A1. The plan panel is missing from the path a person actually starts — landed, unproven

`run.bat` starts `drishti serve`, and that path had no panel: `src/drishti/pill/feed.py`
turned a posted line and its acknowledgement into a step, and the session never called it.
The only loop that painted was `drishti talk`, so the panel that is the product's face was
absent from the run most people start.

**What landed.** The session owns a `PillFeed` and a paint hook; a task's start names it,
a shown plan fills the steps before any of them runs, each posted line becomes the step in
flight, the client's acknowledgement ticks it or marks it failed and stops the plan there,
and the ending says done, failed or unverified. `serve` attaches the pill's window when the
machine can open one, and a session with no window keeps the same state.

**What is still unproven.** No session has painted a pill on a real desktop, because the
pill excludes itself from capture and no run has happened on a laptop. That is a hand run,
not code.

**The test that fails without it.** `tests/test_session_pill.py`, seven tests: the session's
own feed and paint, a plan shown before it runs, a line that becomes the running step and a
done one, a refused line that turns the row and stops the plan, a painter that raises and
does not take the session down, and the sink showing the line it posts and the answer it
gets. Removing the sink hook turns the last two red; removing `Session.pill` turns the rest
red.

### A2. A reply cannot be stopped, and a cough eats words — first slice landed

The protocol carries one `voice_out` message with no stop and no flush, so when a cough
stops the voice the audio that arrives while it is stopped is dropped. The words stay on
screen and are never spoken again. The gate that tells our own voice from a person is
already measured and already decides barge-in.

**What landed.** The wire carries `voice_stop` and `voice_start` beside `voice_out`, the
brain sends the stop when it stops speaking and the start when a reply begins, and the
client holds the reply in a bounded queue: a stop pauses it, what arrives during the pause
is held rather than played, and the next start plays it back in order. The sink that plays
is behind the voice extra and is the only difference between a runner and a laptop.

**What a resume recovers, said plainly.** Only the audio that was already generated, which
is a fraction of the reply. The brain cancels its speech on a stop, so the rest was never
synthesized and there is nothing to play; those words stay on screen as text. A reply is not
spoken whole again, and this row is not closed by the pause.

**What remains, and needs a decision rather than code.** Speaking a reply again from the
sentence it stopped in means either our own voice for replies (a product decision about what
he hears) or the model's voice for the first pass and ours for the tail (an audible seam
mid-reply). Neither is built.

**Done when** an interrupted reply resumes after the interruption instead of losing the
words, and the protocol document, the brain and the client all carry the same two events.

**The test that fails without it.** A reply of three sentences with a person declared
after the first: a stop is sent, the remaining two are queued and then spoken, and no audio
is dropped.

### A3. Turn-taking has never been measured — S

The recogniser is measured on pinned clips. The thing that decides when a person has
finished talking is not measured at all, so a fan, a cough, a pause mid-sentence and words
after a pause are all unquantified here.

**Work.** An endpoint harness over the recordings the speech harness already pins, plus four
hard cases built from them (a pause inside the request, words after a pause, steady noise
after the request, a cough), reporting endpoint p50/p95, runs cut off early, and runs that
never end. Publish it beside the speech table with the machine and the date.

**Done when** the harness prints a table, and the table is in `evals/` with its method.

**The test that fails without it.** The four hard cases must end, none may cut off early,
and the report must name every case it could not run.

### A4. A confirmation has never been answered by a person — path landed, person still unproven

Every confirmation so far was refused because a runner has nobody to answer it. The
behaviour is right and the path is unproven.

**Work.** A scripted person: a stand-in that answers yes, no and nothing, driven through the
real confirmation path on a real window in the Windows lane, with the answer's own sentence
recorded. This does not replace a person; it makes the path carry an answer end to end.

**What landed.** A stand-in person answers through the client's own `confirm.reply` door,
and the answer is judged by the gate's own rule: a yes runs, a no does not, silence is a no,
a yes that arrives after the deadline is not an answer, and the side that asked cannot answer
itself. Five tests, nothing mocked between the question, the answer and the rule.

**What remains.** A person pressing the button on a real desktop, and the Windows lane
showing it. The scripted person proves the path, not the hand.

**The test that fails without it.** Three answers, three outcomes, and a fourth case where
the answer arrives after the deadline and must not run the line.

## B. What a stranger can check

### B1. There is no task-success number at all — L

`evals/desktop/` holds 40 tasks, three phrasings each, checkers that read real state, and a
self-check that proves each checker can fail. It has never been run against a model, so the
one number a person wants before installing it does not exist.

**Work.** Make the runner record the model, its settings and the cost of each run; run it on
a Windows desktop against a free endpoint, or a local model where one is available; publish
success with a Wilson interval, the failures by name, and the machine and date. A run that
cannot happen is published as not run, with the reason, exactly as the speech table does.

**Done when** `evals/desktop/RESULTS.md` carries a run with its machine, its commit and its
interval, or carries a dated sentence saying what stopped it.

**Depends on** a Windows desktop and a model. The free paths in `src/drishti/free_models.py`
exist and need a key he creates; a local model needs no key and needs the hardware.

### B2. The gate on main is red — M

`ci` on main has failed for five heads running, and the Windows lane fails an assertion at
its cap while the five gated lanes pass. A red gate is the first thing a stranger reads.

**Work.** Reproduce the failing Windows assertion, fix it or fix the test's assumption, and
get one green `ci` on main that is not superseded before it finishes. Then keep it green:
the lane that fails is named in the run, not in a paragraph.

**Done when** one `ci` run on main is green, with every job's own conclusion recorded.

### B3. Nothing about our release can be verified by a stranger — M

Our own scorecard reads OpenSSF 5.5 with `Signed-Releases` 0, `Pinned-Dependencies` 0 and
`Fuzzing` 0, and `CII-Best-Practices` 5 because the badge is detected. The checksum and the rollback are real; the provenance is not.

**Work.** Pin every action by commit SHA (and add a test that refuses a tag); attach a build
provenance attestation to the installer from the existing OIDC identity, and verify it in
the same job that installs the build; add a fuzz job over the protocol parser and the
command grammar. None of it costs money.

**Done when** the scorecard's three rows move, the release page carries an attestation a
stranger can verify, and the fuzz job has run on main.

### B4. A signed installer — needs his decision

Signing needs a certificate, which is money, and it is his to spend. The work is ready to
describe: a CI step that signs and verifies the installer, and a release note that says which
certificate signed it. Until then the README keeps saying it is unsigned.

### B5. One document had drifted — closed, with one question left open

`docs/PLATFORMS.md` used to say macOS had never run while the macOS suite was green on a
runner. The table now names the run and the red, and `python3
scripts/ci/doc_refs_check.py` passes (512 references in 113 documents, 0 unexplained, on
20 December 2026).

**Settled against the runs, 20 December 2026.** Neither document was wrong. `7bd4092`'s `ci`
run `50425626203` has `macos` **success** and `windows`, `windows-312` and `windows-313`
**failure**, so the v0.1.9 release body's sentence - the five gated lanes were green on that
head - is true of the macOS lane. `docs/PLATFORMS.md` describes later heads and is right about
them: the most recent completed macOS job, `2808048b`'s run `50535573771`, **failed**. One
sentence is about a lane on one head, the other about later heads, and both stand.

### B6. Three scorecard rows cannot be measured on one box — M

Suite runtime, flaky tests and tests that fail when the fix is removed are all unmeasured.
They need a runner that runs the suite twice and a script that reverts a patch.

**Work.** A nightly that runs the suite twice on the same commit, records per-test outcomes,
and diffs them; and a mutation sample that reverts the source hunk of a named patch, runs the
test that names it, and records that it went red.

**Done when** the three rows carry numbers, or carry a dated reason.

## C. What the product cannot do yet

### C1. A control whose name we cannot read cannot be pressed — M

The element table is the strong route and it is the only route. A canvas, a game and some
Electron builds expose nothing, and today that is a refusal rather than a fallback.

**Work.** A second route that runs only when the first does not land: propose a point from a
free or local grounding model, check the point against the table and the frame before
pressing, and name every verdict that is not a check. A pixel that lands off the control
must be visible to the next turn instead of reading as a success.

**Done when** a described control that the table cannot name is pressed, with the check's
verdict recorded, and a point that lands on the wrong control is refused.

### C2. The model cannot see that the screen is still moving — L

A frame turn cannot tell a spinner from a still picture. An opt-in stream of frames while an
action runs would give the model the sense of time it does not have, and it is a cost in
tokens and in privacy, so it has to be a setting and it has to be bounded.

**Work.** A stream that sends a frame per changed region while a task runs, capped by rate
and by size, off by default, with the disclosure naming the increase in what leaves the
machine.

**Done when** a task that waits on a spinner stops waiting at the right moment in a fixture,
and the setting is off unless a person turns it on.

### C3. One model family is not a choice — M

A hosted default and a local path is not the breadth a person expects. Two things are
missing that cost nothing: a route through a coding assistant already signed in on the
machine, so no key is needed at all, and adapters for the realtime and computer-use model
families, so the voice and screen can go to one session.

**Work.** The first is an adapter and a config entry; the second is two adapters behind the
existing provider interface, with the same gate in front of them.

**Done when** a task runs with no key on a machine where that assistant is signed in, and a
realtime model can drive the same loop through the same gate.

### C4. One platform is not three — L

Windows ships. Linux is proven by tests and has no build, and macOS runs the suite and has
no input backend. Neither is a platform until someone uses it.

**Work.** macOS input and capture behind the same interfaces the Windows ones use; a Linux
build with the pill and the hotkey, which are Win32 today; and a hand run on each, recorded.

**Depends on** a Mac and a Linux desktop to prove anything. Without them this row is code
that has never run, which is what `docs/PLATFORMS.md` already refuses to pretend otherwise
about.

### C5. A watch cannot see pixels — M

A watch reads accessible text, so a download banner drawn in a canvas, a video frame or a
scanned page is a miss. OCR is the obvious answer and it is a dependency, so it has to be a
local one.

**Work.** A local OCR pass over the region a watch is pointed at, used only when the
accessibility tree has nothing to say, with its own sentence when the model is not installed.

**Done when** a watch finds text in an image fixture and says which route found it.

**In progress.** The reader is written and wired into the element table, not into the
watch: `structure/ocr.py` (tesseract over stdin, a box per word, a row per label),
`structure/ocr_read.py` (the tree first, the picture only when the tree has nothing a
person can press), and the client and a local session both feed it the frame they
already hold. A word box is clickable down to about 8 px of glyph height, measured; below
that the frame is enlarged and read once more. What remains is the watch itself, and the
language packs beyond English.

### C6. Nobody knows it exists — public now, and the front door is the work

The repository is public and the count of people who have used it is still zero. That is
no longer a decision to make; it is a set of doors to open. The front door is written:
`CONTRIBUTING.md`, `ROADMAP.md`, `docs/GOOD-FIRST-ISSUES.md` and the templates in
`.github/ISSUE_TEMPLATE/`. What is still missing is a person outside this project who has
used it and said so, and that is not something a file can do.

## The first three, and why

1. **A1, the panel in the default path.** It is the first thing a person sees and the
   smallest complete piece of work here.
2. **A2, a reply that can be stopped.** It is the first thing a person hears.
3. **B1, a task-success number.** It is the number that makes every other claim on the
   comparison page checkable, and we have none.

## What is not on this list

- Anything that needs a paid service. The free paths are named where a row depends on one,
  and a row that would need his money says so and waits for his decision.
- Copying a file, a table of constants or a design from another project. The rule in
  `docs/RESEARCH-NOTES.md` holds for every row here.
- A number nobody can reproduce. A row that cannot be measured stays unmeasured.
