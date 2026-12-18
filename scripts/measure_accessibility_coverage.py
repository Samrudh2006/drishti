"""How much of a window our text-first grounding can actually see, measured.

This exists to answer one question before anyone takes an OCR dependency: of the
controls a person would click, what fraction does the accessibility tree expose,
and how many of those come with a name we can put in the prompt? A button with no
name is invisible to a text-first agent even when the tree lists it, and that is the
population OCR would be buying.

Run it on Windows, in the account Drishti runs in:

    python scripts/measure_accessibility_coverage.py --seconds 20
    python scripts/measure_accessibility_coverage.py --app notepad.exe --app chrome.exe --seconds 5

For each window it reports:

  actionable   controls the tree exposes that a person could click or type into
  named        how many of those carry a non-empty Name (what our grounding needs)
  unnamed      exposed but nameless: the case OCR would cover
  blind        the tree exposes nothing actionable at all (Electron, games, canvases)

`--seconds` samples the foreground window repeatedly, so the easy way to use it is to
switch to each app while it runs. Nothing is captured, stored or sent: it reads the
tree and prints numbers.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from typing import Any

# The control types a person clicks. Everything else in the tree (panes, groups,
# images, text) is structure, and counting it would flatter the number.
ACTIONABLE = frozenset({
    "ButtonControl", "SplitButtonControl", "MenuItemControl", "EditControl", "DocumentControl",
    "CheckBoxControl", "RadioButtonControl", "ComboBoxControl", "ListItemControl", "TreeItemControl",
    "TabItemControl", "HyperlinkControl", "SliderControl", "SpinnerControl", "DataItemControl",
})


def coverage_of_window(auto: Any, control: Any, limit: int = 4000) -> dict[str, Any]:
    """Walk one window and count the actionable controls and their names."""
    actionable = named = 0
    unnamed_examples: list[str] = []
    seen = 0
    try:
        walker = auto.GetControlViewWalker()
        stack = [control]
        while stack and seen < limit:
            node = stack.pop()
            seen += 1
            try:
                kind = node.ControlTypeName
                if kind in ACTIONABLE:
                    actionable += 1
                    name = (node.Name or "").strip()
                    if name:
                        named += 1
                    elif len(unnamed_examples) < 5:
                        unnamed_examples.append(f"{kind} at {node.BoundingRectangle}")
                child = walker.GetFirstChildElement(node)
                while child:
                    stack.append(child)
                    child = walker.GetNextSiblingElement(child)
            except Exception:
                continue
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    return {
        "actionable": actionable,
        "named": named,
        "unnamed": actionable - named,
        "unnamed_examples": unnamed_examples,
        "nodes_walked": seen,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=20.0, help="how long to sample the foreground window")
    parser.add_argument("--app", action="append", default=[], help="only count windows of this process name")
    parser.add_argument("--json", action="store_true", help="print the rows as JSON")
    args = parser.parse_args()

    try:
        import uiautomation as auto  # type: ignore[import-not-found]
    except Exception as exc:
        print(f"cannot measure here: {type(exc).__name__}: {exc}")
        print("this needs Windows and the uiautomation package, which is what the client already uses for the element list.")
        return 2

    rows: dict[str, dict[str, Any]] = defaultdict(lambda: {"windows": 0, "actionable": 0, "named": 0, "unnamed": 0, "blind": 0})
    deadline = time.monotonic() + args.seconds
    last = ""
    while time.monotonic() < deadline:
        try:
            window = auto.GetForegroundControl()
            title = (window.Name or "").strip() or "(untitled)"
            process = ""
            try:
                process = window.ProcessId and auto.ProcessIdToName(window.ProcessId) or ""
            except Exception:
                process = ""
        except Exception:
            time.sleep(0.25)
            continue
        if args.app and process and process.casefold() not in {a.casefold() for a in args.app}:
            time.sleep(0.25)
            continue
        key = f"{process or 'unknown'} - {title[:60]}"
        if key == last:
            time.sleep(0.25)
            continue
        last = key
        result = coverage_of_window(auto, window)
        row = rows[key]
        row["windows"] += 1
        if "error" in result:
            row["error"] = result["error"]
        else:
            row["actionable"] += result["actionable"]
            row["named"] += result["named"]
            row["unnamed"] += result["unnamed"]
            row["blind"] += 1 if result["actionable"] == 0 else 0
            if result["unnamed_examples"]:
                row.setdefault("unnamed_examples", result["unnamed_examples"])
        time.sleep(0.25)

    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    if not rows:
        print("no window sampled; switch to an app while this runs")
        return 1
    print(f"{'window':<52} {'actionable':>10} {'named':>7} {'unnamed':>8} {'blind':>6}")
    total_actionable = total_named = 0
    for key, row in sorted(rows.items(), key=lambda item: -item[1]["actionable"]):
        print(f"{key[:52]:<52} {row['actionable']:>10} {row['named']:>7} {row['unnamed']:>8} {row['blind']:>6}")
        total_actionable += row["actionable"]
        total_named += row["named"]
    if total_actionable:
        share = 100.0 * total_named / total_actionable
        print(f"\nnamed share: {share:.1f}% of {total_actionable} actionable controls")
        print("that share is what text-first grounding can reach; the rest is what OCR would buy.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
