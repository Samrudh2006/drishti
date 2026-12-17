"""The shapes everything else passes around.

A frame of the screen, a display's place in global space, a chat message, a tool
description. Kept dependency-free on purpose: every provider adapter, the capture
ring, the deciders and the brain all import this, so it must not import any of them
back.

The two pieces of behaviour here are the ones a provider actually needs: a frame's
bytes as base64, and the data URL an image-carrying model is handed.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from typing import Any, Literal


from .provenance import Source

@dataclass
class Message:
    """One chat message. The text is here; images travel separately."""

    role: Literal["system", "user", "assistant"]
    content: str


@dataclass
class DisplayGeometry:
    """Where a captured display sits in global screen space.

    The main display starts at (0, 0) and Y grows downward; a display to the left of
    it has a negative x. The numbers are points on macOS and physical pixels on
    Windows, where the scale is 1.
    """

    display_id: int
    x: float
    y: float
    width_pt: float
    height_pt: float
    scale: float = 2.0  # backing pixels per point: 2 on a Retina display
    is_main: bool = True


@dataclass
class Frame:
    """One captured, downscaled, JPEG-encoded frame of the screen."""

    jpeg: bytes
    width: int  # the pixel space the model sees, at most 1280 on the long edge
    height: int
    t: float  # the session clock, in seconds, when it was captured
    seq: int = 0
    display: DisplayGeometry | None = None
    changed: bool = True  # it passed the change gate
    diff: float = 0.0  # change score against the previous kept frame, 0..255
    label: str = ""  # "screen 1 of 2 (cursor here)"
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def observation_source(self) -> Source:
        return Source.SCREEN

    @property
    def mime(self) -> str:
        return "image/jpeg"

    def b64(self) -> str:
        """The JPEG as base64, which is how every adapter sends an image."""
        return base64.b64encode(self.jpeg).decode("ascii")

    def data_url(self) -> str:
        """The frame as a data URL, for the adapters that take one."""
        return f"data:image/jpeg;base64,{self.b64()}"


@dataclass
class ToolSpec:
    """An optional tool description.

    The grammar is how this product drives a model, so most adapters ignore tools;
    this exists for the ones that do not.
    """

    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=dict)
