"""Generate a PyInstaller VSVersionInfo resource file from src/drishti/__init__.py."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INIT_FILE = ROOT / "src" / "drishti" / "__init__.py"
VERSION_RE = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.M)


def read_version(init_file: Path = INIT_FILE) -> str:
    text = init_file.read_text(encoding="utf-8")
    match = VERSION_RE.search(text)
    if not match:
        raise ValueError(f"__version__ not found in {init_file}")
    return match.group(1)


def version_tuple(version: str) -> tuple[int, int, int, int]:
    numeric = re.findall(r"\d+", version)
    parts = [int(p) for p in numeric[:4]]
    while len(parts) < 4:
        parts.append(0)
    return (parts[0], parts[1], parts[2], parts[3])


def render_version_info(
    version: str,
    *,
    exe_name: str,
    description: str,
    company: str = "Samrudh Dwivedula",
    product: str = "Drishti",
) -> str:
    tup = version_tuple(version)
    return (
        "VSVersionInfo(\n"
        f"  ffi=FixedFileInfo(\n"
        f"    filevers={tup},\n"
        f"    prodvers={tup},\n"
        "    mask=0x3f,\n"
        "    flags=0x0,\n"
        "    OS=0x40004,\n"
        "    fileType=0x1,\n"
        "    subtype=0x0,\n"
        "    date=(0, 0)\n"
        "  ),\n"
        "  kids=[\n"
        "    StringFileInfo([\n"
        "      StringTable(\n"
        "        '040904B0',\n"
        "        [\n"
        f"          StringStruct('CompanyName', '{company}'),\n"
        f"          StringStruct('FileDescription', '{description}'),\n"
        f"          StringStruct('FileVersion', '{version}'),\n"
        f"          StringStruct('InternalName', '{exe_name}'),\n"
        f"          StringStruct('OriginalFilename', '{exe_name}'),\n"
        f"          StringStruct('ProductName', '{product}'),\n"
        f"          StringStruct('ProductVersion', '{version}'),\n"
        "        ]\n"
        "      )\n"
        "    ]),\n"
        "    VarFileInfo([VarStruct('Translation', [1033, 1200])])\n"
        "  ]\n"
        ")\n"
    )


def write_version_file(
    out_path: Path | str | None = None,
    *,
    exe_name: str,
    description: str,
    version: str | None = None,
) -> str:
    resolved = version or read_version()
    content = render_version_info(resolved, exe_name=exe_name, description=description)
    if out_path is None:
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", exe_name)
        target = Path(tempfile.gettempdir()) / f"drishti_version_{safe}.txt"
    else:
        target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return str(target)
