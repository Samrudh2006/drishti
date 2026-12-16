"""Getting pixels off a Windows screen without trusting one call to work.

`ladder` holds the decision logic (which capture call to try, when to drop to
the next one, when to try the better one again) and runs on any OS. `win_capture`
holds the ctypes calls themselves and only touches Windows when a rung is used.
"""

from .ladder import (
    BLACK_LEVEL,
    MAX_BLACK_FRACTION,
    MIN_MEAN_LUMA,
    CaptureLadder,
    CaptureUnavailable,
    FrameStats,
    Rung,
    frame_stats,
    is_dead_frame,
)

__all__ = [
    "BLACK_LEVEL",
    "MAX_BLACK_FRACTION",
    "MIN_MEAN_LUMA",
    "CaptureLadder",
    "CaptureUnavailable",
    "FrameStats",
    "Rung",
    "frame_stats",
    "is_dead_frame",
]
