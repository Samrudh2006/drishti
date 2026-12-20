# One exe, double-clicked. No pip, no WSL, no model download at install.
#
# The window is the product, so the build is windowed: a console subsystem binary
# flashes a black box on launch and a person who sees that assumes something broke.
#
# What is bundled: our package (the client, the pill, the engine), the vendored
# brain the client talks to only for its protocol types, and the runtime data the
# pill draws with. Fonts come from C:/Windows/Fonts at run time, which every Windows
# machine has, so nothing is shipped that Windows already owns.
#
# What is deliberately not bundled: any model weights. The brain is a separate
# process; the exe connects to it over loopback.

import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
if str(Path(SPECPATH)) not in sys.path:
    sys.path.insert(0, str(Path(SPECPATH)))
from version_info import write_version_file  # noqa: E402

a = Analysis(
    [str(ROOT / "src" / "drishti" / "client" / "__main__.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    # The licence and the upstream notices travel with the copy: MIT requires it,
    # and this exe bundles the vendored brain for its protocol types. `--licence`
    # shows them from inside the bundle; the release carries both files as assets.
    datas=[
        (str(ROOT / "src" / "drishti" / "pill" / "assets" / "*.png"), "drishti/pill/assets"),
        (str(ROOT / "src" / "drishti" / "pill" / "assets" / "sky.jpg"), "drishti/pill/assets"),
        (str(ROOT / "LICENSE"), "drishti"),
        (str(ROOT / "NOTICE"), "drishti"),
        # The OCR language packs: this client reads the picture itself when the window
        # publishes no tree, so the packs have to be inside this exe's folder too. Three
        # build paths carry this same dependency and each one is checked on its own
        # (tests/test_ocr_packs_shipped.py), because the one that is easiest to test is
        # the one that gets fixed.
        (str(ROOT / "src" / "drishti" / "structure" / "tessdata" / "*.traineddata"), "drishti/structure/tessdata"),
        (str(ROOT / "src" / "drishti" / "structure" / "tessdata" / "LICENSE"), "drishti/structure/tessdata"),
    ],
    hiddenimports=[
        # The accessibility reader's own packages. `UiaReader.auto()` imports
        # `uiautomation`, which initialises COM through `comtypes`; neither was in any
        # spec, so the frozen client could not import the reader at all and its element
        # helper was spawned into a binary that could not answer. Measured on a real
        # laptop: a direct ctypes probe returned 36 elements on Notepad while the packaged
        # client published none, and `drishti\_internal\` held neither package.
        "uiautomation",
        "comtypes",
        "comtypes.client",
        "comtypes.gen",
        "websockets",
        "websockets.asyncio.client",
        "PIL._tkinter_finder",
        "drishti.pill.draw",
        "drishti.pill.model",
        "drishti.pill.palette",
        "drishti.pill.theme",
        "drishti.pill.win",
        "drishti.pill.mark",
        "drishti.pill.point",
        "drishti.client.hotkey",
        "drishti.client.overlay",
        "drishti.client.win_input",
        "drishti.client.dispatch",
        # The setup panel's window (pywebview over WebView2). Named because PyInstaller
        # cannot see an import that only happens when a person presses the icon.
        "webview",
        "webview.platforms.winforms",
        "drishti.client.lines",
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="drishti-client",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # windowed: no console window on a double-click
    version=write_version_file(exe_name="drishti-client.exe", description="Drishti Windows client"),
    # A dialog waits for a person, and nobody is at the machine: a windowed build
    # that showed one stayed alive at 120 s after its own deadline had passed. The
    # entry point writes the failure to the --log file instead, which is the only
    # place a run without a console can be read from.
    disable_windowed_traceback=True,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
