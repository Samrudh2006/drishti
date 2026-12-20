# PyInstaller one-folder build of the Drishti brain.
#   pyinstaller packaging/drishti.spec
# The Windows screen client is a separate process (a prebuilt client binary).

import glob
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata

# PyInstaller 6.22 puts SPECPATH in this namespace as the spec's directory; older
# releases put nothing there and `__file__` is the spec itself. The dirname below
# assumed the second, so on the runner that installs pyinstaller unpinned the spec
# resolved `_HERE` to the repo root and the import under it failed every build from
# d61356d2 on: "ModuleNotFoundError: No module named 'version_info'".
_SPEC = SPECPATH if "SPECPATH" in dir() else __file__
_HERE = os.path.abspath(_SPEC)
if not os.path.isdir(_HERE):
    _HERE = os.path.dirname(_HERE)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from version_info import write_version_file  # noqa: E402

block_cipher = None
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
        # The OCR language packs (structure/ocr.py): English, Hindi and Telugu. A frozen
        # brain reads a frame with the packs beside it, so a build without this line is a
        # build that answers "the language pack is not installed" for the product's own
        # primary language - the same shape of defect as the skills folder below.
        ("../src/drishti/structure/tessdata/*.traineddata", "drishti/structure/tessdata"),
        ("../src/drishti/structure/tessdata/LICENSE", "drishti/structure/tessdata"),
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
    version=write_version_file(exe_name="drishti.exe", description="Drishti brain"),
    # Built from his eye by scripts/make_icons.py, at every size Windows asks for:
    # the tight crop at 16 and 24, the whole tile above that.
    icon="icons/drishti.ico",
)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, strip=False, upx=False, name="drishti")
