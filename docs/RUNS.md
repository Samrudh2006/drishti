# The runs this tree quotes

A number from a run is only checkable if the build it measured is written down
next to it. This file is where that goes, starting with the comparison run.

## The four-product comparison, 19 and 20 December 2026

One machine, Ubuntu 24.04, X11, one window, one instruction. This build and
three published alternatives, each started on its own isolated desktop session,
with the click count read at the test window's own Save and Cancel callbacks and
the screen read by a separate process. The comparison page carries the full
table; `docs/compare.html` is the page.

This build: a staged package with no tag, built by hand from the tree and checked against
its own digest before it started. The page calls it "Drishti 0.1.10, the staged package" in
all four of its rows, and 0.1.10 there is a name the page uses rather than a version: there
is no `v0.1.10` tag and no release carries that number.

### What this record does not have

The tree holds no tag, no digest and no build record for that staged package.
Tags stop at `v0.1.9`, which is the last tag and the only published release, and
`docs/PLATFORMS.md` records the same gap for the later staged artifact: no tag,
no published digest, and 0.2.0 as the number in the tree rather than a version a
release carries. The four numbers below exist only on the page. So a reader can
see what was measured and cannot yet check which artifact was measured, and that
is a gap in the record rather than a smaller claim. Until the digest and the
build date are written here, the build named on the page rests on the run's own
note.

### The four rows, as the page carries them

| The trial | What was done | Result |
| --- | --- | --- |
| the documented named command | `--click-name Save` on the standard window | 1 click, 0 cancels, 0.201 s from invocation to the callback |
| the standard instruction | the same sentence every product was given | 0 clicks, 0 cancels; stopped before a plan was made, and no completion time was measured |
| the Chrome Find example | the same Chrome Find example the alternative passed, from the same page state | exit 1 at about 6.37 s of process wall; no Find box and no highlight |
| an explicit dry run | the simulated model, `fake:demo` | exit 0, 0 clicks, 0 cancels, and no frame reached the brain |

The three alternatives' rows, their packages and the digests they were checked
against are on the page, one row per trial.

## Adding a run here

Name the artifact, how it was verified, the date, and every number the page
quotes from it. A run whose artifact cannot be named belongs on the page with
that said out loud, not with a version that reads like a tag.

## The action journal, and the gate's decision

Every run keeps `journal.jsonl` in its runs folder: one hash-chained record per line, so
a record cannot be edited or removed without breaking the chain, and `drishti undo` reads
the same file. What a reader looks for after a run that did something surprising is the
`safety` record on the line in question:

```
{"line": "press Save", "sent": true, "by": "gate",
 "action": {"safety": {"action": "allow", "verb": "press", "tier": "changing",
                       "answer": "attested", "confirm_id": "c_000000000012",
                       "reason": "ordinary work - you confirmed it",
                       "as_written": "press Save"}}}
```

`line` and `as_written` are the exact bytes the decision was made about, not a rendering
of them. `answer` says how a person answered - `attested` for a click on the desktop
pill, `remote` for a phone, `terminal` for `drishti run`, `none` for a line that was
allowed without being asked - so "who approved this press" is a fact in the file rather
than an inference from a sentence.

Both entry points write it: the window (`drishti serve`, the packaged client) and the
terminal (`drishti run`). That symmetry is a test, not a hope:
`tests/test_gate_at_the_boundary.py::test_the_terminal_run_records_too`.

The terminal run wrote no journal at all until this change, so the first `drishti run`
after it will create `journal.jsonl` where there was none. That is the record starting,
not a bug: the file lives under the data folder (`config.py` resolves a relative
`runs_dir` against `data_dir`), so nothing appears in a checkout.

A state-changing line that reaches the sink with no gate decision recorded for those
bytes is refused before anything is sent, and recorded with `action: "deny"` and a
reason that starts `no_gate_pass`. That is the shape of the fault this record was added
for: a recovery path used to press Ctrl+A and then Backspace through the executor with no
gate, no question and no token, and every job stayed green because nothing wrote down
what had been decided - or, in that case, that nothing had been.
