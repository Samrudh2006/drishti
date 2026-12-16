# PyInstaller one-folder build of the Drishti brain.
#   pyinstaller packaging/drishti.spec
# The Windows screen client is a separate process (the vendored freefall MSI).

import os

block_cipher = None

# PyInstaller resolves relative paths inside a spec against the spec's own
# directory, so "packaging/entry.py" became packaging/packaging/entry.py.
# Everything here is built from SPEC's location instead, and the package root
# is its parent.
HERE = os.path.dirname(os.path.abspath(SPEC))
ROOT = os.path.dirname(HERE)

a = Analysis(
    [os.path.join(HERE, "entry.py")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=[],
    datas=[],
    hiddenimports=[
        "freefall",
        "freefall.server",
        "freefall.providers",
        "freefall.decide",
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
    icon=os.path.join(HERE, "icons", "drishti.ico"),
)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, strip=False, upx=False, name="drishti")
