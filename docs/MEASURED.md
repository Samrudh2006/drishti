# Measured

Four numbers, measured on a real Windows desktop by
`scripts/ci/measure_latency.py` in `.github/workflows/latency.yml`, and printed
by that run. A fifth set, from a Linux machine, is further down under "The instant
lane, on Linux" - a different script, a different machine, and named as such. A sixth,
from the `client-exe` job, is under "What a page costs to read": a third script, and the
only one of the three that reads a browser window. Nothing here is typed in by hand:
the tables above are the ones the script prints, and the same tables are in the run's
job summary; the page-read table below is the probe's own printed lines, quoted.

| what | p50 | p95 | n |
|---|---|---|---|
| click | 81.4 ms | 94.9 ms | 30 |
| type | 156.2 ms | 184.2 ms | 30 |
| capture to plan | 46.7 ms | 78.7 ms | 10 |
| by-name targeting | 20 of 20 | - | 20 |

The by-name row is the client's own `--click-name` path: it says a name resolves to the
right control, not that the engine's planner used names. The engine now records how each
line aimed (`by: name` or `by: pixel` on every journal line, counted by `engine/naming.py`
and printed by `drishti journal`), so the engine's own share is a number anyone can read
back from their own machine. There is no figure for it here yet: the counter starts with
the first run after it lands, and a number copied from the test fixtures would describe how
the team writes plans, not what the product did on a screen.

The typing row above is the record of run #5 and is not a claim about this
commit. Run #5 measured it on a build whose two fixed waits had become polls;
`type_text()` in `src/drishti/client/win_input.py` now types the line and sleeps
a fixed interval, so the 156.2 ms figure describes a build nobody can check
out. The README prints the row as not measured on this build until the latency
job is re-run against HEAD, and `scripts/readme_charts.py` leaves it out of the
chart for the same reason.

The same four, in their parts. Each part is measured on its own call, not
subtracted from the total:

| the parts | p50 | p95 | n |
|---|---|---|---|
| click: element tree read and name match | 80.9 ms | 84.8 ms | 30 |
| click: send the click and read the pointer back | 0.4 ms | 10.1 ms | 30 |
| type: bring the window forward and put the pointer in it | 104.6 ms | 136.0 ms | 30 |
| type: send the keys, then wait for the field to hold them | 51.8 ms | 53.1 ms | 30 |
| type: read the field back and compare | 0.1 ms | 0.2 ms | 30 |

Measured by run `latency` #5 (50209018274), started 2026-12-18T02:23:41Z at
commit `da6dc6c`, on a GitHub-hosted `windows-latest` runner: the `win25-vs2026`
image (20261213.340.1), Windows-10-10.0.26100-SP0, AMD64 Family 26 Model 2
Stepping 1 (AuthenticAMD), 4 cores, 16378 MB RAM, screen 1024x768, Python 3.11.9.
Offline: the provider is scripted and every socket is loopback. The JSON record
is that run's `latency` artifact.

**Before and after, same image.** Type was p50 603.5 ms / p95 626.2 ms in run #4
(`a1274c5`), whose typing path slept 0.2 s after focusing a window and 0.3 s after
sending keys. Both waits are now polls that end when the fact is true, with the
old sleeps kept as their deadline: the keys plus the wait for the field came to
51.8 ms, and the focus plus the pointer move to 104.6 ms, so neither wait was
load-bearing. 156.2 ms is
today; 603.5 ms is what the same measurement said before the change. Both are here
because a number that only ever improves is not evidence.

p50 and p95 are nearest rank over the samples named in `n`. No sample was
discarded, except the two warm-up runs before the capture-to-plan samples, which
are not counted in its 10.

The click number has moved between runner instances on the same image and the
same script: 73.6 ms (run #3), 77.2 ms (run #4), 81.4 ms here, and 124.6 ms on an
older image. The CPU is the difference. That is why the machine is named here, and
why these are not a claim about your laptop.

## What each number is

- **click, p50 77.2 ms / p95 107.7 ms, n=30.** One control, clicked by name
  through the client's own path: read the foreground window's UI Automation
  tree, match the name, send the click, read the pointer back within 8 px of the
  control's centre. The clock starts at the call that begins the read and stops
  when the pointer is read back at the control. Almost all of it is the read and
  the match (76.9 ms); the click itself is 0.4 ms. This is the whole wait a
  person has when they say "click Save", and it is mostly looking.
- **type, p50 156.2 ms / p95 184.2 ms, n=30.** One 38-character line typed into
  Notepad through the client's actor: bring the window forward and put the
  pointer in it (104.6 ms), send the line as unicode key events and wait for the
  field to hold them (51.8 ms), then read the field back and compare (0.1 ms).
  The clock starts at the call and stops at the read-back that shows the whole
  line. This was 603.5 ms until the two fixed waits behind it were replaced with
  polls; the doc keeps both numbers, above.
- **capture to plan, p50 46.7 ms / p95 78.7 ms, n=10.** One screen capture
  through the product's capture backend, one frame and one instruction over
  loopback to the brain, and the first command arriving back at the client. The
  clock starts when the capture starts and stops when that command arrives. The
  provider is the scripted one, so this contains no model inference at all: it is
  the floor of what a person waits, and not the number they see with a model.
- **by-name targeting, 20 of 20.** Clicks issued by name at 20 distinct controls
  in one window, with deliberate near-duplicates: "Save", "Save as", "Save all"
  and "Save and close"; "Settings" and "Advanced settings"; and "Accept all"
  carried by both a button and a label, where the button is the one that must be
  clicked. The control that was named has to run its own click handler, which
  appends its own name to a file; the figure is how many did. Three names that
  match nothing must click nothing, and did. This measures the reader, the
  matcher and the click. It does not measure a model.

## The instant lane, on Linux

A second set of numbers, from a second machine and a second script:
`scripts/ci/measure_instant.py`, on a Linux container with an X server (Xvfb), no
Windows and no model. It measures the fast path a person feels most often - a phrase
the grammar answers without asking a model - from the words in hand to the pixels
moving, plus one capture on its own.

| what | p50 | p95 | n |
|---|---|---|---|
| capture, one frame through the ladder | 6.3 ms | 6.7 ms | 30 |
| scroll: phrase in hand -> input posted | 0.9 ms | 3.0 ms | 30 |
| scroll: phrase in hand -> pixels moved | 11.5 ms | 27.0 ms | 30 |
| chord: phrase in hand -> input posted | 51.2 ms | 52.2 ms | 30 |
| chord: phrase in hand -> pixels moved | 58.5 ms | 61.6 ms | 30 |

The parts, each measured on its own call:

| the parts | p50 | p95 | n |
|---|---|---|---|
| scroll: match the phrase, plan the line, parse it | 0.2 ms | 0.3 ms | 30 |
| scroll: the safety gate | 0.4 ms | 0.8 ms | 30 |
| scroll: the actor turning the line into input | 0.2 ms | 2.4 ms | 30 |
| scroll: input posted -> the first frame that differs | 9.9 ms | 24.9 ms | 30 |
| chord: the same three, in order | 0.2 / 0.5 / 50.2 ms | 0.3 / 0.9 / 51.2 ms | 30 |

Measured 2026-12-19 on a Linux container, kernel 7.3.4, x86_64, one core of an
Intel Xeon Platinum 8375C at 2.90 GHz, 1993 MB RAM, a 1280x800 Xvfb screen,
Python 3.12.16, at commit `8e97aa5` plus the change that added the script. The
phrases were `scroll down` and `press ctrl+k`, against a Tk window with a long
list and one chord that repaints a band. The pointer sat at 640,400. Each sample
was one phrase: the clock started as the phrase was handed to `drishti.instant`
and stopped at the first captured frame that differed from the frame before it.

Two facts in that table are worth reading before quoting it:

- **The chord is 50 ms of a fixed wait.** `KEY_SETTLE_S` in `actor.py` is 0.05 s,
  slept after the keys are posted so the toolkit has applied them before the next
  line runs. 50.2 ms of the 51.2 ms is that sleep, not the machine. The scroll
  path has no such wait, which is the whole difference between the two rows.
- **The first grab costs 36.7 ms and is not in the table.** It opens the capture
  backend's X connection, which the product pays once at startup. It is printed by
  the script and left out of the 30 samples for the same reason the capture-to-plan
  samples above leave out their two warm-ups.

What this run cannot say, said rather than estimated:

- **The Windows rungs were not measured.** WGC, PrintWindow, BitBlt and DXGI are
  ctypes calls into Windows; on Linux they report unavailable and the ladder falls
  to its floor, which is `mss`. The 6.3 ms is the floor rung on this machine, not
  the Windows ladder. `windows_rungs_measured` is false in the record. Run the
  script on Windows for those.
- **The wire is not in it.** The gate and the actor are in one process here; a
  packaged client is a separate process and the line crosses a WebSocket. These are
  the floor of that wait, not the packaged product's number.
- **No model is in it.** The instant lane answers from code, which is the point of
  it. A planned line is a different wait, and it is the one under "The wait a person
  actually has" below, still not measured.

## What a page costs to read, and what starting the client costs

The rows above are Notepad and a Tk window. A Chrome window is the one the product is
asked to read most, and the probe that proved a page's own text is in the element table
now times the read as well: `scripts/ci/client_page_content_check.py`, in the `client-exe`
job, run 51573983574 on head `dcc1295f`, on the `windows-latest` image. These are the
probe's own lines, quoted:

```
floor cost: ping before 1842 ms, the helper said 1
floor cost: a title nothing is called before 1626 ms, 0 elements, ok=False kind=unavailable
walk cost: max_depth=8 attempt=1 2394 ms, 43 elements, deepest=8, per depth [0:1 1:2 2:1 3:2 4:4 5:6 6:8 7:13 8:6]
walk cost: max_depth=8 attempt=2 2715 ms, 43 elements, deepest=8, per depth [0:1 1:2 2:1 3:2 4:4 5:6 6:8 7:13 8:6]
walk cost: max_depth=16 attempt=1 2247 ms, 48 elements, deepest=10, per depth [0:1 1:2 2:1 3:2 4:4 5:6 6:8 7:13 8:6 9:3 10:2]
walk cost: max_depth=16 attempt=2 2362 ms, 48 elements, deepest=10, per depth [0:1 1:2 2:1 3:2 4:4 5:6 6:8 7:13 8:6 9:3 10:2]
floor cost: ping after 2702 ms, the helper said 1
floor cost: a title nothing is called after 1907 ms, 0 elements, ok=False kind=unavailable
```

| what | first | second | what it contains |
|---|---|---|---|
| a ping: the client started, nothing read | 1842 ms | 2702 ms | the packaged exe's own start, up to its first answer |
| a read of a title nothing is called | 1626 ms | 1907 ms | the start, plus the window lookup, no tree walked |
| the page at max_depth 8 | 2394 ms | 2715 ms | 43 elements, deepest 8, and the marker not among them |
| the page at max_depth 16 | 2247 ms | 2362 ms | 48 elements, deepest 10, the marker and the button among them |

**The start is the whole of it, and the walk is not measurable on this page.** The floor
samples span 1626 to 2702 ms and the page reads span 2247 to 2715 ms, so the page read
sits inside the floor's own spread: no part of those seconds can be attributed to walking
Chrome's tree. The floor is measured twice, before the walks and after them, so a cold
file cache on the job's first read cannot be mistaken for the walk's cost - and the ping
after the walks was the slowest sample of the four, which is the runner, not the order.

The depths differ by five elements and nothing else. Both walks are identical to level 8;
depth 16 adds three elements at level 9 and two at level 10, which is where the marker
text, the paragraph and the button sit. The spread within one depth (321 ms between the
two depth-8 attempts) is larger than the difference between the depths (147 ms one way,
353 ms the other), so no millisecond figure for the extra depth is quotable from this run.

**What this means for a person, and what it does not.** The probe starts a packaged
`drishti-client.exe` for every read, and that exe is a onefile build, so every figure
above carries the bootloader unpacking the archive. The product does not pay that per
read: `docs/STRUCTURE-AND-SKILLS.md` keeps one process per line, "not a process per read,
which would pay interpreter and COM startup on every" read. So the seconds in this table
are what a person waits when they **launch** the client, and the walk of a Chrome page is
not a latency they pay per task on this evidence. A cold start of about two seconds is
its own product problem, and it is a different fix from anything in the reader.

### What starting the client costs, on its own

The start is a product cost of its own, and it is the only number in this section that a
person pays on a normal run: 1842 ms and 2702 ms for the packaged client to answer a ping
with nothing read, in run 51573983574 on head `dcc1295f`. That is what a person waits
after double-clicking the shortcut, once per session, before the client can do anything.

A warm start is not cheaper on this runner. The two ping samples are the cold one, taken
before any other read in the job, and the warm one, taken after four page reads; the warm
one was 860 ms slower. That is a shared runner's variance rather than a property of the
warm path, and it is the reason no difference between cold and warm is claimed here: two
samples cannot separate them, and the honest reading is that the start is between about
1.8 and 2.7 s on this image either way.

What it cannot say: one page, on one shared runner, with no model in it; and the "start"
here includes everything the exe does before its first answer, not only the bootloader.
The first figure of this kind, from run 51570308348 on head `9d13bcb4`, was 2341 and
2742 ms at depth 8 and 2628 and 2726 ms at depth 16, with no floor measured beside it -
which is why it was published with the start unnamed rather than as the walk's cost.

## The six clocks, named

`scripts/benchmark_desktop.py` publishes six clocks, and these are the six: the same
names and the same two marks as `drishti.clock.CLOCKS`, which is the table the session
log prints and the protocol's `clock.report` carries. The benchmark keeps its own two
figures above (`request_to_first_fixture_action_ms` and
`request_to_terminal_observation_ms`) because they are what a person feels; these six
are where the time inside that wait went.

| clock | the gap | why it is worth publishing |
|---|---|---|
| observation | the frame the model saw -> the request that carried it | the loop's own cost before the model is asked; a regression here is our capture and prompt assembly, not the provider |
| transport | the request sent -> the response headers back | the wire and the provider's first byte; it separates a slow model from a slow connection |
| inference | the headers -> the first token of this command's line | the model writing; the only clock a model choice moves |
| dispatch | the line is complete -> the input is posted | the safety gate and any risk decision, paid per line; a slow decision is a slow action |
| app_response | the input is posted -> the first frame that changed | the machine reacting; with a scripted provider this is the desktop, not the model |
| feedback | that changed frame -> the next request that includes it | what the loop pays to learn the screen moved; it bounds how many turns a task can afford |

A clock with no sample is published as unmeasured with its reason and never as a zero,
because a zero reads as "instant". The report also names every unmeasured clock in its
`not_measured` list, so a clock cannot quietly disappear from the table.

**What the benchmark publishes today: all six unmeasured, and why.** The six marks are
the planner loop's own (`drishti.clock.ActionTiming`, recorded at the end of
`drishti.brain.Brain.run` and written into the run log as one `timing` record per
command). A serve-mode session - the one the benchmark drives - hands each line to the
engine adapter (`engine/adapter.py`), which records no marks of its own, so the run log
holds `task_start` and no `timing` records at all. The benchmark reads that log, so the
honest publication is six rows with the reason each is missing rather than six numbers
the run never took.

What would put numbers in the table, in the order worth trying: the adapter recording
the same marks it already reaches (it traces the task start, the line handed to the
sink, and the change check, which are five of the six moments), or the planner loop
keeping its own dispatch so its marks survive. The reader, the table and its tests are
in place either way; `tests/test_benchmark_clocks.py` holds the list to the product's
own six and reads a real record to prove the reader works.

## If you are holding another project's number next to ours

A click or type figure means nothing without its span, and spans differ between
projects. Ours are named above and split into their parts: our click total is
almost all element tree read, and our type total is almost all fixed waits before
and after the keys. A figure that measures only the input call, or that excludes
a focus step, will look several times smaller than ours for that reason and not
because it is faster.

So before setting two numbers side by side, ask what each one spans. This file
does not print another project's latency next to ours, because we have not read
the method behind those numbers and a comparison we cannot state in one sentence
is not one we should publish.

## What these numbers are not

- **Not a laptop, and not a person.** The machine is a shared CI runner, named
  above. Its CPU is shared with other jobs and its desktop is not a person's; a
  laptop with a busier screen will read the element tree more slowly.
- **Not a model.** Every plan is scripted. No model latency is in any of these
  four numbers, and the capture-to-plan figure would be many times larger with
  one.
- **Not speech.** Nothing here has met a microphone.
- **Not a benchmark of the fixture.** The 20-task desktop benchmark in `evals/`
  is a private scorecard for the harness and the routing, and stays private. The
  accuracy above is targeting on a real window, which is a different claim.

## How to repeat it

Actions -> `latency` -> Run workflow, on any branch, or on Windows from a
checkout:

```sh
python scripts/ci/measure_latency.py --out latency.json
```

The script prints both tables and writes `latency.json`, which carries the
machine's facts, every sample, every part, and any problem it hit. A phase it
cannot run exits non-zero with the reason rather than printing a number.

## The wait a person actually has: speech end to the first line

Every number above is honest about its own span, and none of them is the wait a
spoken request costs: the capture-to-plan figure starts at a capture, uses a
scripted provider, and has never met a microphone. The row for the real wait is
**not measured yet**, and it is written here rather than left out so the hole has
a name and a method.

**What the number is.** From the moment the recogniser says the utterance is over,
as the client stamps it on `input.audio.end`, to the moment the client begins to
carry out the first command the brain sent. The first line the client executes:
not the plan being ready, not a thought on the pill, and not the reply finishing.
Each segment is a gap between two marks (`src/drishti/spoken.py`):

| segment | from | to | what it contains |
|---|---|---|---|
| recognition | heard_end | recognised | the audio still on the wire, then speech to text |
| gate | recognised | routed | the safety gate on the request, the intent match, the instant lane, the split, the task |
| context | routed | asked | a fresh frame and the element table: evidence, not inference |
| planning | asked | planned | the model, streamed to the first command line |
| dispatch | planned | sent | the per-line safety gate, the rate limit, the label |
| transport | sent | executed | the wire, and the client picking the line up |
| **total** | heard_end | executed | the whole wait |

**What is not in it.** The person's speaking time, which they chose. The input
itself (a click landing, keys arriving): that is the click and type rows above.
And any turn that stopped for a confirmation, because the wait after the question
is the person's think time and not the product's latency. Those turns are recorded
with the reason and refused by the scorecard instead of being averaged in.

**How it is measured.** `scripts/ci/measure_spoken.py` runs the real brain server on
a loopback port with the real recogniser and the real provider, and the repo's own
conforming client (`drishti.harness`) sending a frame, the audio, and the release.
The clock is the session's own: `DRISHTI_TIMING=1` turns it on, the record is one
JSON line per turn, and with timing off every call site costs one comparison.

```sh
python scripts/ci/measure_spoken.py --audio <clips> --provider llamacpp: \
    --base-url http://127.0.0.1:8080/v1 --runs 10 --out spoken.jsonl
python scripts/ci/measure_spoken.py --definition   # the marks, and nothing else
```

**What it costs to publish it.** Three spoken styles (plain English, romanised
Telugu-English, Telugu script), the local model the product ships with, the machine
named, p50 and p95 per segment, and the sample size. The shipped default is a
vision model (`qwen3-vl:2b` at CPU speed per `docs/LOCAL-MODELS.md`), which needs
about 2 GB of weights resident; a machine that cannot hold it cannot produce this
row, and the honest answer there is the total with the planning segment named as
the hole rather than a smaller model's time passed off as the product's.
