"""Record the element tables the test suite builds, as a corpus the ladder is measured on.

The ladder's promise is measured against real tables, not invented ones: every table in
`tests/corpus/element_tables.json` was built by a test in this repository, through the
same `parse_table` the client's reader feeds. The recorder runs those test files with a
hook on `parse_table` and writes each distinct payload, so the corpus is a snapshot of
what the suite really constructs rather than a fixture written to flatter the ladder.

    python scripts/record_element_tables.py            # rewrite the corpus
    python scripts/record_element_tables.py --check     # record and compare, no write

`--check` exists so a person can see the corpus drift without a write, and so the
corpus can be regenerated deliberately when the tests that build tables change.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "tests" / "corpus" / "element_tables.json"

# The test files that build element tables. Every one of them goes through
# `drishti.elements.parse_table`, which is where the recorder listens.
SOURCES = (
    "tests/test_engine_elements.py",
    "tests/test_engine_routines.py",
    "tests/test_control_identity.py",
    "tests/test_stale_target_is_refused_not_clicked.py",
    "tests/test_element_list_age_bound.py",
    "tests/test_instant_numbers.py",
    "tests/test_compound_second_half.py",
    "tests/test_verb_parity.py",
    "tests/test_enter_after_typing.py",
    "tests/test_engine_tiers.py",
    "tests/test_engine_act.py",
    "tests/test_gate_characterization.py",
    "tests/test_provenance_authorisation.py",
    "tests/test_frame_space.py",
    "tests/test_engine_ladder.py",
    "tests/test_live_characterization.py",
    "tests/test_observation_authority_wire.py",
    "tests/test_click_landing.py",
    "tests/test_server_routines_catalog.py",
)

MAX_TABLES = 400


def _key(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False)


class Recorder:
    """A pytest plugin: every `parse_table` call's payload, deduplicated."""

    def __init__(self) -> None:
        self.seen: dict[str, dict[str, Any]] = {}
        self._original: Any = None

    def pytest_configure(self, config: Any) -> None:
        from drishti import elements

        self._original = elements.parse_table

        def wrapped(data: dict[str, Any]) -> Any:
            # A payload the validator refuses is not a table: the tests that check the
            # refusal are the reason those calls exist, and recording them would put
            # tables in the corpus that the product can never be handed.
            result = self._original(data)
            try:
                key = _key(data)
            except (TypeError, ValueError):
                return result
            if key not in self.seen and len(self.seen) < MAX_TABLES:
                self.seen[key] = json.loads(key)
            return result

        elements.parse_table = wrapped

    def pytest_unconfigure(self, config: Any) -> None:
        if self._original is not None:
            from drishti import elements

            elements.parse_table = self._original


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="record and compare, do not write")
    args = parser.parse_args(argv)

    import pytest

    recorder = Recorder()
    code = pytest.main(["-q", "-p", "no:cacheprovider", *SOURCES], plugins=[recorder])
    tables = [recorder.seen[key] for key in sorted(recorder.seen)]
    document = {
        "recorded_by": "scripts/record_element_tables.py",
        "from": list(SOURCES),
        "tables": tables,
    }
    text = json.dumps(document, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    if args.check:
        current = CORPUS.read_text(encoding="utf-8") if CORPUS.is_file() else ""
        print(f"recorded {len(tables)} tables; corpus {'matches' if current == text else 'differs'}")
        return 0 if current == text else 1
    CORPUS.parent.mkdir(parents=True, exist_ok=True)
    CORPUS.write_text(text, encoding="utf-8")
    print(f"wrote {len(tables)} tables to {CORPUS.relative_to(ROOT)}")
    return 0 if code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
