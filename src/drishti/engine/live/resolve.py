"""Resolve a spoken target ("the search field", "the second result") to a point.

Order, cheapest first:
1. the accessibility tree from the client (zero model cost, a few ms);
2. the frame read as text (tesseract, offline, no key, no network) - the reader for a
   window that publishes no tree, and the case where a person says "click Export" and
   Export is right there, drawn;
3. a grounding model on the newest frame (configurable: Gemini computer use,
   any vision model through a provider spec, or a local MLX/LM Studio server
   through `openai-compatible:` / `lmstudio:`).

The live model never sends raw coordinates it is unsure of: it names the
target and this module finds it.
"""

from __future__ import annotations

import asyncio
import time
import unicodedata
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from drishti.engine.commands import POINTER, Command, parse_line
from drishti.elements import ElementStore, ElementTable
from drishti.engine.provider.base import Message
from drishti.engine.types import Frame

TEXT_ROLES = {"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"}
BUTTON_ROLES = {
    "AXButton",
    "AXMenuButton",
    "AXPopUpButton",
    "AXLink",
    "AXCheckBox",
    "AXRadioButton",
    "AXTab",
    "AXMenuItem",
}
ROLE_WORDS: dict[str, set[str]] = {
    "field": TEXT_ROLES,
    "box": TEXT_ROLES,
    "input": TEXT_ROLES,
    "textbox": TEXT_ROLES,
    "searchbox": TEXT_ROLES,
    "bar": TEXT_ROLES,
    "button": BUTTON_ROLES,
    "link": {"AXLink"},
    "checkbox": {"AXCheckBox"},
    "tab": {"AXTab", "AXRadioButton"},
    "menu": {"AXMenuItem", "AXMenuButton", "AXPopUpButton", "AXMenuBarItem"},
}
ORDINALS = {
    "first": 1,
    "1st": 1,
    "second": 2,
    "2nd": 2,
    "third": 3,
    "3rd": 3,
    "fourth": 4,
    "4th": 4,
    "fifth": 5,
    "5th": 5,
    "sixth": 6,
    "6th": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
    "last": -1,
}
STOP = {
    "the",
    "a",
    "an",
    "on",
    "in",
    "of",
    "to",
    "at",
    "for",
    "please",
    "that",
    "this",
    "it",
    "one",
    "item",
    "element",
    "named",
    "called",
    "labeled",
    "with",
    "list",
    "page",
    "screen",
    "window",
    "click",
    "open",
    "press",
    "tap",
}
INTERACTIVE = (
    TEXT_ROLES | BUTTON_ROLES | {"AXCell", "AXRow", "AXMenuBarItem", "AXDisclosureTriangle", "AXImage", "AXStaticText"}
)


def words(text: str) -> list[str]:
    # OCR and the accessibility tree preserve the original script. An ASCII regex
    # discards Telugu and Hindi, and Python's word class alone drops their combining signs.
    out = []
    word = ""
    for char in unicodedata.normalize("NFC", text.casefold()):
        if unicodedata.category(char) == "Cf":
            # A zero-width joiner or non-joiner is part of what an application renders and
            # never part of what a person says. The reader keeps it, so a label carries it
            # and a query does not; ignoring it here compares the two on their normalised
            # forms without losing the word the screen actually shows. Before this, a joiner
            # inside a Telugu word ended the token and split one word into two.
            continue
        if char.isalnum() or (word and unicodedata.category(char).startswith("M")):
            word += char
        elif word:
            out.append(word)
            word = ""
    if word:
        out.append(word)
    # Keep the existing English plural heuristic without applying it to other scripts.
    return [w[:-1] if w.isascii() and len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in out]


@dataclass
class Found:
    x: int
    y: int
    label: str
    via: str  # "ax" | "grounder:<name>"
    ms: float
    score: float = 1.0
    role: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"x": self.x, "y": self.y, "label": self.label, "via": self.via, "ms": round(self.ms, 1)}


def candidate_text(c: dict[str, Any]) -> str:
    return " ".join(str(c.get(k) or "") for k in ("title", "label", "placeholder", "id", "value"))


def describe(c: dict[str, Any]) -> str:
    name = next((c[k] for k in ("title", "label", "placeholder", "id") if c.get(k)), "")
    return f"{c.get('role', '')} '{name}'".strip()


def score_candidate(target_words: list[str], roles: set[str] | None, c: dict[str, Any]) -> float:
    cw = set(words(candidate_text(c)))
    if not target_words:
        s = 0.6 if roles else 0.0
    else:
        hit = sum(
            1 for w in target_words if w in cw or any(x.startswith(w) or w.startswith(x) for x in cw if len(x) > 2)
        )
        s = hit / len(target_words)
    role = c.get("role", "")
    if roles:
        s = s + 0.3 if role in roles else s * 0.5
    if role == "AXStaticText":
        s *= 0.8
    elif role not in INTERACTIVE:
        s *= 0.6
    if c.get("w", 1) <= 0 or c.get("h", 1) <= 0:
        s = 0.0
    return min(s, 1.0)


def match_ax(
    target: str, candidates: list[dict[str, Any]], threshold: float = 0.5
) -> tuple[dict[str, Any], float] | None:
    """Best AX candidate for a description, with ordinals ("second result")."""
    toks = words(target)
    ordinal = next((ORDINALS[t] for t in toks if t in ORDINALS), None)
    roles: set[str] | None = None
    for t in toks:
        if t in ROLE_WORDS:
            roles = (roles or set()) | ROLE_WORDS[t]
    content = [t for t in toks if t not in STOP and t not in ORDINALS and t not in ROLE_WORDS]
    scored = [(score_candidate(content, roles, c), c) for c in candidates]
    scored = [(s, c) for s, c in scored if s > 0]
    if not scored:
        return None
    best = max(s for s, _ in scored)
    if best < threshold:
        return None
    if ordinal is None:
        s, c = max(scored, key=lambda sc: (sc[0], -sc[1].get("y", 0)))
        return c, s
    # Ordinals: among good matches, keep the most common role (rows of
    # results rather than the heading that also says "results"), then count
    # in reading order.
    group = [(s, c) for s, c in scored if s >= best - 0.15]
    counts: dict[str, int] = {}
    for _, c in group:
        counts[c.get("role", "")] = counts.get(c.get("role", ""), 0) + 1
    role = max(counts, key=lambda r: (counts[r], r in INTERACTIVE and r != "AXStaticText"))
    same_role: list[tuple[float, dict[str, Any]]] = [(s, c) for s, c in group if c.get("role", "") == role]
    ordered = sorted(same_role, key=lambda sc: (round(sc[1].get("y", 0) / 8), sc[1].get("x", 0)))
    if not ordered:
        return None
    i = len(ordered) - 1 if ordinal == -1 else ordinal - 1
    if i >= len(ordered):
        return None
    return ordered[i][1], best


class ProviderGrounder:
    """Ask a vision model for one `click X Y` line on the newest frame.

    Works with `gemini-computer-use:<model>` (native computer-use actions on
    a 0-999 grid, mapped back to frame pixels by the adapter), any provider
    that takes images, and local servers (MLX via `mlx_vlm.server` or LM
    Studio) through `openai-compatible:` / `lmstudio:` specs.
    """

    def __init__(self, spec: str, config: Any) -> None:
        from drishti.engine.provider import get_provider

        self.spec = spec
        self.provider = get_provider(spec, config)
        self.name = spec
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    async def locate(self, target: str, frame: Frame) -> tuple[int, int] | None:
        from drishti.engine.commands import GRID, NORM1000, coordinate_space, grid_to_frame

        grid = coordinate_space(self.provider) == NORM1000  # e.g. Gemini models point on a 0-1000 grid
        units = (
            f"on a 0-{GRID} grid (0 0 top-left, {GRID} {GRID} bottom-right)"
            if grid
            else f"in screenshot pixels (the screenshot is {frame.width}x{frame.height})"
        )
        prompt = (
            f"Click the center of: {target}.\n"
            f'Reply with exactly one line `click X Y` {units}, or `say "not found"` if it is not visible.'
        )
        msgs = [
            Message("system", "You are a GUI grounding model. Output one command line only."),
            Message("user", prompt),
        ]
        text = ""
        self.calls += 1
        async for chunk in self.provider.stream(msgs, images=[frame], max_tokens=200):
            text += chunk
        t = getattr(self.provider, "timing", None)
        self.input_tokens += getattr(t, "input_tokens", 0) or 0
        self.output_tokens += getattr(t, "output_tokens", 0) or 0
        for line in text.splitlines():
            if grid:
                p = parse_line(line, width=GRID + 1, height=GRID + 1)
                p = grid_to_frame(p, frame.width, frame.height) if isinstance(p, Command) else p
            else:
                p = parse_line(line, width=frame.width, height=frame.height)
            if isinstance(p, Command) and p.verb in POINTER and "x" in p.args:
                return int(p.args["x"]), int(p.args["y"])
        return None


AxQuery = Callable[[], Awaitable[list[dict[str, Any]] | None]]
AX_POLL_S = 0.25


def _without_roles(target: str) -> str:
    """A description with the words that name a kind of control taken out."""
    return " ".join(t for t in words(target) if t not in ROLE_WORDS and t not in STOP)


class Resolver:
    """Tiers: AX fuzzy match (free, ms) -> the frame read as text (free, offline) -> a
    choice question over the numbered AX table (Decisions API, text only) -> pixel
    grounder on the frame."""

    def __init__(
        self,
        ax_query: AxQuery | None,
        grounder: ProviderGrounder | None,
        frame: Callable[[], Frame | None],
        chooser: Any = None,
        max_choices: int = 40,
        *,
        elements: ElementStore | None = None,
    ):
        self.ax_query = ax_query
        self.elements = elements
        self.grounder = grounder
        self.frame = frame
        self.chooser = chooser  # a Decider; None disables the choice tier
        self.max_choices = max_choices
        self.stats = {"ax": 0, "ax_choice": 0, "picture": 0, "grounder": 0, "miss": 0}

    def _found(self, c: dict[str, Any], via: str, t0: float, score: float) -> Found:
        return Found(
            int(c["x"] + c["w"] / 2),
            int(c["y"] + c["h"] / 2),
            describe(c),
            via,
            (time.perf_counter() - t0) * 1000,
            score,
            c.get("role", ""),
        )

    async def _choose(self, target: str, cands: list[dict[str, Any]]) -> dict[str, Any] | None:
        from drishti.decide.base import Question

        usable = [c for c in cands if c.get("w", 0) > 0 and c.get("h", 0) > 0][: self.max_choices]
        if not usable:
            return None
        # Reading order, numbered, so "second" and "below X" are answerable.
        usable.sort(key=lambda c: (round(c.get("y", 0) / 8), c.get("x", 0)))
        options = [
            f"{i + 1}. {describe(c)}" + (f" = {c['value'][:40]!r}" if c.get("value") else "")
            for i, c in enumerate(usable)
        ]
        options.append("none of these")
        q = Question(
            name="target",
            kind="choice",
            instructions=f"Elements of the app on screen, in reading order (top to bottom). Which one does the user mean by: {target!r}?",
            options=options,
        )
        try:
            answers = await asyncio.wait_for(self.chooser.decide([q]), 6)
        except Exception:
            return None
        a = answers[0] if answers else None
        if a is None or not a.choice or a.choice == "none of these":
            return None
        p = (a.probabilities or {}).get(a.choice, a.confidence if a.confidence is not None else 1.0)
        if p is not None and p < 0.4:
            return None
        return usable[options.index(a.choice)] if a.choice in options else None

    async def _wait_for_retry(self, target: str, previous: ElementTable | None, delay: float) -> None:
        """A matching push wakes a fresh AX query; never act on the pushed coordinates."""
        if self.elements is None:
            await asyncio.sleep(delay)
            return
        try:
            async with asyncio.timeout(delay):
                while True:
                    previous = await self.elements.next_table(previous)
                    if match_ax(target, list(previous.elements.values())):
                        return
        except TimeoutError:
            pass  # The table can be truncated or the client may not push one.

    def _picture_rows(self, frame: Frame | None, target: str = "") -> list[dict[str, Any]]:
        """The frame's text, in the shape the matcher already reads, or nothing.

        The tree answered no, so the question is whether the thing is drawn rather than
        published - a canvas, a game, a remote desktop, a PDF an app renders itself. The
        reader is offline and needs no key, which is why it is tried before the grounder:
        a model call that costs money should be the last resort, not the second one.

        `target` is the name the person used, and it is what picks the language pack: a
        name written in Telugu reads the frame with Telugu and English, because that is
        the screen the name came off. A name in Latin letters says nothing about the
        screen (Tenglish is Latin), so the language this copy is set up for decides.

        A machine with no tesseract answers nothing at all rather than raising: a name
        that cannot be found this way is still a name the grounder can look for.
        """
        if frame is None:
            return []
        image = getattr(frame, "jpeg", b"") or b""
        if not image:
            return []
        from drishti.structure import ocr

        try:
            elements = ocr.read_frame(
                image,
                frame=frame,
                display=getattr(frame, "display", None),
                requested=ocr.language_of(target),
            )
        except ocr.OcrUnavailable:
            return []
        except Exception:
            return []
        rows: list[dict[str, Any]] = []
        for element in elements:
            rect = element.rect
            if rect is None or rect.width <= 0 or rect.height <= 0:
                continue
            # `AXStaticText` because that is what the matcher and the choice question
            # already understand a word on screen to be. The provenance is in `via`,
            # which says `picture` for a row that came from a picture and never pretends
            # the app named it.
            rows.append(
                {
                    "role": "AXStaticText",
                    "title": element.name,
                    "x": rect.x,
                    "y": rect.y,
                    "w": rect.width,
                    "h": rect.height,
                }
            )
        return rows

    async def find(self, target: str, *, wait_s: float = 1.5) -> Found | None:
        """AX first (retrying briefly: the element may be about to appear),
        then the grounder."""
        t0 = time.perf_counter()
        deadline = t0 + wait_s
        cands: list[dict[str, Any]] | None = None
        while self.ax_query is not None:
            # A table can arrive while the client is answering ax.query.
            previous = self.elements.latest if self.elements is not None else None
            cands = await self.ax_query()
            if cands is None:  # client cannot answer AX queries
                break
            m = match_ax(target, cands)
            if m:
                c, s = m
                self.stats["ax"] += 1
                return self._found(c, "ax", t0, s)
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                break
            await self._wait_for_retry(target, previous, min(AX_POLL_S, remaining))
        if cands and self.chooser is not None:
            chosen = await self._choose(target, cands)
            c = chosen if chosen is not None else {}
            if c is not None:
                self.stats["ax_choice"] += 1
                return self._found(c, "ax+choice", t0, 0.8)
        frame = self.frame()
        picture = self._picture_rows(frame, target)
        if picture:
            # A word in a picture has no role - that is why it is in a picture - so a
            # description that names a kind of control ("the Export button") is matched
            # on the words that name the thing. The role word is not evidence the
            # picture can offer or refuse, and the gate prices the action by name.
            m = match_ax(target, picture) or match_ax(_without_roles(target), picture)
            if m:
                c, s = m
                self.stats["picture"] += 1
                return self._found(c, "picture", t0, s)
        if self.grounder is not None and frame is not None:
            try:
                pt = await asyncio.wait_for(self.grounder.locate(target, frame), 15)
            except Exception:
                pt = None
            if pt:
                self.stats["grounder"] += 1
                return Found(
                    pt[0], pt[1], target, f"grounder:{self.grounder.name}", (time.perf_counter() - t0) * 1000, 0.7
                )
        self.stats["miss"] += 1
        return None
