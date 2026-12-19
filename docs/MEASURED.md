# Measured

Four numbers, measured on a real Windows desktop by
`scripts/ci/measure_latency.py` in `.github/workflows/latency.yml`, and printed
by that run. Nothing here is typed in by hand: both tables are the ones the
script prints, and the same tables are in the run's job summary.

| what | p50 | p95 | n |
|---|---|---|---|
| click | 81.4 ms | 94.9 ms | 30 |
| type | 156.2 ms | 184.2 ms | 30 |
| capture to plan | 46.7 ms | 78.7 ms | 10 |
| by-name targeting | 20 of 20 | - | 20 |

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
