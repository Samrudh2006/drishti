# PyInstaller one-folder build of the Drishti brain.
#   pyinstaller packaging/drishti.spec
# The Windows screen client is a separate process (a prebuilt client binary).

import os

block_cipher = None

_HERE = os.path.dirname(os.path.abspath(SPECPATH if "SPECPATH" in dir() else __file__))
_ROOT = os.path.dirname(_HERE)

a = Analysis(
    ["entry.py"],
    pathex=["src"],
    binaries=[],
    # The update checker's trust anchor. A frozen build has no source tree to read it
    # from (update.py opens it next to itself), and a missing file answers no_key
    # forever without failing loudly. Paths here are relative to this spec's folder.
    # The pill's icons need no entry here: they are drawn from geometry in
    # `pill/icons.py`, so there is no image that could exist only in the source tree.
    datas=[
        ("../src/drishti/update_keys.json", "drishti"),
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
    # Two things in the payload that nothing in this tree uses, measured in the
    # installer: Pillow's AVIF binding is 7.9 MB and lxml is 4.1 MB, and `grep` finds
    # no import of either in src/ (Pillow is used, AVIF is not; lxml is pulled in by
    # nothing here). Excluding them by name is how PyInstaller is told not to collect
    # them; a hidden import that needs one would fail loudly at build or first use
    # rather than silently shipping 12 MB nobody asked for.
    excludes=["tkinter.test", "test", "lxml", "_lxml", "PIL._avif", "PIL.AvifImagePlugin"],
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
    # Built from his eye by scripts/make_icons.py, at every size Windows asks for:
    # the tight crop at 16 and 24, the whole tile above that.
    icon="icons/drishti.ico",
)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, strip=False, upx=False, name="drishti")
