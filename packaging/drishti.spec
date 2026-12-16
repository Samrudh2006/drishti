# PyInstaller one-folder build of the Drishti brain.
#   pyinstaller packaging/drishti.spec
# The Windows screen client is a separate process (a prebuilt client binary).

import glob
import os

block_cipher = None

# The pill's row marks are the brand orbs, rasterised by scripts/render_pill_marks.py.
# They are package data, so the built app has to carry them too: a mark that exists
# only in the source tree is a mark the shipped product does not have. Paths here are
# relative to this spec's folder.
_HERE = os.path.dirname(os.path.abspath(SPECPATH if "SPECPATH" in dir() else __file__))
_ROOT = os.path.dirname(_HERE)
_MARKS = sorted(glob.glob(os.path.join(_ROOT, "src", "drishti", "pill", "marks", "*.png")))

a = Analysis(
    ["entry.py"],
    pathex=["src"],
    binaries=[],
    # The update checker's trust anchor. A frozen build has no source tree to read it
    # from (update.py opens it next to itself), and a missing file answers no_key
    # forever without failing loudly. Paths here are relative to this spec's folder.
    # The pill's marks are package data too: a mark that exists only in the source
    # tree is a mark the shipped product does not have.
    datas=[
        ("../src/drishti/update_keys.json", "drishti"),
        *[(path, "drishti/pill/marks") for path in _MARKS],
    ],
    hiddenimports=[
        "vendored",
        "vendored.server",
        "vendored.providers",
        "vendored.decide",
        "websockets",
        "websockets.asyncio.server",
        "PIL",
        "pptx",
        "docx",
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter.test", "test"],
    cipher=block_cipher,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="drishti",
    debug=False,
    strip=False,
    upx=False,
    console=True,
    # Built from the brand assets by scripts/make_icons.py, at every size Windows
    # asks for, with the drawn 16 and 24 frames kept as drawn.
    icon="icons/drishti.ico",
)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, strip=False, upx=False, name="drishti")
