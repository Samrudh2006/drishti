"""The upstream project's name does not appear where a reader or user meets it.

The repository began as a layer on an upstream MIT project, and that project's name
stays in exactly three places: the NOTICE file (its copyright line is required to
travel with the code, and it is kept out of LICENSE so that GitHub reads LICENSE as
plain MIT), docs/ATTRIBUTION.md (the record of what came from where), and the
vendored trees themselves, which are that project's own source and are not ours to
rewrite. Everywhere else - our code, the docs, the installer, the site - the product
is Drishti.

The two identifiers listed in ALLOWED are kept on purpose, each with a comment where
it lives: the installed Windows client's executable name, which we look up on PATH and
do not choose, and the saved config value that selects the vendored engine.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = re.compile(r"freefall", re.IGNORECASE)

# Files where the name is required or is not ours to change.
EXEMPT_PATHS = (
    "NOTICE",  # the upstream notice, which MIT requires us to carry verbatim
    "docs/ATTRIBUTION.md",
    "src/vendored/",  # the upstream source tree
    "clients/",  # upstream's Rust clients
    "protocol/",  # upstream's wire protocol
    "docs/UPSTREAM-",  # any upstream document kept verbatim
)

# Identifiers kept on purpose: the client binary we look up on PATH (its name is the
# upstream build's), and the saved config value that selects the vendored engine.
ALLOWED = (
    "freefall-windows",  # the installed client's executable name
    '"freefall"',  # a saved engine choice meaning the vendored engine
    "cargo test -p freefall-client-core",  # an upstream crate name, not ours
    '"Freefall" not in',  # a test asserting the prompt does not say it
    'Copyright (c) 2026 Freefall contributors',  # the notice the licence must carry
    'LICENSE-freefall',  # a test asserting that file is gone
    "protocol/freefall-protocol.v1.json",  # the upstream protocol document's name
)

# A file with no suffix is skipped by the suffix list, and .gitattributes carried the
# name in a comment for as long as this test existed: the comment was not a surface
# anyone had looked at.
CHECKED_NAMES = (".gitattributes",)

CHECKED_SUFFIXES = (
    ".py",
    ".md",
    ".toml",
    ".bat",
    ".yml",
    ".yaml",
    ".spec",
    ".json",
    ".html",
    ".css",
    ".js",
    ".svg",  # a diagram is read by people too, and one carried the name
)


def shipped_files() -> list[Path]:
    out = []
    for path in ROOT.rglob("*"):
        rel = path.relative_to(ROOT).as_posix()
        if not path.is_file() or "/." in rel or rel.startswith((".", "build/", "src/drishti.egg-info/")):
            continue
        if path.suffix not in CHECKED_SUFFIXES and rel not in CHECKED_NAMES:
            continue
        if any(rel.startswith(prefix) or rel == prefix for prefix in EXEMPT_PATHS):
            continue
        out.append(path)
    return out


def test_the_upstream_name_is_not_in_our_tree() -> None:
    offenders: list[str] = []
    for path in shipped_files():
        rel = path.relative_to(ROOT).as_posix()
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if not NAME.search(line):
                continue
            if any(allowed in line for allowed in ALLOWED):
                continue
            offenders.append(f"{rel}:{number}: {line.strip()[:120]}")
    assert not offenders, "\n".join(offenders)


def test_the_notice_and_the_record_still_carry_the_upstream_name() -> None:
    """The notice has to travel with the code; LICENSE is ours alone and says so by omission."""
    assert NAME.search((ROOT / "NOTICE").read_text(encoding="utf-8"))
    assert NAME.search((ROOT / "docs" / "ATTRIBUTION.md").read_text(encoding="utf-8"))
    assert not NAME.search((ROOT / "LICENSE").read_text(encoding="utf-8")), (
        "the upstream name is back in LICENSE, which is the arrangement that stopped "
        "GitHub reading it as MIT"
    )
