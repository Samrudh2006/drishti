"""Showing the click mark where the click is about to land, and taking it away.

The mark itself is `pill.point` - a picture and the pixel in it that must sit on the
aim point. Where that pixel goes on screen is `bridge.screen_point`, which is the
same arithmetic the click uses. This module is only the join: ask for the point,
place the picture, fade it out.

It owns no coordinates. If either half cannot answer, nothing is drawn, because a
mark in the wrong place is worse than no mark: it would say the click went
somewhere it did not.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from .engine import bridge
from .pill import point as mark_module

__all__ = ["ClickMarker"]


@dataclass
class ClickMarker:
    """Puts the mark on screen for one click and fades it.

    `show` and `hide` are the window: a layered, click-through window in the
    product and a recorder in a test. `displays` and `scale_for` answer where the
    monitors are and how big the mark should be on each, so this class never asks
    Windows anything itself.
    """

    show: Callable[[Any, int, int], None]
    hide: Callable[[], None]
    displays: Callable[[], Sequence[Any]]
    scale_for: Callable[[int], float] = lambda display: 1.0
    clock: Callable[[], float] = time.monotonic
    shown_at: float | None = field(default=None, init=False)
    visible: bool = field(default=False, init=False)
    drew: int = field(default=0, init=False)

    def place(self, aim: dict[str, int] | None) -> tuple[int, int, float] | None:
        """Where the picture's top-left goes, and at what scale, or None to draw nothing."""
        point = bridge.screen_point(aim, self.displays())
        if point is None or aim is None:
            return None
        mark = mark_module.click_mark(self.scale_for(int(aim.get("display", 0))))
        return point[0] - mark.tip[0], point[1] - mark.tip[1], mark.scale

    def flash(self, aim: dict[str, int] | None) -> bool:
        """Show the mark for one click. False means nothing was drawn, and why is not a guess."""
        placed = self.place(aim)
        if placed is None:
            return False
        x, y, scale = placed
        mark = mark_module.click_mark(scale)
        self.show(mark.image, x, y)
        self._aim = aim
        self.shown_at = self.clock()
        self.visible = True
        self.drew += 1
        return True

    def alpha(self) -> float:
        if self.shown_at is None:
            return 0.0
        return mark_module.fade_alpha((self.clock() - self.shown_at) * 1000.0)

    def tick(self) -> None:
        """Repaint at the current opacity, and take the mark down when it is gone."""
        if not self.visible or self.shown_at is None:
            return
        alpha = self.alpha()
        if alpha <= 0.0:
            self.hide()
            self.visible = False
            self.shown_at = None
            return
        if alpha >= 1.0:
            return
        placed = self.place(self._aim)
        if placed is None:  # pragma: no cover - the monitors changed under us
            self.hide()
            self.visible = False
            return
        x, y, scale = placed
        self.show(mark_module.faded(mark_module.click_mark(scale), alpha).image, x, y)

    _aim: dict[str, int] | None = field(default=None, init=False)
