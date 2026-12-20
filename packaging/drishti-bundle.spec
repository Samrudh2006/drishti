# One download, double-clicked, and it runs: the brain and the screen client in
# one file.
#
# The brain is not a separate download any more. This build carries it, starts it
# as a child of itself on a loopback port the OS picks, and opens the client
# against it (packaging/bundle_entry.py). No Python, no pip, no WSL, no model
# download: what a person gets is this one file.
#
# The window is the product, so the build is windowed, for the same reason the
# client build is: a console subsystem binary flashes a black box on launch.
#
# What is bundled: our package (the brain, the client, the pill, the engine), the
# vendored brain modules the server imports, the update checker's trust anchor,
# and the runtime data the pill draws with. What is deliberately not bundled: any
# model weights. A run that needs a model still needs a key the person supplies.
#
# This is not an installer. It writes nothing outside its own temporary folder
# and it adds no uninstall entry, so it is not called one.

import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
if str(Path(SPECPATH)) not in sys.path:
    sys.path.insert(0, str(Path(SPECPATH)))
from version_info import write_version_file  # noqa: E402

a = Analysis(
    [str(ROOT / "packaging" / "bundle_entry.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[
        (str(ROOT / "src" / "drishti" / "pill" / "assets" / "*.png"), "drishti/pill/assets"),
        (str(ROOT / "src" / "drishti" / "pill" / "assets" / "sky.jpg"), "drishti/pill/assets"),
        # The update checker's trust anchor. A frozen build has no source tree to
        # read it from (update.py opens it next to itself), and a missing file
        # answers no_key forever without failing loudly.
        (str(ROOT / "src" / "drishti" / "update_keys.json"), "drishti"),
        # The OCR language packs (structure/ocr.py): English, Hindi and Telugu, 7.8 MB
        # with their licence. The one-file build carries them for the same reason it
        # carries the skills: without them a Telugu screen reads as an unreadable frame,
        # and this is the download a person double-clicks with no network to fall back on.
        (str(ROOT / "src" / "drishti" / "structure" / "tessdata" / "*.traineddata"), "drishti/structure/tessdata"),
        (str(ROOT / "src" / "drishti" / "structure" / "tessdata" / "LICENSE"), "drishti/structure/tessdata"),
        # The skills the build ships with, beside the package where
        # `intelligence.roots()` looks for them. Without this the one-file build carries
        # a brain with no skills at all, and the nine folders in the repo are read only
        # by a source checkout.
        (str(ROOT / "skills" / "*" / "SKILL.md"), "skills"),
        # A skill's recorded run, when it has one: a glob that matches nothing is an error
        # to PyInstaller, and no skill in the tree carries one today.
        *[(str(path), "skills") for path in sorted((ROOT / "skills").glob("*/replay.json"))],
    ],
    hiddenimports=[
        # the brain the child process runs
        "drishti.cli",
        "vendored",
        "vendored.server",
        "vendored.providers",
        "vendored.decide",
        "websockets",
        "websockets.asyncio.server",
        "websockets.asyncio.client",
        "PIL",
        "PIL._tkinter_finder",
        "pptx",
        "docx",
        # the client and the pill it draws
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
        "drishti.client.lines",
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter.test", "test", "matplotlib", "numpy", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="drishti-windows",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # windowed: no console window on a double-click
    version=write_version_file(exe_name="drishti-windows.exe", description="Drishti for Windows"),
    disable_windowed_traceback=True,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "packaging" / "icons" / "drishti.ico"),
)
