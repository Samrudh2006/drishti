"""The planner prompt, kept importable for anything that still reaches for it here.

The loop and the prompt are ours now, in drishti.brain. This package stays only so an
import path that has not been moved yet does not fail; it re-exports rather than
duplicating, so there is one implementation.
"""

from drishti.brain.prompt import SYSTEM_PROMPT, build_context, system_prompt

__all__ = ["SYSTEM_PROMPT", "build_context", "system_prompt"]
