"""Acting on named elements instead of pixels.

`elements` is the platform-free half: the numbered vocabulary the model reads,
the action syntax it answers with, and the checks that keep an action honest.
`uia_win` is the Windows reader that fills the vocabulary from UI Automation.
"""

from .elements import (
    Action,
    ActionError,
    Element,
    Rect,
    Snapshot,
    StaleSnapshot,
    actions_in,
    dump,
    parse_action,
    summarise,
    tree_from_json,
)

__all__ = [
    "Action",
    "ActionError",
    "Element",
    "Rect",
    "Snapshot",
    "StaleSnapshot",
    "actions_in",
    "dump",
    "parse_action",
    "summarise",
    "tree_from_json",
]
