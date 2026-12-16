"""A repeatable job leaves a runnable script, not a transcript of clicks.

The idea is from CUAWright (MIT), written our own way: once a skill's steps are
known - element names, actions, and the values that were filled in - the second run
should be a program, not another sequence of model decisions. A program is faster,
cheaper, reviewable, and it fails loudly instead of improvising.

So a skill that ran successfully can emit `run.py` beside its `SKILL.md`:

* the steps name elements, never coordinates, so a moved button does not break it;
* the values stay as named gaps, supplied on the command line, so nothing personal
  is baked into the file;
* an element that cannot be found stops the script with a clear message instead of
  clicking the nearest thing, which is the failure mode this is meant to avoid.

The generated script is ordinary Python that imports the same modules the agent
uses. It is a file the user can read, edit and keep.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .skills import Skill

SCRIPT_NAME = "run.py"

TEMPLATE = '''#!/usr/bin/env python3
"""{title}

Generated from the skill's replay: element names, not points. Values are supplied on
the command line, so nothing personal is stored in this file.

    python {script_name} --url <page> --set <gap>=<value> [--headed]
"""

from __future__ import annotations

import argparse
import json
import sys

from drishti.browser.act import execute
from drishti.browser.cdp import BrowserUnavailable, CdpError, open_page
from drishti.structure.elements import Action, Snapshot

STEPS = {steps}


def index_of(snapshot: Snapshot, name: str) -> int:
    """The number of the element with this name, or 0 when it is not there."""
    for index in range(1, len(snapshot) + 1):
        if snapshot.locate(index).label().strip() == name:
            return index
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description={title!r})
    parser.add_argument("--url", required=True, help="the page this job runs on")
    parser.add_argument("--set", action="append", default=[], metavar="GAP=VALUE")
    parser.add_argument("--headed", action="store_true", help="show the browser window")
    args = parser.parse_args(argv)

    values = {{}}
    for item in args.set:
        gap, _, value = item.partition("=")
        values[gap.strip()] = value

    try:
        chrome, page = open_page("about:blank", headless=not args.headed)
    except BrowserUnavailable as exc:
        print(f"no browser to drive: {{exc}}", file=sys.stderr)
        return 1
    try:
        page.navigate(args.url)
        for step in STEPS:
            snapshot = Snapshot(page.elements(), source=args.url)
            index = index_of(snapshot, step["target"])
            if not index:
                print(f"could not find {{step['target']!r}}; stopping", file=sys.stderr)
                return 3
            if step["do"].startswith("type"):
                gap = step.get("gap") or ""
                text = values.get(gap)
                if text is None:
                    print(f"no value for {{gap!r}}; pass --set {{gap}}=...", file=sys.stderr)
                    return 2
                execute(page, snapshot, Action("type", index, text), token=snapshot.token)
            else:
                execute(page, snapshot, Action("click", index), token=snapshot.token)
            print(f"did {{step['do']}} on {{step['target']!r}}")
        final = Snapshot(page.elements(), source=args.url)
        read = [final.locate(i).label() for i in range(1, len(final) + 1) if final.locate(i).label()]
        print(json.dumps({{"read": read[:12]}}))
        return 0
    except CdpError as exc:
        print(f"the page refused that: {{exc}}", file=sys.stderr)
        return 1
    finally:
        page.close()
        chrome.close()


if __name__ == "__main__":
    raise SystemExit(main())
'''


def steps_from_replay(replay: dict[str, Any]) -> list[dict[str, str]]:
    """The steps a script can carry out: a do, a target name, and maybe a gap."""
    steps: list[dict[str, str]] = []
    for raw in replay.get("steps") or []:
        if not isinstance(raw, dict):
            continue
        target = str(raw.get("target") or "").strip()
        doing = str(raw.get("do") or "").strip().lower()
        if not target or not doing:
            # A step without a target is judgement, not a click: a script cannot
            # carry it, and pretending otherwise would produce a script that
            # silently skips part of the job.
            continue
        steps.append({"do": doing, "target": target, "gap": str(raw.get("gap") or "")})
    return steps


def emit(replay: dict[str, Any], *, name: str, script_name: str = SCRIPT_NAME) -> str:
    """The script's source, ready to write beside SKILL.md."""
    steps = steps_from_replay(replay)
    title = f"{name}: a scripted job"
    return TEMPLATE.format(
        title=title,
        script_name=script_name,
        steps=json.dumps(steps, indent=4, ensure_ascii=False),
    )


def write_script(skill: Skill, replay: dict[str, Any], *, script_name: str = SCRIPT_NAME) -> Path:
    """Write run.py beside the skill. Refuses when the replay has nothing a script can do."""
    steps = steps_from_replay(replay)
    if not steps:
        raise ValueError(
            "this skill has no steps a script can carry out; its steps are judgement, "
            "so it stays a model job"
        )
    path = skill.path / script_name
    path.write_text(emit(replay, name=skill.name, script_name=script_name), encoding="utf-8")
    return path


def load_replay(skill: Skill) -> dict[str, Any] | None:
    """The skill's replay.json, if it has one."""
    path = skill.path / "replay.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None
