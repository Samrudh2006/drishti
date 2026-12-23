"""Claims the README makes, checked against the tree that makes them.

Every one of these was a sentence on the internet that could drift away from the
code without anything failing. The first-run claim already had: the README worded
the install as download-and-run while `install.bat` and `run.bat` are both needed,
and nothing went red. So each claim is asserted here, and a claim that stops being
true fails a test instead of quietly misleading a reader.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import subprocess
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_the_seven_state_tiles_in_the_readme_are_his_seven_files() -> None:
    """README: one drawing per state, seven in all, one file each.

    The table used to point at seven SVGs that were four drawings, and the README
    said so. His sheet has seven drawings, one per state, and the README shows those
    files. Each row's image has to exist, and the seven have to be seven different
    pictures, so a table that quietly reuses one drawing for two states fails here.
    """
    names = re.findall(r'<img src="assets/states/state-([a-z]+)[.]png"', README)
    print(f"the README shows his state files: {names}")
    assert names == ["hold", "listen", "confirm", "say", "plan", "stopped", "error"], names
    digests = {}
    for name in names:
        path = ROOT / "assets" / "states" / f"state-{name}.png"
        assert path.is_file(), f"the README shows {path.name}, which is not in the tree"
        digests[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    assert len(set(digests.values())) == 7, "two states share one file"
    assert not list((ROOT / "assets" / "states").glob("*.svg")), "a drawn state substitute is back"



def test_the_download_hash_in_the_readme_is_the_published_installer_hash() -> None:
    """README: the SHA-256 a person is told to check, and `packaging/installer.sha256`.

    The file that records it is the installer's, because that is what the download line
    offers now. A hash in the README that no file in the tree records cannot be checked
    by anyone reading the tree, and a hash recorded here that the release does not carry
    is the same failure from the other side.
    """
    published = (ROOT / "packaging" / "installer.sha256").read_text(encoding="utf-8").split()
    # sha256sum's own format: the digest, then the file it belongs to.
    assert len(published) == 2, published
    assert re.fullmatch(r"[0-9a-f]{64}", published[0]), published
    assert re.fullmatch(r"Drishti-[\d.]+-setup[.]exe", published[1]), published
    assert published[0] in README, "the README's hash is not the one the release publishes"


def _installer_record() -> dict[str, Any]:
    return json.loads((ROOT / "packaging" / "installer.json").read_text(encoding="utf-8"))


def _tree_version() -> str:
    found = re.search(r'__version__ = "([^"]+)"', (ROOT / "src" / "drishti" / "__init__.py").read_text(encoding="utf-8"))
    assert found, "src/drishti/__init__.py no longer carries __version__"
    return found.group(1)


def _record_version() -> str:
    found = re.search(r"Drishti-([\d.]+)-setup[.]exe", _installer_record()["file"])
    assert found, _installer_record()["file"]
    return found.group(1)


def _release_tags() -> set[str]:
    """The `v*` tags this clone can see, without the `v`.

    CI checks out with tags fetched, so a release that exists as a tag is visible here.
    A checkout that cannot see tags returns nothing and the tag half of the check below
    says so instead of pretending the tag is missing.
    """
    try:
        finished = subprocess.run(
            ["git", "tag", "--list", "v*"], cwd=ROOT, capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return set()
    return {line.strip()[1:] for line in finished.stdout.splitlines() if line.strip().startswith("v")}


def _as_numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split(".") if part.isdigit())


def test_the_download_line_is_the_installer_the_tree_records() -> None:
    """README: file name, byte size and digest, against the record of the published build.

    On 22 December 2026 the front page offered `Drishti-0.1.9-setup.exe` while the site
    and the release page served 0.3.4. `packaging/installer.sha256` and the README agreed
    with each other and neither was tied to anything else, so every bump left the two of
    them consistent with each other and wrong about the release, and the old test that
    compared them passed the whole way.

    The record is the published build's own numbers, because the byte size and digest of
    a build do not exist until it is built: a bump to a version that has not been tagged
    yet cannot fill them in, and a check that demanded it would fail on the bump itself
    and teach everyone to skip it. So the tie to the package is the release tag. While
    `v{__version__}` does not exist, the front page may still name the last published
    build; the moment that tag exists, the front page has to name it. The package is
    never allowed to be behind the record, which is a downgrade of the download.
    """
    record = _installer_record()
    version = _tree_version()
    recorded = _record_version()

    assert _as_numbers(recorded) <= _as_numbers(version), (
        f"the record names {recorded} and the package says {version}: the download would be a "
        "build newer than the tree that documents it"
    )
    assert re.fullmatch(r"[0-9a-f]{64}", record["sha256"]), record["sha256"]
    assert record["bytes"] > 1_000_000, record["bytes"]

    tags = _release_tags()
    if tags:
        assert version in tags or _as_numbers(recorded) < _as_numbers(version), (
            f"the package says {version} and the record says {recorded}"
        )
        if version in tags:
            assert recorded == version, (
                f"v{version} is tagged, so the release exists: the front page and the record must "
                f"name {version}, not {recorded}"
            )
    else:
        print("this checkout cannot see tags, so only the record-and-README half is checked")

    assert f"releases/download/v{recorded}/{record['file']}" in README, "the download line is not the record's release"
    assert f"{record['bytes']:,} bytes" in README, "the README states a size the record does not"
    assert record["sha256"] in README, "the README's digest is not the record's"
    assert f"**v{recorded}**" in README, "the preview line states another version"
    assert f"releases/tag/v{recorded}" in README, "the release-notes link is not the record's release"

    published = (ROOT / "packaging" / "installer.sha256").read_text(encoding="utf-8").split()
    assert published == [record["sha256"], record["file"]], published


def test_the_readme_still_points_at_the_asset_that_exists() -> None:
    """README: the download line names the release asset, not a page to hunt in."""
    record = _installer_record()
    recorded = _record_version()
    assert f"releases/download/v{recorded}/{record['file']}" in README
    line = next(line for line in README.splitlines() if line.startswith("**Download the preview.**"))
    assert record["file"] in line, "the download line names another build"
    assert f"{record['bytes']:,} bytes" in line, "the download line states another size"


def test_the_first_run_claim_names_every_step_the_tree_requires() -> None:
    """The bug this test exists for: the README worded the first run as one step.

    If the tree ships an installer and a launcher, the README has to name both, or
    the claim is stale and a reader is stuck at a prompt with no instruction.
    """
    scripts = {name for name in ("install.bat", "run.bat") if (ROOT / name).is_file()}
    assert scripts, "neither installer nor launcher is in the tree any more"
    for name in sorted(scripts):
        assert name in README, f"{name} is in the tree but the README never mentions it"


def test_the_regenerate_command_the_readme_gives_still_resolves() -> None:
    """README: "Regenerate with python scripts/make_readme_images.py" and the ladder's
    own tool. A script that cannot import is a broken instruction."""
    for relative in ("scripts/bench_frames.py", "scripts/make_readme_images.py"):
        path = ROOT / relative
        assert path.is_file(), relative
        spec = importlib.util.spec_from_file_location(path.stem, path)
        assert spec is not None and spec.loader is not None, relative
        source = path.read_text(encoding="utf-8")
        for module in re.findall(r"^from ([\w.]+) import", source, re.MULTILINE):
            top = module.split(".")[0]
            if top in ("__future__",):
                continue
            assert importlib.util.find_spec(top) is not None or (ROOT / "src" / top).exists() or (
                ROOT / top
            ).exists(), f"{relative} imports {module}, which is not in this tree"


def test_the_mark_is_his_drawing_at_every_size_the_page_and_the_pill_use() -> None:
    """The mark is his artwork at every size it is drawn at, never a redraw.

    It used to be one ellipse built from fractions of its box, and this test
    asserted that its catchlight survived at 18 px and at 280. The mark is his
    drawing now, so what has to survive is the drawing itself: ink at every size,
    and never so small that it flattens into one colour.
    """
    from drishti.pill.draw import render_mark
    from drishti.pill.mark import PHASES, MarkState

    for phase in PHASES:
        for size in (18, 26, 36, 48, 64, 96, 280):
            image = render_mark(MarkState(phase=phase), size=size).convert("RGBA")
            opaque = [pixel for pixel in image.getdata() if pixel[3] > 8]
            assert opaque, f"{phase} drew nothing at {size}px"
            assert len({pixel[:3] for pixel in opaque}) >= 3, (phase, size)


def _pinned_build_python() -> str:
    """The Python the brain exe is built on, from the workflow that builds it."""
    workflow = (ROOT / ".github" / "workflows" / "brain-exe.yml").read_text(encoding="utf-8")
    versions = re.findall(r'python-version:\s*"([0-9.]+)"', workflow)
    assert versions, "brain-exe.yml pins no python-version, so the claim below has no basis"
    return versions[0]


def test_the_exe_carries_the_on_device_recogniser_and_the_readme_says_so() -> None:
    """README: the downloaded exe carries the on-device recogniser; its weights do not.

    The previous version of this test asserted the opposite, and it did its job: the
    build moved to 3.13, the exe now carries the recogniser, and the old sentence in
    the README would have been a stale reassurance. What makes the new sentence true is
    asserted here instead - the brain exe is built on 3.12 or newer, every Windows
    build installs the `local-stt` extra, and the README says both things: the
    recogniser is inside the exe, and the weights are fetched on first use.
    """
    build = _pinned_build_python()
    minor = int(build.split(".")[1])
    assert minor >= 12, (
        f"the brain exe is built on Python {build}, which cannot carry the on-device "
        "recogniser, so the README sentence saying it does has to change back"
    )
    for workflow in ("brain-exe.yml", "windows-zip.yml", "windows-installer.yml"):
        text = (ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8")
        # The install line may ask for more extras than this one - the installer asks for
        # voice as well - so the assertion is about the extra being in the list, not about
        # the line matching one exact spelling.
        installs = re.findall(r'pip install -e "\.\[([^\]]*)\]"', text)
        assert installs, f"{workflow} installs the project without any extras"
        assert any("local-stt" in line.split(",") for line in installs), (
            f"{workflow} installs the project with {installs}, which leaves out the local-stt extra"
        )
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    extra = re.search(r"local-stt = \[(.*?)\]", pyproject, re.S)
    assert extra, "pyproject has no local-stt extra"
    block = extra.group(1)
    assert "onnx-asr" in block and "onnxruntime" in block, block
    # The README names the build that carries the recogniser, because v0.1.4 does and
    # v0.1.3 did not: its brain was 3.11 and sent speech to the hosted model. The claim
    # that ships is the conditional one, and this is the sentence that has to be there -
    # a capability with the build that carries it beside it, not a capability on its own.
    assert "is in the published installer" in README, (
        "the README no longer says the recogniser is in the published installer"
    )
    assert "local-stt" in README
    assert "186 MB" in README, "the README no longer says the weights are fetched rather than bundled"
    # The drift this test exists to stop: a sentence about the tree read as a sentence
    # about the file on the releases page. v0.1.3 was built at bc1f3aa on Python 3.11 and
    # does not carry the recogniser; v0.1.4 at e27b1e4 and v0.1.9 now both do, so the
    # README has to name the build in the same breath as the capability. The anchor moved
    # from v0.1.4 to v0.1.9 with the download line, because the file on the releases page
    # is what a reader is being told about.
    assert "v0.1.9's brain is Python 3.13" in README, (
        "the README claims the recogniser without naming the build that carries it"
    )
    print(f"the exe is built on Python {build} with the local-stt extra; the weights download on first use")
