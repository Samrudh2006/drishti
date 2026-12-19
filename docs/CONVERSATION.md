# The conversation boundary: a task, a sentence, or a conversation

Every utterance a person says to Drishti leaves the admission path as exactly one of
three things, and never as nothing:

| outcome | what happens | where |
|---|---|---|
| **task** | it becomes a task and is planned | `Session._start`, `Session.hold` |
| **sentence** | it is not acted on, and a sentence says why | `Session.converse` |
| **conversation** | it is answered from what the session knows, and no task is created | `Session.converse` |

The reason the boundary exists at all is a failure a tester hit before it did: a
rhetorical "why all this OBS?" was treated as a command, and the agent clicked OBS. In
Telugu and Tenglish questions are everywhere in speech, so the gate runs before
anything is queued. It is also the reason the boundary is asymmetric - see the
crossovers below.

## Where the decision is made

One function decides, so a test, a report and the session cannot disagree:

- **`drishti.intent.classify(text)`** - what kind of utterance this is: instruction,
  question, aside, greeting, dictation, uncertain. It reads Telugu script, Devanagari,
  Tenglish in Latin letters and English, because that is how this person talks.
- **`drishti.intent.lane(text)`** - which of the three outcomes that kind takes. This
  is the boundary, in one function.
- **`drishti.intent.is_conversation(intent, text)`** - greetings and asides, and the
  questions that are about Drishti rather than about the screen.
- **`Session.converse(text)`** - answers the turn and creates no task.
- **`drishti.server.converse.reply(...)`** - the sentence itself, built from what the
  session knows: what it is doing, and what was said and answered before.

`drishti run` and Live already gated on `intent`; the server session, which is what the
app talks to, did not. It does now, and `Session.hold` - the second door into admission,
where an instruction that arrived while a stop was landing is taken - asks the same
question, because a boundary with a second door is not a boundary.

## The other direction: the same exchange continues

A task is planned with the conversation in front of it. The session keeps what was
said and what it answered, in memory, for the session only, bounded to six turns and
thirty minutes, and hands it to the planner as a fenced, untrusted hint.

This existed before 20 December and did nothing. `Session.history` returned nothing
unless the client had sent a `memory.set` first - and **that event has no sender
anywhere in the tree**: the Rust client defines it, maps it, and emits it nowhere, and
the Python client never mentions it. A feature whose only switch is a message nothing
emits is not a client bug; it is a feature that was built, tested and dead. A probe
against a real brain over the real socket showed the second instruction's prompt
carrying the task, the screenshot and the turn counter and nothing about the first.

The gate is gone, and the mode filter with it: a person who switches from dry-run to
drive is in the same conversation. An empty `memory.set` still clears it, because that
is the app saying forget. Every task that ends is recorded, from `publish_tasks` rather
than from the planner alone, so an instant command, a media key and a close are in the
conversation too, and a sentence that was not taken is recorded as well - otherwise the
next sentence reads as the first.

## Measured

`tests/test_conversation_boundary.py` is the matrix: 37 utterances, 15 conversational
(his own phrases, spelled as he types them), 21 task instructions and 3 questions about
the screen, and 1 dictation.

- **task → not-task crossovers: 0.** This is the number that matters. A person who says
  "open Notepad" and gets a chat reply has lost the product.
- **conversation → task crossovers: 0.**

`tests/test_a_follow_up_is_understood_in_context.py` is the end-to-end proof: a real X
server, a real GTK window, the real client and the real brain over the protocol's
socket, and a loopback model endpoint that answers from the prompt it is handed. The
greeting is answered and planned by nobody; the task after it reaches the planner; the
sentence after that is planned from a prompt that carries the first task and its result.

Three readings of the classifier were wrong in the direction that costs the product,
and the matrix holds them shut: "open Notepad" was an **aside** because "no" is inside
"Notepad" (an imperative now outranks an aside, and aside words match as whole words);
"ok open notepad" was an aside because the verb was not the first word (leading fillers
are skipped); and "hi" was **uncertain**, so it was asked whether it was a task (a
greeting is its own kind).

## What this boundary deliberately does not cover

A boundary page that does not name its own holes is marketing.

- **Open-ended talk.** "tell me a joke" is answered from what the session knows - what
  is running, what was said last - and not by a model. A model turn with no screen
  frame is a bigger change than this page describes, and a sentence that is true beats
  a model's guess about a screen it was not shown.
- **Telugu-script sentences.** A reply carries one language-matched word ("Hi mawa.",
  "నమస్కారం.") and the sentence in English. A nearly-right Telugu sentence reads worse
  to a Telugu speaker than a clean English one; the language work is separate.
- **Questions about the screen** go to the planner, not here. "What does this error
  say" is answered by reading the screen; a sentence would be a guess about something
  nobody looked at.
- **Doubt is a task.** `uncertain` falls through to the task path, so an instruction
  phrased unusually still runs rather than being asked about. The cost is that a
  strange greeting becomes work; the cost of the other choice is an instruction that
  never ran, which is worse.
- **`hold()`** was open when this page was first asked for and is closed now: it asks
  the same question, and a greeting typed while a stop lands gets no task.

### Nine events the brain handles and nothing we ship sends

The `memory.set` finding was not unique. Taking every inbound event in
`clients/protocol/src/event.rs` whose name the brain handles, and looking for a sender
in `clients/{windows,core,linux}` (by `ev::` constant) and in `src/drishti/client` (by
wire string), nine are sent by neither:

| event | what it was for | what is dead |
|---|---|---|
| `memory.set` | the client's memory note | the conversation gate above; the feature itself still has no sender |
| `task.activate` / `task.dismiss` / `task.finish` | the app's task list: re-run, dismiss, finish | the list cannot do any of the three |
| `answer.insert` | the Insert button | `insert_answer` is built, tested and unreachable |
| `live.start` / `live.stop` | Live mode | Live cannot be started from any shipped client, only from the CLI and benches |
| `routines.set` | saving routines | `self.routines` is always empty, so the whole routines lane never fires |
| `draw.event` | the person clearing or moving drawings | `draw_notes` feedback never arrives |

Read that table as a list of features that are built, tested and unreachable - the same
shape as the gate above, each one a lane whose only switch nothing sends. It is a grep
and not a proof: a sender built from a computed name would be missed, and a client
outside the three trees named above is not searched. Every row wants one confirmation on the sending side before anything is called
dead.
