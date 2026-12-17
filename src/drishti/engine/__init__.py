"""Our own engine, replacing the vendored one feature by feature.

Nothing here is live until it passes parity against the vendored path for the same
scenario, and the vendored file is deleted in the commit that makes ours live. The
ratio scripts/engine_ratio.py prints is the scoreboard.
"""

from .decide import Decision, Refusal, parse, safety

__all__ = ["Decision", "Refusal", "parse", "safety"]
