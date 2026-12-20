"""The one place a fresh install's local model is named.

There used to be two answers to "which model does this build use": `brain_budget.VISION`
said `qwen3-vl:2b` and `setup.LOCAL_MODEL` said `qwen3-vl:8b`, so the page offered a
6.2 GB download while the brain went looking for a 1.9 GB one, and a run pulled the 8b
twice for a task that asked for the 2b. Nothing here imports anything, so every module
that needs the name can read it without a cycle.

The default is the small one on purpose. His words for what this has to be are "fast,
works reliably", and a first run on a base laptop is neither if it starts with six
gigabytes and ends with a model that takes a minute a step. The larger model is offered
beside it, with its size in bytes, so choosing it is a decision a person makes rather
than a download that happens to them.
"""

from __future__ import annotations

# The model a fresh install gets, and the one the brain looks for by name for
# text and element turns (non-thinking, measured on 7.81 GB CPU-only laptop).
DEFAULT_MODEL = "qwen2.5:1.5b"
DEFAULT_SPEC = f"ollama:{DEFAULT_MODEL}"

# Vision model preserved for on-demand vision fallback when UIA is empty or fails.
VISION_MODEL = "qwen3-vl:2b"
VISION_SPEC = f"ollama:{VISION_MODEL}"

# What the page offers as an upgrade. Never downloaded by itself.
UPGRADE_MODEL = "qwen3-vl:8b"
UPGRADE_SPEC = f"ollama:{UPGRADE_MODEL}"

# Bytes on the wire, summed from each tag's own manifest layers, not estimated. The page
# says what the download costs because a number a person can weigh is the difference
# between an offer and a surprise.
DEFAULT_BYTES = 986_061_892
VISION_BYTES = 1_889_519_136
UPGRADE_BYTES = 6_190_971_493
