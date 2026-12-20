"""cmd_undo must send key presses through SafetyGate + GatedSink, not a raw Executor."""

from __future__ import annotations

from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "src" / "drishti" / "cli.py"


def test_cmd_undo_wraps_executor_in_gated_sink() -> None:
    text = CLI.read_text(encoding="utf-8")
    start = text.index("def cmd_undo(")
    end = text.index("def cmd_watch(")
    body = text[start:end]
    assert "GatedSink(" in body, "cmd_undo constructs a raw Executor without GatedSink"
    assert "SafetyGate" in body, "cmd_undo does not consult SafetyGate before pressing keys"
