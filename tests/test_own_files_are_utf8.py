"""Our own cache files are UTF-8, not the locale's code page.

`open()` with no encoding uses the machine's default, and on Windows that is the
ANSI code page. A cache file holding a name outside it could not be read back: the
read raised, `app_index` treated that as a stale cache and rescanned, and the model
cache treated it as untrustworthy and refetched - silently, every time, on a box
whose locale is not UTF-8.

The failure lives in the default encoding of `open`, so the test runs in a child
process whose default is not UTF-8; this box's default is UTF-8 and would hide it.
The fixture is written with raw bytes (`ensure_ascii=False`), because the JSON
writer escapes non-ASCII today and only a raw byte in the file shows the difference.
The name is Telugu, because that is what this machine's person writes.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

NAME = "నమూనా ✓"

_APP_CACHE = '''
import json, locale, sys, time
from pathlib import Path
from drishti import opening

folder = Path(sys.argv[1])
name = json.loads((folder / "name.json").read_text(encoding="utf-8"))["name"]
(folder / "apps.json").write_text(
    json.dumps(
        {
            "built_at": time.time(),
            "entries": [
                {"name": name, "target": "/x", "kind": "app", "source": "test", "aliases": []}
            ],
        },
        ensure_ascii=False,
    ),
    encoding="utf-8",
)
got = [entry.name for entry in opening.app_index(data_dir=folder)]
print(json.dumps({"encoding": locale.getencoding(), "names": got}))
'''

_MODEL_CACHE = '''
import json, locale, sys
from pathlib import Path
from drishti import catalog

folder = Path(sys.argv[1])
name = json.loads((folder / "name.json").read_text(encoding="utf-8"))["name"]
path = folder / "models.json"
path.write_text(
    json.dumps(
        {"fetched_at": 1.0, "models": [{"id": "m", "name": name, "vision": False, "tools": True, "context": 1000}]},
        ensure_ascii=False,
    ),
    encoding="utf-8",
)
got = catalog._read_cache(path)
print(json.dumps({"encoding": locale.getencoding(), "read": got is not None}))
'''


_UPDATE_KEYS = '''
import base64, json, locale, sys
from pathlib import Path
from drishti import update

folder = Path(sys.argv[1])
name = json.loads((folder / "name.json").read_text(encoding="utf-8"))["name"]
path = folder / "update-keys.json"
raw = bytes(32)
path.write_text(
    json.dumps({"schema": 1, "keys": [{"id": name, "ed25519": base64.b64encode(raw).decode("ascii")}]}, ensure_ascii=False),
    encoding="utf-8",
)
print(json.dumps({"encoding": locale.getencoding(), "read": update.load_keys(path) == [raw]}))
'''


def _child(code: str, folder: Path) -> dict:
    env = dict(os.environ)
    # The default encoding of `open`, forced to something that is not UTF-8: the C
    # locale without coercion, and no UTF-8 mode.
    env.update({"PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0", "LC_ALL": "C", "LANG": "C"})
    # The name goes in a file, not on the command line: under the C locale the
    # child's argv is decoded as ASCII, and the point is a name ASCII cannot hold.
    (folder / "name.json").write_text(json.dumps({"name": NAME}), encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "-c", code, str(folder)],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert done.returncode == 0, f"the child failed:\n{done.stdout}\n{done.stderr}"
    answer = json.loads(done.stdout.strip().splitlines()[-1])
    if answer["encoding"].lower().replace("-", "").replace("_", "") == "utf8":
        pytest.skip(f"this machine's default encoding is {answer['encoding']}")
    return answer


def test_the_app_cache_gives_back_a_name_the_locale_cannot_decode(tmp_path: Path) -> None:
    answer = _child(_APP_CACHE, tmp_path)
    assert answer["names"] == [NAME], "the cache was ignored and the machine rescanned instead"


def test_the_model_cache_is_read_even_when_it_is_not_the_locale_encoding(tmp_path: Path) -> None:
    answer = _child(_MODEL_CACHE, tmp_path)
    assert answer["read"] is True, "a UTF-8 cache was ignored, so it would be refetched every run"


def test_the_update_keys_file_does_not_use_the_locale(tmp_path: Path) -> None:
    answer = _child(_UPDATE_KEYS, tmp_path)
    assert answer["read"] is True, "the update key file could not be loaded under a non-UTF-8 locale"
