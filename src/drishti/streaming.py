"""A run's say lines, sent as they are said rather than at the end of the run.

The brain appends every line it says to `said`, and the session read that list once the
run was over - so a task that took a minute to work through was a minute of silence, and
the only sentence a person heard was the last one. This is a list that tells a callback
about each new line, so the line reaches the client when it is said; the run's own sweep
of `said` still happens and skips what was already sent, so nothing is said twice.
"""

from __future__ import annotations

from typing import Callable, Iterable


class SaidStream(list[str]):
    """The lines a run said, with each new one handed to a callback as it lands."""

    def __init__(self, lines: Iterable[str] = (), on_line: Callable[[str], bool] | None = None) -> None:
        super().__init__(lines)
        self._on_line = on_line
        # How many lines the callback has taken. The sweep at the end of the run starts
        # after these, so a line that already reached the client is not sent again.
        self.streamed = 0

    def append(self, line: str) -> None:
        super().append(line)
        if self._on_line is not None and line.strip() and self._on_line(line):
            self.streamed += 1

    def extend(self, lines: Iterable[str]) -> None:
        for line in lines:
            self.append(line)

    def unsent(self, before: int) -> list[str]:
        """The lines from `before` on that the callback did not take."""
        return list(self)[before + self.streamed :]
