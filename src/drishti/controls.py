"""Pause, and revoke: two standing controls that are not the stop key.

The stop key stops the run that is happening. That is one answer to "not now",
and it is not the only one a person needs:

* **Pause** is a standing answer. Nothing new starts, the run in flight is
  stopped, and the answer survives a restart, because a person who paused an
  assistant and found it working again the next morning has been lied to by the
  pause. It is a file, written atomically, read on every request.
* **Revoke All** is the other one. Every phone that was let in is un-paired, the
  client's drive consent is dropped, and the generation counter goes up, so a
  phone server that restarts comes up un-paired too. The next session has to be
  approved again at the PC.

What revoke does not do, and says so rather than implying otherwise: it does not
rotate the brain's own loopback control token, which lives in the endpoint file
`serve` writes and is held in memory by the running process. That token dies with
the process; a control that claimed to kill it would be claiming something it
cannot do from here.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Callable

# The ops that start work. Everything else - observe, tasks, stop, pause, resume -
# is how a person finds out what is going on and puts a stop to it, so none of
# them may be refused by the pause.
WORK_OPS = ("run_task", "act", "decide")


def default_path() -> Path:
    override = os.environ.get("DRISHTI_CONTROLS")
    if override:
        return Path(override)
    return Path.home() / ".drishti" / "controls.json"


@dataclass(frozen=True)
class Controls:
    """The standing answers: paused or not, and which generation of pairing is live."""

    paused: bool = False
    paused_at: float | None = None
    reason: str = ""
    generation: int = 0
    revoked_at: float | None = None

    @property
    def sentence(self) -> str:
        if not self.paused:
            return ""
        why = f" ({self.reason})" if self.reason else ""
        return f"paused at the PC{why}: nothing new will start until it is resumed"


class ControlFile:
    """The pause and the pairing generation, on disk, written so a crash cannot half-write them."""

    def __init__(self, path: Path | str | None = None, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path) if path is not None else default_path()
        self._clock = clock

    def read(self) -> Controls:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return Controls()
        if not isinstance(raw, dict):
            return Controls()
        return Controls(
            paused=raw.get("paused") is True,
            paused_at=raw.get("paused_at") if isinstance(raw.get("paused_at"), (int, float)) else None,
            reason=str(raw.get("reason") or ""),
            generation=int(raw.get("generation") or 0),
            revoked_at=raw.get("revoked_at") if isinstance(raw.get("revoked_at"), (int, float)) else None,
        )

    def write(self, state: Controls) -> Controls:
        payload: dict[str, Any] = asdict(state)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=str(self.path.parent), prefix=self.path.name + ".", suffix=".tmp")
        tmp = Path(name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        return state

    # ------------------------------------------------------------------ answers
    def pause(self, reason: str = "") -> Controls:
        return self.write(replace(self.read(), paused=True, paused_at=self._clock(), reason=reason))

    def resume(self) -> Controls:
        return self.write(replace(self.read(), paused=False, paused_at=None, reason=""))

    def revoke(self) -> Controls:
        """Every phone out, the generation up. Pausing is a separate answer and is left alone."""
        state = self.read()
        return self.write(replace(state, generation=state.generation + 1, revoked_at=self._clock()))

    def refuse(self, op: str) -> str | None:
        """The sentence this request gets while paused, or None when it may run."""
        if op not in WORK_OPS:
            return None
        state = self.read()
        return state.sentence if state.paused else None
