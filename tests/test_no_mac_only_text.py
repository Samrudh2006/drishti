"""User-facing CLI and session text must not say 'on this Mac' or 'run install.bat'."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    ROOT / "src" / "drishti" / "cli.py",
    ROOT / "src" / "drishti" / "server" / "session.py",
]
BAD_RE = re.compile(r"on this Mac|on your Mac|stays on this Mac|stay on this Mac|install\.bat")


def test_no_mac_only_or_install_bat_in_user_facing_text() -> None:
    hits: list[str] = []
    for path in FILES:
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith("#"):
                continue
            if BAD_RE.search(line):
                hits.append(f"{path.name}:{lineno}: {stripped}")
    assert not hits, "Found Mac-only or install.bat user-facing text:\n" + "\n".join(hits)
