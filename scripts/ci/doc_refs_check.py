"""Every path a document names, checked against the tree.

A document that points at a file which is not there costs a reader the time it
takes to look, and a document that is wrong about where something lives is worse
than one that says nothing. This walks every `.md` file, pulls out the paths it
names in backticks and the paths it links to, and checks each one.

A reference resolves if the target exists relative to the document, relative to
the repository root, or anywhere in the tree under that name. What is left is
either a stale claim or a path that is deliberately not in the tree, and the
second kind is listed in `ALLOWED` below with the reason, so a new one cannot
appear quietly.

Exit 0 when every reference resolves or is explained. Exit 1 with the list when
one is neither.
"""

from __future__ import annotations

import re
import subprocess
import sys

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Paths a document names on purpose and this tree does not contain. Each entry
# says why, so the next reader does not have to work it out again.
ALLOWED: dict[str, str] = {
    "src/vendored": "named as the tree that was replaced; the documents say it is gone",
    "src/vendored/": "same tree, named with a trailing slash",
    "src/vendored/providers/": "same tree, named as the provider package that was deleted",
    "src/vendored/cli.py": "same tree, named as the command line that was deleted",
    "src/vendored/safety/": "same tree, named as the safety package that was deleted",
    "assets/hero.mp4": "the instruction for the first Windows recording, which does not exist yet",
    "evals/voice_repeat/task.wav": "a consented speaker's recording the reader supplies and the README says never to commit; its absence is correct",
    "docs/favicon-snippet.html": "the brand bundle's own snippet, which lives with the brand project",
    "clients/macos/": "the macOS client's destination, described as a move that has not happened",
    "src/freefall/act/windows.py": "an upstream path quoted to credit it, not a file in this tree",
    "src/build.py": "named in the scorecard as a stale path this checker found, now build2.py",
    "tests/test_protocol_spec.py": "named in the scorecard as a stale path this checker found, now the real tests",
    "tests/ci_gc_probe.enabled": "the switch that turns the collection probe on for one Windows job; its absence is the default and the document says so",
    "packaging/Output": "where the Windows installer job writes the setup it builds; the folder exists on a runner and never in the tree",
}

# A reference is a path that starts at a directory this repository has, or an
# explicit relative link. Anything else in backticks (`act/`, `/api/tags`,
# `favicon-16/24/32/48.png`) is a name or a URL path, not a claim about a file,
# and counting those would bury the real ones.
#
# `voiceagent` is here because a directory that is not in this tuple is a directory whose
# documents are not checked at all, and the first version of this change proved it the
# expensive way: with the Android tree at the root and `voiceagent` missing from the
# tuple, a line claiming `voiceagent/docs/NOT-A-FILE.md` was planted in a tracked
# document and the count did not move - 573 references, 0 unexplained, and the six real
# ones had stopped being counted rather than being resolved. A guard that stops looking
# at part of the tree is wrong about that part and nobody knows.
TOP = (
    "src", "tests", "scripts", "docs", "packaging", "protocol", "clients", "skills", "evals", "assets", ".github",
    "voiceagent",
)
BACKTICK = re.compile(r"`((?:" + "|".join(TOP) + r")/[A-Za-z0-9_./\-]+)`")
LINK = re.compile(r"\]\((\.{1,2}/[A-Za-z0-9_./\-]+\.(?:md|py|json|yml|yaml|txt|png|svg|mp4|html))\)")


def tracked_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [Path(line) for line in out.splitlines() if line]


def documents(files: list[Path]) -> list[Path]:
    return [f for f in files if f.suffix == ".md"]


def resolves(ref: str, doc: Path, by_name: dict[str, list[Path]], files: list[Path]) -> bool:
    if (ROOT / ref).exists() or (ROOT / doc.parent / ref).exists():
        return True
    if by_name.get(Path(ref).name):
        return True
    # A directory reference (`assets/fonts/`) resolves when a tracked file lives
    # under it anywhere in the tree, since the document may be rooted elsewhere.
    stem = ref.rstrip("/") + "/"
    # as_posix(), because str(Path) uses a backslash on Windows: `assets/fonts/` never
    # matches `assets\fonts\x.png`, so every directory reference that resolves only here
    # was unexplained on the windows job and fine everywhere else. Same counts, one
    # reference, and the difference was the separator.
    return any(stem in f.as_posix() for f in files)


def main() -> int:
    files = tracked_files()
    by_name: dict[str, list[Path]] = {}
    for f in files:
        by_name.setdefault(f.name, []).append(f)

    checked = 0
    missing: list[tuple[str, int, str]] = []
    for doc in documents(files):
        text = (ROOT / doc).read_text(encoding="utf-8", errors="ignore")
        for number, line in enumerate(text.splitlines(), 1):
            for ref in set(BACKTICK.findall(line)) | set(LINK.findall(line)):
                if ref.startswith("http") or ref.endswith("..."):
                    continue
                checked += 1
                if not resolves(ref, doc, by_name, files) and ref not in ALLOWED:
                    missing.append((str(doc), number, ref))

    print(f"{checked} references in {len(documents(files))} documents, {len(missing)} unexplained")
    for doc, number, ref in missing:
        print(f"  {doc}:{number} -> {ref}")
    if missing:
        print("Either fix the reference or add it to ALLOWED in this file with the reason.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
