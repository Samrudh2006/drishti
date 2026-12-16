# Mining the neighbours: what we read, what we took, what we left

The rule for this pass, from the user: read the code, understand the approach, write
our own, credit the idea in README CREDITS. Never copy files. Permissive licences
only: no GPL or AGPL code, tables or constants anywhere in this tree.

Every entry below says what the project actually does, the one idea worth taking,
where it lands in our tree, and its licence. A licence was checked on the project's
own repository page on 2026-12-16.

## microsoft/CUAWright - MIT

A minimal unified interface for browser and desktop agents. Its thesis is that a
coding model with a **terminal** beats a model that emits one action per step: the
model writes a Playwright or shell script, runs it, reads the output, and keeps the
script.

**Idea taken:** a job that will happen again should leave behind a *script*, not a
transcript of clicks. That is the same shape as our recorded `replay.json`, but it
generalises past elements: the artefact of a successful run is a runnable file that
can be reviewed, edited and re-run.

**Lands in:** the skill-drafting mode (`drishti skills` / recorder). A draft skill
gains an optional script beside its `replay.json`, and the draft stays in review mode
until it is accepted once.

## microsoft/Hybrid-Computer-Use - MIT

A unified programmatic, semantic and visual interface for general agents: an app's
own programmatic surface first, the accessibility tree next, pixels last, with MCP
exposing the same surface to coding agents.

**Idea taken:** the three tiers are ordered, and the order is the design. Our route
ladder already has this shape (window/app command, UIA, CDP, keys, pixels) and
`docs/STRUCTURE-AND-SKILLS.md` now documents it as a coverage table. The piece we
borrow is the framing: the *programmatic* tier is per app, not one generic API, and
it is worth writing one adapter per app family that has a real API.

**Lands in:** `repair.ROUTES` (already the same order) and the tiers table. An
adapter-per-app registry is planned.

## pipecat-ai/pipecat - BSD-2-Clause

A frame-based pipeline for realtime voice: audio, text and control frames flow
between processors, each frame timestamped, so latency can be measured per stage
rather than guessed at the end.

**Idea taken:** two things. Frames carry their own timestamps, so a slowdown can be
attributed to a stage (our timing module measures stages, and this confirms the
approach). And **barge-in**: when the user speaks while the assistant is talking,
the in-flight speech is cancelled, not queued behind it.

**Lands in:** the speech stream and the live loop; the cancellation state machine is
being written as its own tested piece rather than folded into the loop.

## livekit/agents - Apache-2.0

An agent session with a job lifecycle: turn detection, preemptive generation (start
generating before the user finishes), and recovery when a detected interruption turns
out to be noise.

**Idea taken:** preemptive generation only up to the point of *acting*, and a
**false-interruption recovery**: if the "interruption" was a cough or a door, resume
the sentence instead of starting over, and do not lose the plan. Both are pure state
machines and both are testable without a microphone.

**Lands in:** a new `drishti/voice/turns.py`, with tests, and then the live loop.

## What we deliberately did not take

- Anything under GPL or AGPL, including tables of constants. A licence check is the
  first thing done on every candidate, before reading for ideas.
- Any design that needs the project's own hosted model or account. Our default has
  to run on the user's machine with free or local models.
- One-action-per-step agent loops as the primary design. They are easy to write and
  slow to use, and the latency lands on the user.

## Still to mine

- The top Windows automation projects for a per-app programmatic adapter list.
- Local speech models with permissive licences (STT and TTS), for the offline path.
- Any published latency budget for a voice turn, so our numbers can be compared with
  someone else's rather than only with our own.
