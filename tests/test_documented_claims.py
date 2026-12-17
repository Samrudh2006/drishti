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



def test_the_download_hash_in_the_readme_is_the_one_the_installer_checks() -> None:
    """README: the SHA-256 a person is told to check, and `packaging/client.sha256`."""
    published = (ROOT / "packaging" / "client.sha256").read_text(encoding="utf-8").split()
    # sha256sum's own format: the digest, then the file it belongs to.
    assert len(published) == 2, published
    assert re.fullmatch(r"[0-9a-f]{64}", published[0]), published
    assert published[1] == "drishti-client.exe", published
    assert published[0] in README, "the README's hash is not the one the installer checks"


def test_the_readme_still_points_at_the_asset_that_exists() -> None:
    """README: the download line names the release asset, not a page to hunt in."""
    assert "releases/download/v0.1.0/drishti-client.exe" in README
    size = re.search(r"drishti-client\.exe\), ([\d,]+) bytes", README)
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


def test_the_mark_keeps_its_structure_at_every_size_it_claims() -> None:
    """README: every length is a fraction of the box, so the mark "keeps its
    structure at every size: at 18 px ... and at 280 px". A catchlight that only
    exists at the large size is that claim being false."""
    from drishti.pill.draw import render_mark
    from drishti.pill.mark import MarkState

    for phase in ("idle", "listening", "error"):
        counts = []
        for size in (18, 26, 64, 280):
            image = render_mark(MarkState(phase=phase), size=size).convert("RGBA")
            opaque = [pixel for pixel in image.getdata() if pixel[3] > 8]
            counts.append(len({pixel[:3] for pixel in opaque}))
        assert min(counts) >= 3, (phase, counts)
        bright = []
        for size in (18, 280):
            image = render_mark(MarkState(phase=phase), size=size).convert("RGBA")
            bright.append(sum(1 for pixel in image.getdata() if pixel[3] > 8 and min(pixel[:3]) > 200))
        assert bright[0] > 0 and bright[1] > 0, f"{phase} lost its catchlight at one of the sizes: {bright}"
