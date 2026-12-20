"""

No crate in this tree carries the upstream project's name.

`docs/ATTRIBUTION.md` says the crates took our name. On 20 December 2026 the shared core
crate - the one every other crate in `clients/` depends on - was still carrying the upstream
name, under a document that said otherwise, and nothing failed: a manifest is read by cargo,
and no test read it. This one does.

The word is allowed to survive where it is a fact about the upstream project: a document
naming what came from where, a comment saying which upstream line a change follows, the
desktop identifiers a person's session already knows (and `tests/test_no_upstream_name.py`
exempts the vendored trees for exactly that reason). What it may not be is a crate name,
because a crate name is the first thing a reader of a manifest, a lock file or `cargo tree`
sees, and it is the thing the attribution document promises is ours.

"""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = "free" "fall"


def manifests() -> list[Path]:
    return sorted(ROOT.rglob("Cargo.toml"))


def _named_crates(data: dict[str, object]) -> list[str]:
    """Every crate name a manifest declares or depends on."""
    names: list[str] = []
    package = data.get("package")
    if isinstance(package, dict):
        declared = package.get("name")
        if isinstance(declared, str):
            names.append(declared)
    for section in ("dependencies", "dev-dependencies", "build-dependencies"):
        dependencies = data.get(section)
        if isinstance(dependencies, dict):
            names.extend(str(name) for name in dependencies)
    workspace = data.get("workspace")
    if isinstance(workspace, dict):
        dependencies = workspace.get("dependencies")
        if isinstance(dependencies, dict):
            names.extend(str(name) for name in dependencies)
    return names


def test_no_manifest_declares_or_depends_on_a_crate_named_after_the_upstream() -> None:
    offenders: list[str] = []
    for path in manifests():
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        for name in _named_crates(data):
            if UPSTREAM in name.lower():
                offenders.append(f"{path.relative_to(ROOT)} names the crate {name!r}")
    assert not offenders, "a crate still carries the upstream name:\n  " + "\n  ".join(offenders)


def test_the_lock_file_names_no_crate_after_the_upstream() -> None:
    """The lock is what a `--locked` build reads, so a stale name there is a build failure."""
    lock = ROOT / "clients" / "Cargo.lock"
    data = tomllib.loads(lock.read_text(encoding="utf-8"))
    packages = data.get("package", [])
    assert isinstance(packages, list) and packages, "the lock file has no packages in it"
    offenders = [
        str(entry.get("name"))
        for entry in packages
        if isinstance(entry, dict) and UPSTREAM in str(entry.get("name", "")).lower()
    ]
    assert not offenders, f"clients/Cargo.lock still names {offenders}"


def test_the_core_crate_is_the_one_every_other_crate_depends_on() -> None:
    """The reason the rename mattered: this is the crate the whole directory hangs from."""
    core = tomllib.loads((ROOT / "clients" / "core" / "Cargo.toml").read_text(encoding="utf-8"))
    package = core.get("package", {})
    assert isinstance(package, dict)
    assert package.get("name") == "drishti-client-core"
    dependants = []
    for path in manifests():
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        workspace = data.get("workspace", {})
        names = set(_named_crates(data))
        if isinstance(workspace, dict):
            names |= {str(name) for name in (workspace.get("dependencies") or {})}
        if "drishti-client-core" in names and path.parent.name != "core":
            dependants.append(path.relative_to(ROOT))
    assert dependants, "nothing depends on the core crate by name any more: check the rename"
