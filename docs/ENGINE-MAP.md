# Replacing the engine, module by module

The map for taking the vendored tree out of the product without ever leaving a
hole where nothing works. Counts are lines of Python and Rust on disk, blank
lines and whole-line comments excluded, from `scripts/engine_ratio.py`; the
per-package numbers below are raw `wc -l` and include comments, so they read
slightly higher than the ratio's total.

Ours at `3ca80b4` (2026-12-18): 53,635 lines in `src/drishti` across 237 files.
Vendored code the product imports: none - `src/vendored` was replaced module by
module and is gone. The 13,428 lines of Rust in `clients/` were all reference at
that commit: not built, not imported, not shipped. Since the protocol phase the
wire-contract crate `clients/protocol` is ours, and the script counts its Rust under
ours - 2,538 lines in 11 files, with 11,491 lines in 50 files still reference.
Re-run `python scripts/engine_ratio.py` for the tree you are in; the counts move
with it.

The table below is the map of what the vendored Python brain contained and where
each part went. It is a record of the replacement, not a list of what is left. The
status column is the state of the replacement when each row was written, not
today's tree: `src/vendored` is gone and the product imports none of it, so a row
that says "none" or "theirs" is describing the hole that row was written about.
Which modules still carry upstream text, and how much, is `docs/ATTRIBUTION.md`.

## What is vendored, what it does, and what we have

| package | lines | what it is | ours, and how far |
|---|---|---|---|
| `providers/` | 3,427 | 14 model providers: OpenAI, Anthropic, Gemini, OpenRouter, DeepSeek, Vercel, ChatGPT, realtime and live variants | `engine/provider/` has 4 (openai, anthropic, gemini, registry) plus the wire format. Partial |
| `server/` | 2,387 | the websocket session the client talks to: task store glue, modes, plan preview, instant lane, queue, routines | `engine/session.py` (483) handles direct tools and the engine bridge; the vendored session is still what a client connects to. Partial |
| `brain/` | 2,229 | the agent loop: turns, prompts, decisions, gate wiring, recovery, flight, guide | `engine/loop.py`, `decide.py`, `gate.py`, `policy.py`, `recover.py`, `flight.py`, `select.py`, `adapter.py` - 1,700 lines. Runs a task end to end; the guide, draw and point paths are missing |
| `live/` | 1,815 | continuous live mode: streamed audio plus acting, resolvers per provider | none |
| `cli.py` | 1,653 | `serve`, `doctor`, `first-run`, `bench`, `elements`, config commands | `cli.py`, 863 lines. Partial |
| `act/` | 1,480 | input injection backends (Windows SendInput, macOS Quartz), executor, mapping, interrupts | `client/win_input.py`, `actor.py`, `typing.py`, `act/background.py`, `act/win_post.py`. Drive mode and background posting (window messages to one app, with the fallback said out loud) |
| `audio/` | 1,434 | STT, VAD, microphone sources, utterance assembly, local speech | `voice/mic.py`, `stream.py`, `turns.py`. Partial |
| `point/` | 895 | pointing and gestures on screen | none |
| `decide/` | 871 | decision parsing, structured deciders per provider | `engine/decide.py`, 455 lines. Partial |
| `safety/` | 803 | the safety gate and the kill switch | `engine/gate.py`, `gatewire.py`, `policy.py`, 288 lines. Partial |
| `commands.py` | 715 | the command language: parse a line into a verb and arguments | none. We import theirs. This is the biggest hole in a full replacement |
| `bench_live.py` | 701 | the latency benchmark | none, and it is a tool rather than a product path |
| `draw.py` | 654 | drawing and ink on screen (the overlay's shapes) | none. `pill/draw.py` is the pill, not this |
| `capture/` | 646 | capture backends, frame ring, display enumeration | `capture/ladder.py`, `win_capture.py`. Partial |
| `update.py` | 595 | the update manifest and signature | none |
| `config.py` | 491 | typed configuration, TOML plus environment | none. We read theirs |
| `instant.py` | 415 | instant commands ("scroll down", "next tab", a bare type) | none. Ours calls into theirs through the session |
| `tasks/` | 316 | the task store and recorded routines | `engine/tasks.py`, `tasks.py`, `scheduler.py`. Partial |
| `catalog.py`, `app_notes.py`, `elements.py`, `mcp/`, `accounts.py`, `redact.py`, `privacy.py`, `clock.py`, `telemetry.py`, `types.py`, `open_links.py`, `_win32.py`, `platforms.py` | 1,754 | model catalogue, per-app notes, element table, MCP bridge, accounts, redaction, privacy, clock, telemetry, shared types, link opening, Win32 helpers, platform names | `structure/elements.py` is ours; the rest are theirs, and several are features rather than engine |

## The order, so the product keeps running at every step

The rule for the order: replace what everything else stands on first, keep the
old module importable as a shim until the last caller has moved, and never
delete a vendored file in a commit that has not already made ours live.

1. **`commands.py`** - pure: text in, a command out. Every path sends lines
   through it, so ours has to pass the same parity tests before anything else
   moves. Testable here.
2. **`elements.py`** - the element table. Pure data, ours exists, parity is a
   test. Testable here.
3. **`decide/`** - pure: a reply in, decisions out. Ours exists. Testable here.
4. **`safety/`** - pure: a command in, a verdict out. Ours exists and has parity
   tests. Testable here.
5. **`tasks/`** - the store and the queue. Ours exists. Testable here.
6. **`brain/loop.py`** - the turn loop. Ours runs tasks; this is where the
   recovery, flight and guide paths have to be finished before the file can go.
   Testable here, but the proof is a session.
7. **`server/session.py`** - the session a client connects to. Ours must become
   the server before the vendored one can be deleted. Needs a client to talk to,
   so it cannot be finished here.
8. **`cli.py`**, **`config.py`**, **`providers/`** - ours, then theirs goes.
   Testable here.
9. **`act/`**, **`capture/`**, **`audio/`**, **`instant.py`** - platform and
   device paths. They need a real desktop and a microphone to be true.
10. **`live/`**, **`point/`**, **`draw.py`**, **`mcp/`**, **`accounts.py`**,
    **`update.py`**, **`bench_live.py`** - features rather than the engine. Each
    one is a decision as much as a rewrite: writing ours, or dropping the feature
    and saying so.

## What cannot be replaced from this box

- `act/`, `capture/`, `audio/`, `draw.py`, `live/`, `point/` - they only become
  true on a real desktop with a microphone and a screen.
- `server/session.py` - it needs a client on the other end of the socket.
- Everything else is pure enough to do here with tests: `commands.py`,
  `elements.py`, `decide/`, `safety/`, `tasks/`, `brain/loop.py`, `providers/`,
  `config.py`, `cli.py`.

## Branding that has to change, and notices that have to stay

Has to change, because it is the product's name rather than a credit:

- the upstream package name and every import of it;
- `~/.config/drishti/config.toml` and the `DRISHTI_*` environment variables;
- the installed client's binary name and the MSI that installs it;
- `protocol/drishti-protocol.v1.json` (the schema can stay, its filename should
  not carry their name once it is ours to own);
- `README-vendored.md`, `PINNED.txt` (once nothing is pinned), and the
  `docs/` references to their tree;
- the pill's own window class and titles are already ours.

Has to stay, because it is a licence obligation:

- the upstream MIT notice, now the second half of the single `LICENSE` file, for as
  long as any of their code is in the repository - and it stays in the history
  afterwards;
- `docs/ATTRIBUTION.md`, which records what came from where, including the two
  idea-only credits (openskydive, localdive) that no rewrite removes;
- the copyright headers inside vendored files, until each file is deleted.

The line between them: a name in a path, an env var, a binary or a config file
is branding and goes; a licence text, a notice or a copyright header is an
obligation and stays.

## The honest total

- Vendored Python the product imports: 0 lines, 0 files. Every module was replaced
  with ours, with the tests as the specification, and the vendored file went in the
  same commit that made ours live.
- Reference: 13,428 lines of Rust in `clients/`, kept to read. Nothing builds it. At
  the protocol phase that line reads 11,491 lines in 50 files, because the
  wire-contract crate `clients/protocol` (2,538 lines in 11 files) is ours and counts
  under ours.
- Ours: 53,635 lines. The three numbers are separate on purpose, and `python
  scripts/engine_ratio.py` prints them for the tree you are in.
