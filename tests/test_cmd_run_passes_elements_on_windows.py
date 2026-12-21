"""cmd_run must pass a local ElementStore to Brain so Windows runs do not stay blind."""

from __future__ import annotations

from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "src" / "drishti" / "cli.py"


def test_run_async_passes_elements_store_to_brain() -> None:
    text = CLI.read_text(encoding="utf-8")
    start = text.index("def _run_async(")
    end = text.index("def cmd_run(")
    body = text[start:end]
    assert "elements=" in body, "_run_async creates Brain without an elements store on Windows"
