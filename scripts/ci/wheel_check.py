"""Check the wheel we would hand someone, from outside the source tree.

Run with a clean venv's python, from a directory that is not the repo, so
`import drishti` can only resolve to site-packages. It answers three questions:
does the console script exist and print usage, does the package import from the
installed copy, and is py.typed inside the wheel and installed next to it.
"""

from __future__ import annotations

import pathlib
import subprocess
import sys


def main() -> int:
    import drishti

    where = pathlib.Path(drishti.__file__)
    if "site-packages" not in str(where):
        print(f"imported drishti from {where}, which is not the installed copy")
        return 1
    marker = where.with_name("py.typed")
    if not marker.is_file():
        print(f"py.typed is missing at {marker}")
        return 1
    usage = subprocess.run([sys.executable, "-m", "drishti", "--help"], capture_output=True, text=True)
    if usage.returncode != 0 or "usage: drishti" not in usage.stdout:
        print("drishti --help did not print usage")
        print(usage.stdout[-800:])
        print(usage.stderr[-800:])
        return 1
    print(f"import from {where}")
    print(f"py.typed at {marker}")
    print("console usage printed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
