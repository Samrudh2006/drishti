"""The provenance record, checked against the things it describes.

Three kinds of claim here went false without a test going red:

* a commit hash named in docs/ATTRIBUTION.md that no clone could resolve - four
  of them did, and nothing noticed;
* a number in a document that the script producing it no longer prints - the
  ratio counts, the reference count, the containment shares;
* a statement about the pinned upstream tree that stopped being true when
  clients/ was edited - "byte for byte in all 84 files".

Each test either checks the claim or skips with the reason it cannot, naming the
command that would check it. A skip that says what it would have checked is the
point: a silent skip is how the four hashes survived.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ATTRIBUTION = ROOT / "docs" / "ATTRIBUTION.md"
PINNED = "027b9aa6bb363acadb06f3843113fe5f9ee093ae"

# A hash is a commit of this repository unless its line says it belongs to
# another one: the pinned upstream commit, the openskydive commit and the
# swanada revision are all named as someone else's.
_OTHER_REPOSITORY = ("Source:", "Commit:", "Revision:")


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _flat(path: Path) -> str:
    """The document with its line wrapping removed, for matching a sentence."""
    return re.sub(r"\s+", " ", _text(path))


def _git(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=str(cwd or ROOT), capture_output=True, text=True, check=False
    )


def _resolves(commit: str) -> bool:
    return _git("cat-file", "-e", f"{commit}^{{commit}}").returncode == 0


def _tree_at(commit: str, into: Path) -> Path:
    """The tree at a commit, unpacked, so a script can be run against it."""
    archive = subprocess.run(
        ["git", "archive", commit], cwd=str(ROOT), capture_output=True, check=False
    )
    assert archive.returncode == 0, f"git archive {commit} failed: {archive.stderr!r}"
    tar_path = into / "tree.tar"
    tar_path.write_bytes(archive.stdout)
    with tarfile.open(tar_path) as tar:
        tar.extractall(into)  # noqa: S202 - our own archive of our own commit
    return into


def _script_numbers(tree: Path) -> dict[str, int]:
    """What scripts/engine_ratio.py prints for a tree: ours and reference."""
    run = subprocess.run(
        [sys.executable, "scripts/engine_ratio.py", "--json"],
        cwd=str(tree),
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, f"engine_ratio.py failed in {tree}: {run.stderr}"
    data = json.loads(run.stdout)
    ours = data["ours"] if isinstance(data.get("ours"), list) else [data["ours"]]
    ref = data["reference"][0] if isinstance(data.get("reference"), list) else data["reference"]
    # The protocol phase made one Rust crate ours, so `ours` is two rows now: the
    # Python package and that crate. Both are numbers a document quotes, so both are
    # returned; a tree with one row keeps the shape it had.
    rust = ours[1] if len(ours) > 1 else {"lines": 0, "files": 0}
    return {
        "ours_lines": ours[0]["lines"],
        "ours_files": ours[0]["files"],
        "ours_rust_lines": rust["lines"],
        "ours_rust_files": rust["files"],
        "ref_lines": ref["lines"],
        "ref_files": ref["files"],
    }


def _int(text: str) -> int:
    return int(text.replace(",", ""))


def _numbers(text: str, pattern: str, what: str) -> tuple[str, ...]:
    match = re.search(pattern, text)
    assert match, f"{what}: the sentence this test reads is no longer in the document"
    return match.groups()


def test_every_commit_hash_the_record_cites_resolves() -> None:
    """docs/ATTRIBUTION.md: every hash it cites is a commit a reader can open.

    The four hashes the record itself says are not in this repository are the one
    exception, and they are checked the other way: the note has to be true, so
    none of them may resolve. That is what makes this test able to fail - before
    the note existed, those four were cited like any other and nothing noticed
    that no clone could resolve them.
    """
    text = _text(ATTRIBUTION)
    lines = text.splitlines()

    note = re.search(
        r"Four of the commits named below - ([0-9a-f]{7}), ([0-9a-f]{7}), ([0-9a-f]{7}) and ([0-9a-f]{7}) - are",
        re.sub(r"\s+", " ", text),
    )
    absent = set(note.groups()) if note else set()

    # The pinned upstream commit is another repository's, and docs/PINNED.txt is
    # where it is recorded; it is cited in the record and cannot be resolved here.
    pinned = (ROOT / "docs" / "PINNED.txt").read_text(encoding="utf-8").split()[0]

    cited: dict[str, str] = {}
    for line in lines:
        if any(marker in line for marker in _OTHER_REPOSITORY):
            continue
        for commit in re.findall(r"\b[0-9a-f]{7,40}\b", line):
            if commit == pinned or pinned.startswith(commit):
                continue
            cited.setdefault(commit, line.strip())

    assert cited, "no commit hashes found in docs/ATTRIBUTION.md; this test is reading nothing"

    unresolved = [c for c in cited if c not in absent and not _resolves(c)]
    assert not unresolved, (
        "docs/ATTRIBUTION.md cites commits that are not in this repository: "
        + ", ".join(f"{c} ({cited[c]})" for c in unresolved)
        + ". Either name the commit that is in this history, or say in the record "
        "that it is not, as the four in the note do."
    )

    resolvable = [c for c in absent if _resolves(c)]
    assert not resolvable, (
        "the record says these commits are not in this repository, but they resolve: "
        + ", ".join(resolvable)
        + ". The note is now wrong, and the entries that cite them can be checked again."
    )


def test_the_numbers_in_the_documents_are_what_the_scripts_print(tmp_path: Path) -> None:
    """The ratio counts in README, ENGINE-MAP and REWRITE, at the commit they name.

    A number typed into a document is wrong the day the tree moves; a number the
    document pins to a commit can be checked forever, which is why each of these
    sentences names its commit. The commit is read from the sentence, so a
    document that moves its numbers to a new commit is checked at that commit.
    """
    trees: dict[str, Path] = {}
    checked = 0

    def ratio(commit: str) -> dict[str, int]:
        if commit not in trees:
            folder = tmp_path / commit
            folder.mkdir()
            trees[commit] = _tree_at(commit, folder)
        return _script_numbers(trees[commit])

    readme = _flat(ROOT / "README.md")
    commit, ours_lines, ours_files = _numbers(
        readme,
        r"At `([0-9a-f]{7})`: ([\d,]+) lines of ours in (\d+) files",
        "README.md",
    )
    (rust_lines,) = _numbers(
        readme,
        r"([\d,]+) lines of Rust that is ours in `clients/protocol`",
        "README.md",
    )
    ref_lines, ref_files = _numbers(
        readme,
        r"and ([\d,]+) lines of Rust in (\d+) files kept for reference and not part of the product",
        "README.md",
    )
    numbers = ratio(commit)
    assert (_int(ours_lines), int(ours_files)) == (numbers["ours_lines"], numbers["ours_files"]), (
        f"README.md says {ours_lines} lines in {ours_files} files at {commit}; "
        f"scripts/engine_ratio.py prints {numbers['ours_lines']} in {numbers['ours_files']}"
    )
    assert _int(rust_lines) == numbers["ours_rust_lines"], (
        f"README.md says {rust_lines} lines of our Rust at {commit}; "
        f"the script prints {numbers['ours_rust_lines']}"
    )
    assert (_int(ref_lines), int(ref_files)) == (numbers["ref_lines"], numbers["ref_files"]), (
        f"README.md says {ref_lines} lines of Rust in {ref_files} files at {commit}; "
        f"the script prints {numbers['ref_lines']} in {numbers['ref_files']}"
    )
    checked += 1

    engine_map = _flat(ROOT / "docs" / "ENGINE-MAP.md")
    commit, ours_lines, ours_files = _numbers(
        engine_map,
        r"Ours at `([0-9a-f]{7})` \([^)]+\): ([\d,]+) lines in `src/drishti` across (\d+) files",
        "docs/ENGINE-MAP.md",
    )
    (ref_lines,) = _numbers(
        engine_map, r"The ([\d,]+) lines of Rust in `clients/`", "docs/ENGINE-MAP.md"
    )
    (tail_ours,) = _numbers(
        engine_map, r"Ours: ([\d,]+) lines", "docs/ENGINE-MAP.md"
    )
    numbers = ratio(commit)
    assert (_int(ours_lines), int(ours_files)) == (numbers["ours_lines"], numbers["ours_files"]), (
        f"ENGINE-MAP.md says {ours_lines} lines in {ours_files} files at {commit}; "
        f"the script prints {numbers['ours_lines']} in {numbers['ours_files']}"
    )
    assert _int(ref_lines) == numbers["ref_lines"], (
        f"ENGINE-MAP.md says {ref_lines} lines of Rust at {commit}; "
        f"the script prints {numbers['ref_lines']}"
    )
    assert _int(tail_ours) == numbers["ours_lines"], (
        f"ENGINE-MAP.md's closing line says {tail_ours} lines ours; the script prints "
        f"{numbers['ours_lines']} at {commit}. The two numbers in that file have to agree."
    )
    checked += 1

    rewrite = _flat(ROOT / "docs" / "REWRITE.md")
    commit, ours_lines, ref_lines = _numbers(
        rewrite,
        r"Counted at `([0-9a-f]{7})` on [\d-]+: \*\*([\d,]+) lines ours; 0 lines of vendored code the product imports; ([\d,]+) lines of Rust under `clients/`",
        "docs/REWRITE.md",
    )
    numbers = ratio(commit)
    assert _int(ours_lines) == numbers["ours_lines"], (
        f"REWRITE.md says {ours_lines} lines ours at {commit}; the script prints {numbers['ours_lines']}"
    )
    assert _int(ref_lines) == numbers["ref_lines"], (
        f"REWRITE.md says {ref_lines} lines of Rust at {commit}; the script prints {numbers['ref_lines']}"
    )
    checked += 1

    scorecard = _flat(ROOT / "docs" / "SCORECARD.md")
    run = subprocess.run(
        [sys.executable, "scripts/ci/doc_refs_check.py"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    live = re.search(r"(\d+) references in (\d+) documents, (\d+) unexplained", run.stdout)
    assert live, f"doc_refs_check.py printed nothing this test can read: {run.stdout!r}"
    # E1 states the outcome, not a total. A total here counts the document this row
    # is written in, so quoting it makes the row wrong the moment anyone edits it -
    # three separate people measured 278, 272 and 256 on the same check and all three
    # were right. What the row must not do is claim the check passes when it does not.
    assert "nothing unexplained" in scorecard, (
        "SCORECARD.md E1 no longer says the reference check reports nothing unexplained"
    )
    assert live.group(3) == "0", (
        # Only the lines that name an unexplained path, not the whole of run.stdout: the
        # runner truncates a long failure message and the names are what the message is for.
        "SCORECARD.md E1 says nothing is unexplained; doc_refs_check.py reports "
        f"{live.group(3)}:\n"
        + "\n".join(line for line in run.stdout.splitlines() if "->" in line or "unexplained" in line)
    )
    # A red checker is allowed only when the row names every path it could not
    # resolve, so the document discloses the gap instead of the test hiding it.
    stray = [line.split("->")[-1].strip() for line in run.stdout.splitlines() if "->" in line]
    for path in stray:
        assert path in scorecard, (
            f"doc_refs_check.py reports {path} as unexplained and SCORECARD.md does not name it, "
            "so the row is claiming more than the checker found"
        )
    assert (run.returncode == 0) == (not stray), (
        f"doc_refs_check.py exited {run.returncode} with {len(stray)} unexplained references: "
        f"{run.stdout}{run.stderr}"
    )
    checked += 1

    assert checked == 4, checked


def _upstream_checkout() -> Path | None:
    """A checkout of the pinned upstream commit, if DRISHTI_UPSTREAM names one.

    The path is read from the environment rather than guessed, because this
    repository keeps the upstream project's name out of its own files
    (tests/test_no_upstream_name.py) and a default path would spell it here.
    """
    candidate = os.environ.get("DRISHTI_UPSTREAM")
    if not candidate:
        return None
    path = Path(candidate)
    if not (path / "clients").is_dir():
        return None
    head = _git("rev-parse", "HEAD", cwd=path)
    if head.returncode == 0 and head.stdout.strip().startswith(PINNED[:12]):
        return path
    return None


def test_the_upstream_comparison_in_the_record_is_still_true() -> None:
    """docs/ATTRIBUTION.md: how much of clients/ is still the pinned upstream's.

    The record names every file under clients/ that is not byte for byte, and says that a
    file it does not name is byte for byte. Both halves are checked here against a checkout
    of the pinned commit, so the next change to a Rust client fails this test instead of
    quietly making the record false - which is how "byte for byte in all 84 files" survived
    six commits that changed them.

    The record deliberately carries no count. It used to say "5 of the 95 files are byte for
    byte; the other ninety are named", and on 19 December `44f25fd0` added a file to
    `clients/` without regenerating the number, so the document was one behind from that
    commit until this test caught it. A number maintained by hand in a document is a number
    that goes stale on the next commit that does not think about it; the list is derived from
    the tree, so the list is what is asserted.
    """
    upstream = _upstream_checkout()
    if upstream is None:
        pytest.skip(
            "no checkout of the pinned upstream commit (set DRISHTI_UPSTREAM to a checkout of "
            f"{PINNED}). With one, this compares every file under clients/ "
            "against the pinned commit and checks that the count and the ten named files in "
            "docs/ATTRIBUTION.md still match."
        )

    ours = ROOT / "clients"
    theirs = upstream / "clients"
    differing = sorted(
        str(path.relative_to(ROOT))
        for path in ours.rglob("*")
        if path.is_file() and (not (theirs / path.relative_to(ours)).is_file()
                               or (theirs / path.relative_to(ours)).read_bytes() != path.read_bytes())
    )
    total = sum(1 for path in ours.rglob("*") if path.is_file())

    assert total >= len(differing)
    flat = _flat(ATTRIBUTION)
    assert " files are byte for byte" not in flat, (
        "docs/ATTRIBUTION.md carries a hand-counted total again. The list is derived from "
        "the tree, so it is the list that is checked; a number in the prose goes stale on the "
        "next commit that adds a file to clients/."
    )

    named = set(
        re.findall(r"^\s{4,}(clients/[A-Za-z0-9_./-]+)\s", _text(ATTRIBUTION), re.MULTILINE)
    )
    assert named == set(differing), (
        "the files docs/ATTRIBUTION.md names are not the files that differ, and the record "
        "says a file it does not name is byte for byte. Fix it by adding or removing the line "
        "in docs/ATTRIBUTION.md under 'Kept as reference, not built' - no count to update. "
        f"Named but identical: {sorted(named - set(differing))}. "
        f"Differing but not named: {sorted(set(differing) - named)}"
    )

    protocol = ROOT / "protocol" / "drishti-protocol.v1.json"
    # The pinned document's name carries the upstream project's name, which this
    # repository keeps out of its own files (tests/test_no_upstream_name.py), so it
    # is found by shape rather than spelled here.
    pinned = sorted((upstream / "protocol").glob("*-protocol.v1.json"))
    assert len(pinned) == 1, (
        f"expected one protocol document in the upstream checkout, found {pinned}"
    )
    pinned_protocol = pinned[0]
    assert protocol.read_bytes() != pinned_protocol.read_bytes(), (
        "protocol/drishti-protocol.v1.json is byte-identical to the pinned document, but "
        "docs/ATTRIBUTION.md says it carries the selection, confirm and focus events since"
    )


def test_the_containment_numbers_are_checked_once_they_claim_to_be_current() -> None:
    """docs/ATTRIBUTION.md's shares of upstream text, when the record stops disclaiming them.

    The bullet says its numbers are inherited from an earlier tree and were not
    re-derived at 3ca80b4, so comparing them to today's tree would fail on a
    sentence that already admits it. The moment that sentence goes, the numbers
    have to match what the script prints - and the script needs Python 3.12 and a
    checkout of the pinned commit, so without either this skips and says so.
    """
    text = _flat(ATTRIBUTION)
    if "inherited rather than checked" in text:
        pytest.skip(
            "docs/ATTRIBUTION.md says these numbers are inherited rather than checked. Re-run "
            "`python scripts/engine_containment.py --upstream <checkout of the pinned commit>` "
            "on Python 3.12, update the bullet, and drop that sentence; this check then compares "
            "the numbers to the tree."
        )

    if sys.version_info < (3, 12):
        pytest.skip(
            "scripts/engine_containment.py reads tokenize.FSTRING_START, which needs Python 3.12; "
            f"this is {sys.version_info.major}.{sys.version_info.minor}"
        )
    upstream = _upstream_checkout()
    if upstream is None:
        pytest.skip(
            "no checkout of the pinned upstream commit (set DRISHTI_UPSTREAM). With one, this "
            "runs scripts/engine_containment.py and compares its three counts to the bullet."
        )

    run = subprocess.run(
        [sys.executable, "scripts/engine_containment.py", "--upstream", str(upstream)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, f"engine_containment.py failed: {run.stdout}{run.stderr}"
    measured = {
        "modules": int(re.search(r"(\d+) modules under", run.stdout).group(1)),
        "at_50": int(re.search(r"(\d+) at 50 percent", run.stdout).group(1)),
        "at_90": int(re.search(r"(\d+) at 90 percent", run.stdout).group(1)),
    }
    stated = re.search(
        r"(\d+) of the (\d+) Python modules under src/drishti carry upstream code at 50 percent or more, and (\d+) of those at 90",
        text,
    )
    assert stated, "docs/ATTRIBUTION.md no longer states the containment counts in the shape this test reads"
    assert (int(stated.group(1)), int(stated.group(3))) == (measured["at_50"], measured["at_90"]), (
        f"docs/ATTRIBUTION.md says {stated.group(1)} of {stated.group(2)} modules at 50 percent "
        f"and {stated.group(3)} at 90; the script measures {measured['at_50']} of "
        f"{measured['modules']} and {measured['at_90']}"
    )
