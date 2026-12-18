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

## What it never does

- It never downloads a model, pulls a tag or starts a server.
- It never bundles a model in the exe.
- It never chooses a local model for you: `local_llm` and `local_tier` are yours,
  and empty means off.
- It adds no dependency. Both servers are reached with the HTTP client the tree
  already ships.


Every model in this table can read a picture. That is not a preference: Drishti acts on
what is on the screen, and a text-only model is handed the accessibility tree and no
frame (`engine/provider/base.sees_images`), so it cannot do the half of the job that
lives in the pixels. The table used to name `qwen3:4b` and `qwen3:8b`, which cannot see,
and a test now holds every tier's models to the same family list the provider gate uses.
