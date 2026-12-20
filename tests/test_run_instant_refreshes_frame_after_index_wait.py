"""run_instant must re-read a fresh frame after awaiting a cold app-index walk."""

from __future__ import annotations

from pathlib import Path

SESSION = Path(__file__).resolve().parents[1] / "src" / "drishti" / "server" / "session.py"


def test_run_instant_refreshes_frame_after_app_index_wait() -> None:
    text = SESSION.read_text(encoding="utf-8")
    anchor = "blocked_on_index = True"
    idx = text.index(anchor)
    after = text[idx : idx + 600]
    assert "await self.app_index_built()" in after
    assert "await self.fresh()" in after, (
        "run_instant does not refresh the frame after awaiting app_index_built()"
    )
    assert "self.ring.newest()" in after, (
        "run_instant does not re-read the newest frame after awaiting app_index_built()"
    )
