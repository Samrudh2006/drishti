"""The frozen build must carry the update trust anchor, or updates answer no_key forever."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_spec_ships_update_keys_from_the_right_place() -> None:
    spec = (ROOT / "packaging" / "drishti.spec").read_text(encoding="utf-8")
    assert '"../src/drishti/update_keys.json", "drishti"' in spec
    # the spec resolves paths from its own folder, so the source must exist from there
    assert (ROOT / "packaging" / "../src/drishti/update_keys.json").resolve().is_file()
