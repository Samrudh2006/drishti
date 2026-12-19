"""Print what the ladder recovers, asks about, misses and gets wrong on the corpus.

    python scripts/measure_element_ladder.py

The corpus is the element tables this repository's tests build
(`tests/corpus/element_tables.json`, recorded by `scripts/record_element_tables.py`).
Every control in it is perturbed the way a real app renames one - a suffix, a mnemonic
prefix, a case change, extra whitespace, or its label moved onto a neighbour - and the
ladder is asked for the name the person would have said. `tests/ladder_corpus.py` holds
the perturbation and the counting, so this report and the test that enforces a zero are
the same measurement.

`wrong` and `guessed` are the numbers that matter. A wrong recovery found a control the
person did not name. A guessed one returned a control while more than one control
plausibly carried the name, which is the rule the ladder exists to keep: it finds, it
never picks.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests import ladder_corpus  # noqa: E402


def main() -> int:
    counts = ladder_corpus.measure()
    print(f"corpus: {ladder_corpus.CORPUS.relative_to(ROOT)}")
    print(f"pairs measured: {counts.pairs}   excluded (the name already ambiguous): {counts.excluded}")
    print()
    print(f"  recovered {counts.recovered:5d}")
    print(f"  asked     {counts.asked:5d}")
    print(f"  missed    {counts.missed:5d}")
    print(f"  wrong     {counts.wrong:5d}   <- must be 0")
    print(f"  guessed   {counts.guessed:5d}   <- must be 0")
    print()
    print("by rung:")
    for rung, n in sorted(counts.by_rung.items()):
        print(f"  {rung:<20} {n:5d}")
    print()
    print("by perturbation:")
    for kind, outcomes in counts.by_kind.items():
        parts = ", ".join(f"{outcome} {n}" for outcome, n in sorted(outcomes.items()))
        print(f"  {kind:<12} {parts}")
    shared, asked = ladder_corpus.ambiguity()
    print()
    print(f"names two controls share: {shared}; asked about: {asked}")
    cases, questions, _ = ladder_corpus.forced_ambiguity()
    print(f"a second control given the same name: {cases}; asked about: {questions}")
    for example in counts.examples[:5]:
        print(f"  note: {example}")
    return 0 if counts.wrong == 0 and counts.guessed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
