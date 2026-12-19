"""The journal line for an element reader that died, written where a person can read it.

The walk runs in its own process now (`structure/reader_process.py` says why), so its
worst failure is not an exception but an exit code. An exit code in a log nobody opens is
the same as no record at all, so a death is written into the action journal - the file
`drishti journal` prints and `drishti undo` reads - with the code and the sentence.

Two rules make that honest rather than noisy:

* the line is written with the verb `inspect`, which `engine.undo.SILENT` already names
  as a line undo passes over. A read is not an action, so `drishti undo` must not stop on
  a death and leave the click before it standing; and `sent: false` says what is true,
  which is that nothing was sent;
* a journal that cannot be written is not an error here. The record is a record of the
  work, not a condition of it, and the caller has already said the sentence on stderr.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

__all__ = ["LINE", "record"]

# What the line says it was doing. A person reading the journal sees an inspection that
# failed, not an action that was taken.
LINE = "inspect the elements on screen"


def record(folder: str | Path, death: Mapping[str, Any]) -> dict[str, Any] | None:
    """Append one line for one death, and answer the record as it was written.

    None means there was nowhere to write it, or the journal refused the append - never
    that the death did not happen.
    """
    where = str(folder or "").strip()
    if not where:
        return None
    try:
        from .journal import Journal

        return Journal(Path(where) / "journal.jsonl").record(
            LINE,
            sent=False,
            verified=False,
            detail=str(death.get("sentence") or ""),
            action={
                "verb": "inspect",
                "what": "elements",
                "exit_code": death.get("exit_code"),
                "exit_text": str(death.get("exit_text") or ""),
                "deaths": int(death.get("deaths") or 0),
            },
        )
    except OSError:
        return None
