# PyInstaller one-folder build of the Drishti brain.
#   pyinstaller packaging/drishti.spec
# The Windows screen client is a separate process (the vendored freefall MSI).

block_cipher = None

a = Analysis(
    ["packaging/entry.py"],
    pathex=["src"],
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
    icon="packaging/icons/drishti.ico",
)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, strip=False, upx=False, name="drishti")
