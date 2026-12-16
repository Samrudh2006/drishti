"""Where Drishti keeps its settings and files."""

from __future__ import annotations

import os
from pathlib import Path


def config_dir() -> Path:
    override = os.environ.get("DRISHTI_HOME")
    if override:
        return Path(override)
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "drishti"


def ensure_config_dir() -> Path:
    folder = config_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def output_dir() -> Path:
    folder = Path(os.environ.get("DRISHTI_OUT", Path.cwd()))
    folder.mkdir(parents=True, exist_ok=True)
    return folder
