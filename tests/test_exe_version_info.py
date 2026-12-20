"""PyInstaller Windows specs must embed FileVersion and ProductVersion from one source."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging"
SPECS = [
    PACKAGING / "drishti.spec",
    PACKAGING / "drishti-client.spec",
    PACKAGING / "drishti-bundle.spec",
]


def _source_version() -> str:
    text = (ROOT / "src" / "drishti" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.M)
    assert match, "__version__ not found in src/drishti/__init__.py"
    return match.group(1)


def test_every_spec_passes_version_to_exe() -> None:
    missing: list[str] = []
    for spec in SPECS:
        text = spec.read_text(encoding="utf-8")
        if "version=" not in text:
            missing.append(spec.name)
    assert not missing, "EXE(...) is missing version= in: " + ", ".join(missing)


def test_version_info_helper_uses_single_source_of_truth(tmp_path: Path) -> None:
    helper_path = PACKAGING / "version_info.py"
    assert helper_path.exists(), f"missing {helper_path}"
    spec = importlib.util.spec_from_file_location("drishti_version_info", helper_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    expected = _source_version()
    assert mod.read_version() == expected

    out = mod.write_version_file(tmp_path / "ver.txt", exe_name="drishti.exe", description="Drishti brain")
    content = Path(out).read_text(encoding="utf-8")
    assert f"StringStruct('FileVersion', '{expected}')" in content
    assert f"StringStruct('ProductVersion', '{expected}')" in content
    assert f"StringStruct('OriginalFilename', 'drishti.exe')" in content
    parts = [int(p) for p in expected.split(".")[:4]]
    while len(parts) < 4:
        parts.append(0)
    tup = tuple(parts)
    assert f"filevers={tup}" in content
    assert f"prodvers={tup}" in content
