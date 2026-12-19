# Live mode: what closing it does to work in flight

Live mode is a conversation with a planner working behind it. Three different closes end
parts of that, and they do not do the same thing. This page records which one cancels
what, because the difference is invisible from outside and it was checked rather than
assumed.

## Delegation, in one paragraph

The live model asks for long work with its `task` tool, `op: delegate`
(`engine/live/agent.py`). That starts a **session-level** planner job (`Session.start`)
and attaches a watcher (`_watch_delegate`) whose only job is to send one line back when
the job ends. The job is not the live session's; the watcher is.

## The three closes

| What ends | What is cancelled | What happens to a delegated job |
| --- | --- | --- |
| `stop` - the person stops the turn, or the live model calls its `task` tool with `op: stop` (`Session.stop`) | the live session's tool tasks, the transcription job, the planner job; the current task is marked **stopped** in the store | cancelled, and the store says stopped |
| the live session ends (`Session.live_stop` -> `LiveAgent.close`) | every task the live agent owns, the delegate watcher among them, then its provider backend | **keeps running** - it is the session's job - and its outcome (done or stopped, with notes) is recorded and published to the app |
| the app closes (`Session.close`) | `live_stop(notify=False)` first, then `stop(False)` | cancelled, marked stopped, and the store is saved |

## Why the middle row is correct

Closing the live session cancels the watcher and not the job. The job was asked for as
background work - the tool description says it runs while the person keeps talking - so
ending the conversation should not end it. It is also not orphaned: its outcome reaches
the app through the task store, which is where a background job reports.

What is lost is only the one-line note the live model would have received, and that is
the shape rather than a fault: a conversation that has ended should not be the thing that
announces a background job. If a delegated job ever needs to announce itself after the
conversation is over, that belongs in the app's own task list, not in the live session.

## Where to look

- `engine/live/agent.py`: `close`, `cancel_tools`, `_watch_delegate`, the `task` tool.
- `server/session.py`: `stop`, `live_stop`, `close`.
- `engine/tasks.py`: the store's statuses and what `stop` writes.
