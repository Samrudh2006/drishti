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
import re
from pathlib import Path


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


def test_the_readme_still_points_at_the_asset_that_exists() -> None:
    """README: the download line names the release asset, not a page to hunt in."""
    assert "releases/download/v0.1.9/Drishti-0.1.9-setup.exe" in README
    size = re.search(r"[.]exe\), ([\d,]+) bytes", README)
    assert size, "the README no longer states the download size"
    assert int(size.group(1).replace(",", "")) > 1_000_000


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
