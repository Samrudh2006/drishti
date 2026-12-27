# A model on your own machine

Drishti can answer with a model running on your machine instead of a hosted one.
It is off by default. Nothing is bundled in the exe, and nothing is downloaded
for you: a local model is something you install and start, and Drishti only
reads what is already there.

```
drishti local
```

prints three things and starts nothing: the GPU it measured, the size class it
suggests for that GPU, and what a local server on this machine currently has.

## What it suggests

The suggestion comes from the VRAM of the largest single GPU it can measure.

The model a fresh install gets is `qwen2.5:1.5b` (986 MB), and it is **provisional**: it is
the default until the ten-model benchmark runs and the winner is confirmed. The table below is
a suggestion for what else a machine of a given size can run, not a decision.

| VRAM measured | Size class | Example model | Get it with |
| --- | --- | --- | --- |
| 24 GB and up | 30B+ class | `qwen3-vl:32b` | `ollama pull qwen3-vl:32b` |
| 12 to 23 GB | 8B-14B quantized | `qwen3-vl:8b` | `ollama pull qwen3-vl:8b` |
| 7 to 11 GB | 4B-8B quantized | `qwen3-vl:8b` | `ollama pull qwen3-vl:8b` |
| none usable | 2B-4B vision, at CPU speed | `qwen3-vl:2b` | `ollama pull qwen3-vl:2b` |

It is a suggestion, not a decision. Two keys in `config.toml` override it, and
the override always wins:

```toml
# any spec you like, including one this machine's VRAM would not suggest
local_llm = "ollama:qwen3-vl:8b"
# or: pick the size class and let the model name follow
local_tier = "8b"   # cpu | 8b | mid | large
```

A tier name that does not exist is refused where the file is read, so a typo is
a sentence rather than a silent fallback to the detected class.

## Which servers it speaks to

- **Ollama**, over its own API (`/api/chat`, `/api/tags`): `ollama:qwen3-vl:8b`.
  `drishti local` can tell a model that is not pulled yet from a server that is
  not running, because `/api/tags` says what is installed.
- **llama.cpp**, one GGUF file served by `llama-server`: `llamacpp:local`, or
  `llamacpp:<alias>`. The name may be left out and the loaded file answers for
  it, and `/props` names the GGUF that is actually loaded. Point it at a file you
  already have: `llama-server -m <file>.gguf --port 8080`.

A spec on either one is a provider like any other, so it also works in
`provider` on its own, without the local-first arrangement below.

## When it is not there, or too slow

The hosted provider stays behind the local one. Three things hand the turn to it,
and each says so in one sentence instead of failing quietly or stalling:

- the local server is not answering;
- the model is not pulled yet (the sentence carries the exact command);
- the local model has not produced its first token within
  `local_first_token_s` (4 seconds by default), which is the point where waiting
  costs more than the answer is worth.

The handover happens before the first token and never after one: once a local
reply has started, switching would send the brain two answers to one request.

## When the hosted key is refused

A key can be present and dead - expired, revoked, mistyped - and then it looks
usable to everything that checks for a key. Drishti treats the refusal the way it
treats a missing key: the first `401` (or `403`) from the hosted provider records
that provider as refused for the rest of the run, and the turn is answered by the
model on this machine instead of ending on "model failed". One sentence says what
happened and that replacing the key puts the hosted model back.

The refusal is remembered until Drishti restarts, so the next turn does not spend
itself on the same `401`. With nothing local to answer, the refusal is raised as
before: a missing model is not a reason to pretend an answer exists.

## Offline

`offline = true` (or `DRISHTI_OFFLINE=1`) is a state, not a preference: a hosted
provider cannot be built at all (`engine/provider/__init__.py` refuses the spec), the
planning brain uses the model named here or the one this machine can run, there is no
hosted fallback behind it, the safety checker is the keyless one, and every feature
that is only a call to somebody else's server answers with a sentence that names it:
the model catalog (a fresh cache is still served), the update check and download, the
YouTube resolver, the image route, the phone tunnel, the speech-model download and the
first-run pull. `tests/test_offline_mode.py` runs a full task with every non-loopback
connection refused.

## What a local model does worse

Said plainly, because a local mode that is quietly bad is worse than one that says
what it cannot do well. None of this is a number yet, and the reason is the next
section: nothing in this tree has measured a model driving the product.

- **Following the command grammar.** The planner is asked for short command lines
  (`click X Y`, `press ctrl+l`, `type "..."`, `done "..."`) with no prose. A 2B to 8B
  model drops a verb, writes a sentence instead of a line, or guesses coordinates
  outside the screenshot more often than a frontier hosted model. The parser refuses
  what it cannot read and the run says so; it does not repair a bad line into a click.
- **Reading the screen.** Small vision models misread small text, dense dialogs and
  low-contrast controls. The element table (names read from the accessibility tree)
  is what a weak vision model has instead, which is why the tree is sent with the
  frame.
- **Speed.** The CPU tier (`qwen3-vl:2b`) runs at seconds per step; a hosted model
  answers in well under a second. `local_first_token_s` (4 s) is the point where a
  local model hands the turn to the hosted one - and in offline mode there is nobody
  to hand it to, so the wait is the wait.
- **What it cannot do at all, on any model:** generate a picture (that needs a
  service), list the free hosted models, run live mode, or open the phone tunnel.

## Nobody has measured this yet

`evals/desktop/RESULTS.md` (committed 19 December 2026, `7552771`) says the 40-task
desktop harness is built, self-checked, and has never been run against a model - not
hosted and not local. Every model call in the test suite is a mock or a scripted plan.
So "local is worse at X" above is a statement about model size and the shape of the
task, not a measurement of this product, and no number here should be quoted as one.

The instrument is in the tree and runs on a Windows laptop:

```toml
# ~/.config/drishti/config.toml (or %APPDATA%\drishti\config.toml on Windows)
local_llm = "ollama:qwen3-vl:8b"   # or the tier `drishti local` suggests
```

```sh
python -m evals.desktop.run --pull-model --style all --out results/desktop.jsonl --report results/table.md
```

The same command with a hosted model in `provider` and no `local_llm` gives the other
half of the comparison, on the same machine and the same tasks. `RESULTS.md` says what
the numbers will and will not support.

## What it never does

- It never downloads a model, pulls a tag or starts a server.
- It never bundles a model in the exe.
- It never chooses a local model *instead of one that can answer*: a provider with a
  key is left alone, and `local_llm` always wins. It does choose the model this
  machine can run in the two cases where the alternative is no answer at all - the
  named provider has no key and a vision model is already running here
  (`local_when_no_key`, on by default), and `offline = true` with `local_llm` empty -
  and it says so in one sentence each time. The sentence names the model, and
  `local_llm` makes that choice the person's; there is no other way for a stranger
  with no key and a pulled model to get an answer at all.
- It adds no dependency. Both servers are reached with the HTTP client the tree
  already ships.


Every model in this table can read a picture. That is not a preference: Drishti acts on
what is on the screen, and a text-only model is handed the accessibility tree and no
frame (`engine/provider/base.sees_images`), so it cannot do the half of the job that
lives in the pixels. The table used to name `qwen3:4b` and `qwen3:8b`, which cannot see,
and a test now holds every tier's models to the same family list the provider gate uses.
