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
    ('tests/test_first_run_demo.py', UPSTREAM + "'s onboarding runs a dry run with no model, no key and no permission, so a"):
        "a design note naming the project this one came from, in the prose and not in the product's name",
    ('tests/test_setup_panel_shape.py', "opensky's whole floating bar is a list of rows and " + UPSTREAM + ' puts its settings inside the'):
        "a design note naming the project this one came from, in the prose and not in the product's name",
    ('src/drishti/client/setup_page.py', 'list and ' + UPSTREAM + ' puts its settings inside the same panel; both learned the same'):
        "a design note naming the project this one came from, in the prose and not in the product's name",
    ("docs/compare.html", '<p class="sechead__lede">Thirteen independent open projects. Fifteen entries were read, but one is a fork of another (#4, Anil-matcha\'s open-skydive, whose LICENSE names ' + UPSTREAM + " as the original work and whose Windows interrupt file is byte-identical) and one is a client to OpenAI's closed Skydive (#11, colonelpanic8's " + UPSTREAM + '), so this table compares us with thirteen. The name is a trap worth naming: <code>skydive-project/skydive</code> is a Go network-topology project last released in 2021, not a screen agent, and it is not one of them. Every row below states our state with the file or run that proves it, their best state with the source, and the thing that would end our claim. A row whose last column cannot be filled is a row where nothing is being measured.</p>'):
        "the compared-entries table names the upstream project among the fifteen it read",
    ("docs/compare.html", '<td data-label="Their best state, and the source">DeskDive has the strongest published safety story in the fifteen: a local <code>Confirm</code> gate that MCP cannot bypass, and a <code>verify = "os"</code> runtime. ' + UPSTREAM + ' asks before what cannot be undone. None of the fifteen publishes a step that only counts after an observed screen change. <span class="src-date">Their READMEs, read 18 December 2026.</span></td>'):
        "the compared-entries table names the upstream project among the fifteen it read",
    ("docs/compare.html", '<td data-label="Their best state, and the source">Nothing in the fifteen has an undo command. The nearest things are ' + UPSTREAM + '\'s rule that it asks before what cannot be undone, and DeskDive\'s <code>Confirm</code> lock, and neither takes anything back after the fact. <span class="src-date">Their READMEs, read 18 December 2026.</span></td>'):
        "the compared-entries table names the upstream project among the fifteen it read",
    ("docs/compare.html", '<td data-label="Their best state, and the source">DeskDive, localdive, Valen-Team\'s open-skydive and opensky claim all three systems. ' + UPSTREAM + ' ships macOS 14 or later on Apple silicon, with a Windows MSI and a Linux AppImage as previews. tiptour-macos, opendive, Steelman-Labs\' open-skydive and NanoSkydive are macOS only. <span class="src-date">Their READMEs, read 18 December 2026.</span></td>'):
        "the compared-entries table names the upstream project among the fifteen it read",
    ("docs/compare.html", '<td data-label="Their best state, and the source">localdive has a Homebrew tap and an npm package, Valen-Team\'s open-skydive a Homebrew cask, and colonelpanic8\'s ' + UPSTREAM + ' ships winget manifests that are ready to validate and not submitted. None of the fifteen ships a winget package today, from what their READMEs say. <span class="src-date">Their READMEs and the winget repository, read 18 December 2026.</span></td>'):
        "the compared-entries table names the upstream project among the fifteen it read",
    ("docs/compare.html", '<th scope="row">' + UPSTREAM + '<span>github.com/walidboulanouar/' + UPSTREAM + '</span></th>'):
        "the compared-entries table names the upstream project among the fifteen it read",
    ("docs/compare.html", '<p><b>' + UPSTREAM.title() + " is this project's upstream, not a rival.</b> <code>docs/ATTRIBUTION.md</code> records the commit it came from (027b9aa, pinned in <code>docs/PINNED.txt</code>) and what came with it: the whole source tree, its Python brain renamed into <code>src/drishti</code> and rewritten module by module, its Rust clients kept as reference, and its wire protocol. So the honest reading is not us against them. It is what we changed, and what they still do better. They publish a latency table for the push-to-talk path: 23 ms p50 and 27 ms p95 from releasing the keys to the first acknowledged action for an instant command, on an M1 Pro, offline, twenty runs. This repository publishes no such number, and that is a gap rather than a footnote.</p>"):
        "the compared-entries table names the upstream project among the fifteen it read",
    ("docs/compare.html", '<p><b>Where ' + UPSTREAM + '\'s README reads wider than its repo.</b> It calls itself the "#1 open-source alternative to OpenAI Skydive", which is a ranking claim with nothing behind it in the repository, so this page does not repeat it. It also describes the product as an agent for macOS while the releases page ships a Windows MSI and a Linux AppImage. The repository supports the narrower version, and the narrower version is the one written in the table above.</p>'):
        "the compared-entries table names the upstream project among the fifteen it read",
    ("docs/compare.html", '<p>Capture-to-plan has never been measured on a Windows desktop, and the timing numbers this repository can defend are import time, doctor startup and typing speed. Two neighbours publish the number that matters: ' + UPSTREAM + ', 23 ms p50 and 27 ms p95 from releasing the keys to the first acknowledged action for an instant command (M1 Pro, offline, twenty runs), and Opensky, 266 ms median from the last voiced block to the first changed pixel for a scroll (M3 Max, generated speech). Drishti publishes nothing comparable. That is the gap, stated with the numbers it is measured against.</p>'):
        "the compared-entries table names the upstream project among the fifteen it read",
    ("docs/compare.html", '<li><b>' + UPSTREAM + '</b>, read on 17 December 2026: licence, platform support, the speech-to-text path, the CI matrix and the latency table all from <a href="https://github.com/walidboulanouar/' + UPSTREAM + '" rel="noopener">github.com/walidboulanouar/' + UPSTREAM + '</a> (README, <code>.github/workflows/ci.yml</code>, <code>tests/conftest.py</code>); release v0.3.0 published 17 December 2026 06:43 UTC and 24,677 stars from the GitHub API, same day.</li>'):
        "the compared-entries table names the upstream project among the fifteen it read",
    (".github/workflows/ci.yml", f"https://{REPO}.git"):
        "the provenance test checks our claims against a checkout of the pinned upstream commit",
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
    ("docs/RESEARCH-NOTES.md", "### " + UPSTREAM + " - MIT - a described target is resolved by name, and a model is the fallback"):
        "the research note lists the neighbours this pass read, and the upstream is one of them",
    ("src/drishti/brain/loop.py", "no pixel to guess (" + UPSTREAM + "'s `find`). An instruction that names nothing we"):
        "credits the upstream for the idea this comment describes, in a comment and not in the product",
    ("src/drishti/engine/aim.py", UPSTREAM + "'s `find` \"resolves a described target from the target app's accessibility"):
        "credits the upstream for the idea in the docstring of the module that follows it",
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
