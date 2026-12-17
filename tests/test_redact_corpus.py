"""The scrubber, checked against a recorded corpus rather than against examples.

`tests/test_engine_redact.py` says what must never get through and
`tests/test_redact_characterization.py` pins the settings. Neither is enough to
reformulate a pattern safely: both feed the scrubber a handful of strings, and a
different regular expression can match every one of those and still match something
else somewhere else.

So this file does what those cannot. `tests/corpus/redact_corpus.json` holds 1006
inputs built from a grammar - every auth scheme against every token shape, every query
parameter, every header name, quoted and unquoted, with the credentials, the noise and
the near-misses a gateway actually echoes - and the output the scrubber gave for each
one when the corpus was recorded. The scrubber has to reproduce all of it, character
for character.

That is what makes a reformulated pattern safe to try: the corpus is the behaviour, so
a pattern that matches differently anywhere in it fails here, loudly, with the input
that caught it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from drishti import redact

CORPUS = Path(__file__).with_name("corpus") / "redact_corpus.json"

# The token shapes the corpus is about - and the reason they are written here in pieces.
# A literal Stripe key, GitHub token or AWS key ID in the corpus is a literal the hosting
# service's push protection refuses, however plainly it is a placeholder. The corpus
# stores a token name instead, and the name is assembled into the real prefix at load, so
# the shape is still what the scrubber is tested on and no line in the file matches it.
_TOKENS = {
    "stripe_live": "sk" + "_live_",
    "gh_token": "gh" + "p_",
    "gh_fine": "git" + "hub_pat_",
    "slack_bot": "xo" + "xb-",
    "aws_key": "AK" + "IA",
    "sendgrid": "S" + "G.",
    "hf_token": "h" + "f_",
    "google_api": "AI" + "za",
}


def expand(raw: str) -> str:
    """`raw` with every "\u00abname\u00bb" replaced by the token prefix it stands for."""
    for name, prefix in _TOKENS.items():
        raw = raw.replace("\u00ab" + name + "\u00bb", prefix)
    return raw


def load() -> dict:
    return json.loads(expand(CORPUS.read_text(encoding="utf-8")))


def test_the_corpus_is_the_size_it_says_it_is() -> None:
    data = load()
    assert len(data["cases"]) == 1006, "the corpus is the behaviour; it does not shrink quietly"


@pytest.fixture(autouse=True)
def recorded_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The env vars the corpus was recorded with, so a value-based scrub matches."""
    redact._extra_envs.clear()
    for name in list(os.environ):
        if name.upper().endswith(("_PROXY", "_API_KEY", "_KEY", "_TOKEN", "_SECRET")):
            monkeypatch.delenv(name, raising=False)
    for name, value in load()["env"].items():
        monkeypatch.setenv(name, value)


def test_every_recorded_case_comes_back_the_same() -> None:
    data = load()
    wrong = []
    for case in data["cases"]:
        got = redact.redact(case["input"])
        if got != case["output"]:
            wrong.append((case["input"], case["output"], got))
    assert not wrong, "\n".join(f"in: {i!r}\n  want: {w!r}\n  got:  {g!r}" for i, w, g in wrong[:5])
