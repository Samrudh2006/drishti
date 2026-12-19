# Faults found on the Windows lane, and where they live

Two defects were found by running the product on a real Windows desktop on 19 December.
Both are recorded here because a lane that rewrites a file has to know what the file was
already doing wrong, and because "ours does not inherit this" is a claim worth being able
to check.

## The text inside a field never reached the done-verdict

`src/drishti/structure/uia_win.py` reads a control's text with `GetValuePattern` for the
roles `edit`, `combobox`, `document`, `spinner` and `text`. `src/drishti/client/ax.py`
builds the element table that the engine sees and did not copy that value: it carried
`title` and `dialog` and nothing else.

`src/drishti/engine/adapter.py` decides whether a task is done by looking for the text the
person asked for among the table's values, so with no `value` key anywhere it could never
find the word it was looking for, and ended a real run `unverified` with the word on
screen. It also returned "cannot tell" whenever the table had changed, and a field that
fills *is* a change.

Fixed in `402b6c8`'s tree by carrying `value` in the table and by checking the requested
text before the changed-table exits. `tests/test_the_field_text_reaches_the_verdict.py`
holds one assertion per link, including the old behaviour.

## A native crash while the client's loop thread builds its event loop

`src/drishti/client/__main__.py` runs the asyncio loop on a worker thread named
`drishti-loop`, and on Windows that thread takes `Windows fatal exception: code
0x80000003` while garbage-collecting inside `new_event_loop`. The stack in the lane's log
is `_weakrefset.__init__` under `asyncio/windows_events.py` under `runners.py`, called from
`run_the_loop`. The suite then ends without a summary, which is why the lane's only error
line was an exit code.

Not reproduced with `tests/test_client_entry.py` alone: five runs, all green. So the fault
needs something the wider suite does first, and the damage is earlier than where the GC
reports it. The open question is whether the loop thread ever entered a COM apartment
before a COM-using module was touched on it.

## Two holes in the gate that let these through

The suite runs on Windows only in the lane that now installs the element tree; before
19 December that lane installed `.[dev]` and could not see a single control, and it said
so only as a warning. It now fails the job instead.

The provenance test that compares `clients/` against the pinned upstream checkout skips
with a reason when no checkout is present, which is every local run. A local gate can
therefore be green while the record it checks is false; it caught exactly that twice on
19 December, once for a Rust file inside the vendored gate crate that gate-removal has since
        deleted, and once for a cited commit hash
that did not exist in this history.

## A test that ends with a live thread has not finished

Was `tests/test_uia_bulk.py::test_a_window_that_stops_answering_is_given_up_on` leaving one
`uia-read` thread running after the test returned, on every full run. Fixed: `Worker.stop()`
puts the sentinel and joins, and ends the threads it abandoned inside a call that never
returned; the reader closes its worker and the tests close theirs. `test_reader_worker.py`,
`test_uia_bulk.py` and `test_session_capture.py` now end with no surviving thread. The
general rule stands and the rest of the family is tracked here: a thread that outlives its
test is a test that has not finished.

## A stop test that fails only when two files run in one invocation

Reproduced once, not since:

```
python -m pytest tests/test_engine_multi_task.py tests/test_stop_keeps_what_was_sent.py
  tests/test_engine_multi_task.py::test_stop_ends_the_running_task_and_keeps_the_queue
  AssertionError at `assert "type hello" in last and "open Calculator" in last`
```

The same test alone passes, the pair in the other order passes, and the file on main passes.
It only appeared when the two files ran together, which is the shape of shared state between
two test files - each starts its own server and its own harness, so the state is not obvious.
It is written down rather than closed because a red that reproduces one time in some orderings
is what becomes an unexplained CI failure later; whoever next sees it has the command.

## An instruction can be accepted and never put on the wire

`tests/test_engine_multi_task.py::test_stop_ends_the_running_task_and_keeps_the_queue` passes
five times out of five on Linux at `760a9146` and failed on `windows-313` of run `50533154200`
with `{'open Notepad': 'stopped', 'type hello': 'queued'}` - `open Calculator` left no task and
no sentence.

The stop and the instructions travel on the same socket, so they are ordered: anything that
reached the wire before the stop is read before it, and `c9fee0c1` admits each of those as a
queued task. So the loss is before the send - **the client accepted the third instruction and
did not put it on the wire before the stop overtook it.** On a fast box the three sends land
first; on a slow runner they do not.

**"Read off the wire" is not "sent by the person", and the guarantee is a two-party property:**
the client must put what it accepted on the wire or name what it did not, and the server must
admit what it read or name it. The server half exists. The client half does not.

Two shapes, neither taken yet: the client does not stop until its accepted work is on the wire,
or the stop waits for the send queue to drain. A design change, not a patch at 2am.
