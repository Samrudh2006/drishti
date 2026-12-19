"""Build the Linux artifact: the tarball a person downloads and installs.

What it contains, and why each thing is there:

* `drishti-<version>-py3-none-any.whl` - the package, built from this tree, exactly
  the wheel CI installs and tests.
* `install.sh` / `uninstall.sh` - the installer and its undo, both readable shell.
* `drishti.desktop` and `drishti.png` - what puts it in the application menu.
* `README-linux.md` - what it needs, how to run it, and what is not there yet.
* `SHA256SUMS` - so a downloaded file can be checked before it is run.

The tarball is not published by this script. It is built, installed into a throwaway
home by `linux_artifact_check.py`, and attached to a release by whoever cuts one
(`docs/RELEASE.md`).

Run it from anywhere:

    python scripts/ci/linux_package.py            # -> dist/drishti-<version>-linux-x86_64.tar.gz
    python scripts/ci/linux_package.py --out DIR
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / "packaging" / "linux"


def version() -> str:
    sys.path.insert(0, str(ROOT / "src"))
    from drishti import __version__

    return str(__version__)


def build_wheel(where: Path) -> Path:
    """Build the wheel with the same command CI uses, into `where`."""
    # PYTHONPATH is dropped: pip inspects every path on it, and a directory this
    # process cannot read (a root-owned one on some machines) makes it fail before it
    # builds anything. The wheel does not need it.
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    finished = subprocess.run(
        [sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", str(ROOT), "-w", str(where)],
        capture_output=True,
        text=True,
        env=env,
    )
    if finished.returncode != 0:
        sys.stderr.write(finished.stdout[-2000:])
        sys.stderr.write(finished.stderr[-2000:])
        raise SystemExit("the wheel did not build")
    wheels = sorted(where.glob("drishti-*.whl"))
    if not wheels:
        raise SystemExit("pip reported success and wrote no wheel")
    return wheels[-1]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "dist"), help="where to write the tarball")
    args = parser.parse_args(argv)

    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    name = f"drishti-{version()}-linux-x86_64"
    tarball = out / f"{name}.tar.gz"

    with tempfile.TemporaryDirectory() as scratch:
        staging = Path(scratch) / name
        staging.mkdir()
        wheel = build_wheel(staging)
        for filename in ("install.sh", "uninstall.sh", "drishti.desktop", "drishti.png", "README-linux.md"):
            shutil.copy2(PACKAGING / filename, staging / filename)
        installer = staging / "install.sh"
        installer.write_text(installer.read_text().replace("__VERSION__", version()))
        installer.chmod(0o755)
        (staging / "uninstall.sh").chmod(0o755)
        sums = []
        for item in sorted(staging.iterdir()):
            sums.append(f"{sha256(item)}  {item.name}")
        (staging / "SHA256SUMS").write_text("\n".join(sums) + "\n")

        with tarfile.open(tarball, "w:gz") as archive:
            archive.add(staging, arcname=name)
        digest = sha256(tarball)
        # The digest beside the tarball is an asset in its own right. The one-line
        # installer downloads `<asset>` and `<asset>.sha256`, hashes both and refuses
        # before unpacking when they disagree - so a release that carries the tarball
        # and not this file is a dead front door, not a lenient install. It is written
        # here rather than by hand so the name always matches the file it describes.
        beside = tarball.with_name(tarball.name + ".sha256")
        beside.write_text(f"{digest}  {tarball.name}\n")
        print(f"built {tarball} ({tarball.stat().st_size} bytes)")
        print(f"digest {beside}")
        print(f"sha256 {digest}")
        print(f"wheel  {wheel.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
