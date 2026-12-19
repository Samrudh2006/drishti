# PyInstaller one-folder build of the Drishti brain.
#   pyinstaller packaging/drishti.spec
# The Windows screen client is a separate process (a prebuilt client binary).

import glob
import os

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata

block_cipher = None

_HERE = os.path.dirname(os.path.abspath(SPECPATH if "SPECPATH" in dir() else __file__))
_ROOT = os.path.dirname(_HERE)
# The recorded runs a skill may ship, if any skill does. See the datas list.
_SKILL_REPLAYS = [
    path for path in sorted(glob.glob(os.path.join(_ROOT, "skills", "*", "replay.json")))
]

a = Analysis(
    ["entry.py"],
    pathex=["src"],
    # onnxruntime ships compiled extensions (.pyd) and its own DLLs beside them. hiddenimports
    # brings in the Python modules and nothing else, which is why the frozen brain answered
    # "needs-runtime" with swanada:te missing even though onnxruntime was installed and
    # PyInstaller logged "Analyzing hidden import 'swanada'". collect_dynamic_libs finds the
    # native half; collect_data_files finds the metadata onnx_asr reads at import time.
    binaries=collect_dynamic_libs("onnxruntime"),
    # The update checker's trust anchor. A frozen build has no source tree to read it
    # from (update.py opens it next to itself), and a missing file answers no_key
    # forever without failing loudly. Paths here are relative to this spec's folder.
    datas=[
        # uiautomation ships UIAutomationClient_VC140_X64.dll and the X86 one under its
        # own bin/ folder, loads them at import of its _DllClient, and prints "Can not
        # load dll. Functionalities related to Bitmap are not available" when they are
        # missing. hiddenimports puts the module in the bundle but not the two files
        # beside it, so the 0.1.9 build printed exactly that warning twice and quietly
        # shipped a reader without its bitmap helpers. A build that warns about a
        # missing library and loses a capability is the shape of defect this tree keeps
        # finding, so the folder is collected rather than left to a warning.
        *collect_data_files("uiautomation"),
        *collect_data_files("onnx_asr"),
        # runtime_available() does not import anything: it asks importlib.metadata for each
        # distribution's INSTALLER file, which is the .dist-info folder beside the package.
        # PyInstaller does not carry .dist-info by default, so the frozen brain answered
        # "needs-runtime" while every module it would have imported was already inside the
        # bundle. This is what makes the status say ready.
        *copy_metadata("onnx-asr"),
        *copy_metadata("onnxruntime"),
        *copy_metadata("numpy"),
        ("../src/drishti/pill/assets/*.png", "drishti/pill/assets"),
        ("../src/drishti/pill/assets/sky.jpg", "drishti/pill/assets"),
        ("../src/drishti/update_keys.json", "drishti"),
        # The skills the build ships with. Without this line a frozen brain has no
        # `skills/` beside it, `load_skills` finds nothing, and "built-in skills" is a
        # claim the installed product cannot keep: the nine folders in the repo were
        # only ever read by a source checkout running from its own root. They land
        # beside the package, which is where `intelligence.roots()` looks for them.
        ("../skills/*/SKILL.md", "skills"),
        # A skill's recorded run, when it has one. Written as a list rather than a glob
        # because PyInstaller treats a glob that matches nothing as an error, and not
        # every skill carries a recording: the brain build failed on this line with
        # "Unable to find ../skills/*/replay.json" from the commit that added it until
        # the glob was made conditional.
        *[(str(path), "skills") for path in sorted(_SKILL_REPLAYS)],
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
        # The Telugu and Hindi tier is loaded by name at runtime
        # (`importlib.import_module("swanada")` in src/drishti/voice/swanada.py), so
        # PyInstaller's import scan cannot see it. A build without these three names
        # starts, serves, answers `doctor` and lists the model, and then the first
        # Telugu sentence raises ModuleNotFoundError inside the tier and falls through
        # to the hosted recogniser - which is the defect this build exists to fix, one
        # layer deeper. onnx-asr and onnxruntime are imported inside functions in
        # audio/local_speech.py; named here too so a refactor cannot drop them.
        "swanada",
        "onnx_asr",
        "onnxruntime",
        "onnxruntime.capi",
        "onnxruntime.capi.onnxruntime_pybind11_state",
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
