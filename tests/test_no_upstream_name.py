"""The upstream project's name does not appear where a reader or user meets it.

The repository began as a layer on an upstream MIT project, and that project's name
stays in exactly three places: the NOTICE file (its copyright line is required to
travel with the code, and it is kept out of LICENSE so that GitHub reads LICENSE as
plain MIT), docs/ATTRIBUTION.md (the record of what came from where), and the
vendored trees themselves, which are that project's own source and are not ours to
rewrite. Everywhere else - our code, the docs, the installer, the site - the product
is Drishti.

Exceptions outside those trees are exact fragments in named files, not permission
to reuse them as our product name. Each exception may occur once in that file.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = "free" "fall"
REPO = f"github.com/walidboulanouar/{UPSTREAM}"
NAME = re.compile(UPSTREAM, re.IGNORECASE)

# Files where the name is required or is not ours to change.
EXEMPT_PATHS = (
    "NOTICE",  # the upstream notice, which MIT requires us to carry verbatim
    "docs/ATTRIBUTION.md",
    "src/vendored/",  # the upstream source tree
    "clients/",  # upstream's Rust clients
    "protocol/",  # upstream's wire protocol
    "docs/UPSTREAM-",  # any upstream document kept verbatim
)

ALLOWED = {
    (".github/workflows/ci.yml", f"https://{REPO}.git"):
        "the provenance test checks our claims against a checkout of the pinned upstream commit",
    ("docs/compare.html", f'<th scope="row">{UPSTREAM}<span>{REPO}</span></th>'): "identifies the compared upstream project",
    ("docs/compare.html", f"<b>{UPSTREAM.title()} is this project's upstream, not a rival.</b>"): "explicit upstream credit",
    ("docs/compare.html", f"<b>Where {UPSTREAM}'s README reads wider than its repo.</b>"): "identifies the third-party README being discussed",
    ("docs/compare.html", f"Two neighbours publish the number that matters: {UPSTREAM},"): "attributes a published benchmark to its source",
    ("docs/compare.html", f"<li><b>{UPSTREAM}</b>, read on 17 December 2026:"): "labels the third-party source entry",
    ("docs/compare.html", f'<a href="https://{REPO}" rel="noopener">{REPO}</a>'): "links to its own repository as evidence",
    ("scripts/ci/doc_refs_check.py", f'"src/{UPSTREAM}/act/windows.py":'): "recognizes an upstream source path cited in Rust attribution",
    ("patches/windows-changed-rect/HOW-TO-APPLY.md", f"`cargo test -p {UPSTREAM}-client-core`"): "runbook names the unchanged upstream crate",
    ("src/drishti/engine/select.py", f'# "{UPSTREAM}" and "vendored" still name the old loop,'): "documents a legacy config alias",
    ("src/drishti/engine/select.py", f'if text in ("{UPSTREAM}", "vendored"):'): "reads the same legacy config alias",
    ("tests/test_engine_context.py", f'assert "{UPSTREAM.title()}" not in mod.system_prompt()'): "checks the main prompt's current name",
    ("tests/test_engine_context.py", f'assert "{UPSTREAM.title()}" not in mod.system_prompt(guide=True, elements=True, pointer=True)'): "checks the guide prompt's current name",
    ("tests/test_engine_context.py", f'assert "{UPSTREAM.title()}" not in mod.build_context(**a_session(app_notes=("Finder", ["sort by date"])))'): "checks the context's current name",
    ("tests/test_update_characterization.py", f'argparse.ArgumentParser(prog="{UPSTREAM}")'): "historical CLI parser fixture",
    ("tests/test_licence.py", f'assert "Copyright (c) 2026 {UPSTREAM.title()} contributors" not in text'): "keeps the attribution out of LICENSE",
    ("tests/test_licence.py", f'assert "Copyright (c) 2026 {UPSTREAM.title()} contributors" in text'): "keeps the attribution in NOTICE",
    ("tests/test_engine_select.py", f'assert resolve("{UPSTREAM}") == "vendored"'): "tests the legacy config alias",
    ("tests/test_engine_select.py", f'assert session_brain_class("{UPSTREAM}") is SessionBrain'): "tests dispatch for the legacy alias",
    ("tests/test_engine_point.py", f'assert b"{UPSTREAM}" not in message.lower()'): "checks the wire uses the current name",
    ("tests/test_engine_ratio.py", f'(tmp_path / "src" / "{UPSTREAM}").mkdir(parents=True)'): "simulated upstream source tree fixture",
    ("tests/test_engine_ratio.py", f'(tmp_path / "src" / "{UPSTREAM}" / "b.py").write_text'): "simulated upstream source file fixture",
    ("tests/test_engine_local_speech.py", f'assert "{UPSTREAM}" not in str(local().models_root()).lower()'): "checks the model path uses the current name",
}

# This root dotfile is a tracked product surface even though it has no suffix.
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
        if not path.is_file():
            continue
        if rel not in CHECKED_NAMES and not rel.startswith(".github/") and (
            "/." in rel or rel.startswith((".", "build/", "src/drishti.egg-info/"))
        ):
            continue
        if path.suffix not in CHECKED_SUFFIXES and rel not in CHECKED_NAMES:
            continue
        if any(rel == item or (item.endswith(("/", "-")) and rel.startswith(item)) for item in EXEMPT_PATHS):
            continue
        out.append(path)
    return out


def test_the_upstream_name_is_not_in_our_tree() -> None:
    offenders: list[str] = []
    unused = set(ALLOWED)
    for path in shipped_files():
        rel = path.relative_to(ROOT).as_posix()
        allowed = sorted((fragment for name, fragment in ALLOWED if name == rel), key=len, reverse=True)
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if not NAME.search(line):
                continue
            raw = line
            for fragment in tuple(allowed):
                if fragment in line:
                    line = line.replace(fragment, "", 1)
                    allowed.remove(fragment)
                    unused.remove((rel, fragment))
            if NAME.search(line):
                offenders.append(f"{rel}:{number}: {raw.strip()[:120]}")
    assert not offenders, "\n".join(offenders)
    assert not unused, f"Remove unused upstream-name exceptions: {sorted(unused)}"


def test_the_notice_and_the_record_still_carry_the_upstream_name() -> None:
    """The notice has to travel with the code; LICENSE is ours alone and says so by omission."""
    assert NAME.search((ROOT / "NOTICE").read_text(encoding="utf-8"))
    assert NAME.search((ROOT / "docs" / "ATTRIBUTION.md").read_text(encoding="utf-8"))
    assert not NAME.search((ROOT / "LICENSE").read_text(encoding="utf-8")), (
        "the upstream name is back in LICENSE, which is the arrangement that stopped "
        "GitHub reading it as MIT"
    )
