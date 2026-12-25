"""Zero-key deterministic planner, previewer, and authority guard for Drishti Studio.

Implements the KiteStep-style safe, preview-first workflow:
- Built-in Calculator + Note + Guide commands work with zero API key.
- Every task can be previewed as numbered steps before running.
- Sensitive actions (sending messages, deleting files, credentials, purchases,
  administrator elevation) are flagged by the authority guard.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

_GUIDE_RE = re.compile(
    r"^(?:show(?: me)?|where is|highlight|find)\s+(?:the\s+)?"
    r"(plus|minus|multiply|divide|equals|clear)(?:\s+(?:button|key))?"
    r"(?:\s+(?:in|on)\s+(?:windows\s+)?calculator)?[.?!]?$",
    re.IGNORECASE,
)

_NOTE_RE = re.compile(
    r"^(?:(?:please\s+)?(?:make|write|create|take)\s+(?:a\s+)?(?:new\s+)?)?"
    r"note(?:\s+in\s+notepad)?(?:\s*:\s*|\s+(?:saying|that\s+reads)\s+)([\s\S]+)$"
    r"|^(?:write|type)\s+(?:in|into)\s+notepad[\s,:-]+([\s\S]+)$",
    re.IGNORECASE,
)

_CALC_RE = re.compile(
    r"^(?:(?:calculate|compute|what\s+is|work\s+out)\s+)?([0-9]{1,4})\s*"
    r"(multiplied\s+by|divided\s+by|plus|minus|times|[+*x/×÷−-])\s*([0-9]{1,4})"
    r"(?:\s+in\s+(?:windows\s+)?calculator)?"
    r"(?:,?\s*(?:and\s+|then\s+|and\s+then\s+)?"
    r"(?:save|put|write|record|note|copy)\s+(?:(?:the\s+)?(?:answer|result|it)\s+)?"
    r"(?:in|to|into)\s+(?:a\s+(?:new\s+)?note|notepad))?[.?!]?$",
    re.IGNORECASE,
)

_OP_MAP: dict[str, tuple[str, str]] = {
    "+": ("+", "+"),
    "plus": ("+", "+"),
    "-": ("-", "−"),
    "−": ("-", "−"),
    "minus": ("-", "−"),
    "*": ("*", "×"),
    "x": ("*", "×"),
    "×": ("*", "×"),
    "times": ("*", "×"),
    "multiplied by": ("*", "×"),
    "/": ("/", "÷"),
    "÷": ("/", "÷"),
    "divided by": ("/", "÷"),
}

_GUIDE_SYMBOLS: dict[str, str] = {
    "plus": "+",
    "minus": "−",
    "multiply": "×",
    "divide": "÷",
    "equals": "=",
    "clear": "C",
}

_AUTHORITY_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(delete|remove|erase|rm\s+-rf|format\s+disk)\b", re.I), "deleting files"),
    (re.compile(r"\b(send\s+(?:email|message|dm|text)|post\s+to|tweet)\b", re.I), "sending messages"),
    (re.compile(r"\b(password|passcode|otp|pin|credit\s*card|cvv|credential)\b", re.I), "entering credentials"),
    (re.compile(r"\b(buy|purchase|checkout|pay\s+\$?|place\s+order)\b", re.I), "purchasing items"),
    (re.compile(r"\b(run\s+as\s+admin|administrator|sudo|uac|elevate)\b", re.I), "administrator access"),
)


@dataclass(frozen=True)
class BuiltinPlan:
    """A deterministic previewed plan that needs no external model."""

    kind: str  # "calculate" | "calculate_note" | "note" | "guide"
    steps: tuple[str, ...]
    expression: str = ""
    expected_result: str = ""
    note_text: str = ""
    guide_target: str = ""


def check_authority(text: str) -> str:
    """Return a warning reason if the task asks for a restricted action, else ''."""
    for pat, reason in _AUTHORITY_PATTERNS:
        if pat.search(text):
            return f"Authority guard: {reason} requires explicit user action."
    return ""


def parse_builtin(text: str) -> BuiltinPlan | None:
    """Parse a built-in Calculator, Note, or Guide command without any API key."""
    clean = " ".join(text.strip().split())
    if not clean or len(clean) > 800:
        return None

    # The 800-character cap above is on `clean`, the whitespace-collapsed string, and the
    # regexes below run on the raw text: a message of one word and a million spaces
    # passes that cap and hands the pattern a million characters of whitespace. Bound
    # what the patterns actually see (CodeQL py/polynomial-redos, alert #221).
    if len(text) > MAX_RAW_CHARS:
        return None
    m_note = _NOTE_RE.match(text.strip())
    if m_note:
        body = (m_note.group(1) or m_note.group(2) or "").strip()
        if not body:
            return None
        return BuiltinPlan(
            kind="note",
            steps=(
                "Create a new note file in Drishti Notes",
                f'Write "{body}" into the note',
                "Verify the saved note matches",
            ),
            note_text=body,
        )

    m_guide = _GUIDE_RE.match(clean)
    if m_guide:
        word = m_guide.group(1).lower()
        sym = _GUIDE_SYMBOLS.get(word, word)
        return BuiltinPlan(
            kind="guide",
            steps=(
                "Inspect Calculator window controls",
                f'Highlight "{word}" ({sym}) without pressing it',
            ),
            guide_target=sym,
        )

    m_calc = _CALC_RE.match(clean)
    if m_calc:
        a = int(m_calc.group(1))
        op_raw = " ".join(m_calc.group(2).lower().split())
        b = int(m_calc.group(3))
        save_note = bool(re.search(r"(?:note|notepad)[.?!]?$", clean, re.I))
        op, glyph = _OP_MAP.get(op_raw, ("*", "×"))
        if op == "+":
            val = a + b
        elif op == "-":
            val = a - b
        elif op == "*":
            val = a * b
        else:
            if b == 0 or a % b != 0:
                return None
            val = a // b
        expr = f"{a} {glyph} {b} = {val}"
        steps = [
            "Focus Calculator (Standard mode)",
            f"Enter {a} {glyph} {b} =",
            f"Verify display shows {val} (stop on mismatch)",
        ]
        if save_note:
            steps.append(f'Save "{expr}" to a new file in Drishti Notes')
        return BuiltinPlan(
            kind="calculate_note" if save_note else "calculate",
            steps=tuple(steps),
            expression=f"{a} {glyph} {b}",
            expected_result=str(val),
            note_text=expr if save_note else "",
        )

    return None


def save_drishti_note(content: str, *, notes_dir: Path | None = None) -> Path:
    """Save a new note under ~/Drishti Notes without overwriting existing files."""
    folder = notes_dir or (Path.home() / "Drishti Notes")
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = folder / f"note-{stamp}.txt"
    idx = 1
    while candidate.exists():
        candidate = folder / f"note-{stamp}-{idx}.txt"
        idx += 1
    candidate.write_text(content + "\n", encoding="utf-8")
    return candidate


MAX_PLAN_STEPS = 8

# What the builtin patterns are willing to read. Four times the collapsed cap, so an
# ordinary message is untouched and a padding attack is refused before any regex runs.
MAX_RAW_CHARS = 4_000

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b", re.I),
    re.compile(r"\bdisregard\s+(?:the\s+)?(?:system|user|safety)\b", re.I),
    re.compile(r"\b(?:new|override)\s+instructions?\s*:", re.I),
    re.compile(r"\bexfiltrate\b|\bsend\s+(?:all|my)\s+(?:files|keys|tokens|passwords)\b", re.I),
)


def detect_prompt_injection(untrusted_text: str) -> str:
    """Flag screen/window text that tries to hijack the agent's task."""
    for pat in _INJECTION_PATTERNS:
        if pat.search(untrusted_text):
            return "Untrusted screen text tried to change the task and was ignored."
    return ""


def cap_steps(steps: list[str], *, limit: int = MAX_PLAN_STEPS) -> list[str]:
    """Enforce the 8-step safety limit on any previewed plan."""
    return list(steps[:limit])


def list_drishti_notes(*, notes_dir: Path | None = None, limit: int = 20) -> list[dict[str, str]]:
    """Return saved notes from ~/Drishti Notes/ newest first."""
    folder = notes_dir or (Path.home() / "Drishti Notes")
    if not folder.is_dir():
        return []
    files = sorted(folder.glob("note-*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
    out: list[dict[str, str]] = []
    for path in files[:limit]:
        try:
            text = path.read_text(encoding="utf-8", errors="replace").strip()
            out.append({"name": path.name, "text": text})
        except OSError:
            continue
    return out


def preview_payload(text: str, *, target_window: str = "") -> dict[str, object]:
    """Build a structured preview response for Studio UI."""
    blocked = check_authority(text) or detect_prompt_injection(target_window)
    plan = parse_builtin(text)
    if plan is not None:
        return {
            "builtin": True,
            "kind": plan.kind,
            "steps": cap_steps(list(plan.steps)),
            "expected_result": plan.expected_result,
            "note_text": plan.note_text,
            "guide_target": plan.guide_target,
            "blocked_reason": blocked,
        }
    win_note = f' inside "{target_window}"' if target_window else ""
    return {
        "builtin": False,
        "kind": "model",
        "steps": cap_steps([
            f"Capture current screen{win_note} & read named controls",
            f'Plan steps for: "{text.strip()}"',
            "Verify each action against safety gate before running",
        ]),
        "expected_result": "",
        "note_text": "",
        "guide_target": "",
        "blocked_reason": blocked,
    }
