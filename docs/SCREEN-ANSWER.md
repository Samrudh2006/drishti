# A question about the screen, answered

Drishti acts on the screen. This is the other half: a question about what is on it, answered
from the picture, by a model running on the same computer.

    drishti look "what is this error?"
    drishti look "what does this window say" --json

In the voice loop it is the same gesture as everything else: hold Ctrl+Alt+Space, ask, let go.
The pill shows the answer where it would show a plan.

## What it answers

A question that is about the screen — one that names the screen, the window, the monitor, or
one of a few whole phrases ("what am I looking at", "what does it say", "what is this error")
in English, Telugu, Hindi or Tenglish. Anything else is not answered from the picture: a
general question ("what is the capital of France") never carries a screenshot to a model.

The answer is the model's reading of one frame. It is not a plan, it cannot act, and a model
that writes "click OK" is only saying words on the pill.

## What stays on this machine

- **The model.** A local vision model, reached through the same provider layer as the rest of
  the product (`ollama:` or `llamacpp:`). A provider that is not one of those is refused
  *before a frame is captured*, whatever the config names. There is no hosted fallback on
  this path, because a fallback would be a screenshot sent to a company because the local
  model was missing.
- **The picture.** Captured once, held in memory for one request, dropped. Nothing writes it
  to disk. The question is not added to the action journal.
- **The frame is withheld entirely** when a password field in the app may have focus — the
  same rule, `capture.mask.secret_focus`, that decides what a frame may show everywhere else.
  A field whose secrecy cannot be read counts as a password field.

## When there is no local model

The stated behaviour, and the sentence a person gets:

> the local vision model (ollama:qwen3-vl:2b) does not have that model pulled, and a question
> about the screen is answered on this machine only, so I did not look. CPU (no usable GPU):
> ollama:qwen3-vl:2b. Get it with: ollama pull qwen3-vl:2b. Drishti does not download models.

`local_llm.probe` tells "the server is not running" from "the model is not pulled", and the
sentence says which it is. Nothing is downloaded, nothing is started, and no other model is
used in its place. A model that is pulled but cannot read a picture is its own sentence too —
it would be guessing at the screen instead of reading it, so it is not handed the frame.

`drishti local` prints the same suggestion before anything is asked.

## Which model

Any vision model the provider gate knows: `qwen3-vl`, `qwen2.5-vl`, `qwen2-vl`, `gemma3`
(except its 1B), `llava`, `moondream`, `minicpm-v`, `llama3.2-vision`, `llama4`, `pixtral`,
`internvl`. `docs/LOCAL-MODELS.md` has the size table per GPU; the CPU tier is
`qwen3-vl:2b`, which is slow but reads a screenshot.

Set it in config when the suggestion is not what you want:

```toml
local_llm = "ollama:qwen3-vl:8b"
```

## The code

`src/drishti/screenanswer.py` is the whole feature: the question test, the privacy rule, the
local-only rule, the missing-model sentence and the one streamed reply. `LiveSession` takes
an `answer` callable and uses it for a question instead of the old refusal; `drishti look`
is the same object from the command line. `tests/test_screenanswer.py` holds the answer
reaching the person, the frame not leaving, and each of the sentences for "there is nothing
to answer with".

## What it is not

- Not a second pair of eyes for the planner. It answers a person, once, and does not feed
  the action loop.
- Not a way to read a password field, a code, or a card number: the frame is withheld when
  one may have focus, and the gate refuses to type into one at all (`docs/SAFETY.md`).
- Not free of cost in time: on a CPU-only laptop the first answer waits for the model to
  load. `timeout_s` (25 s by default) turns a model that never answers into a sentence.
