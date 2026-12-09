# PyInstaller spec for the macOS .app bundle. Build with:  .venv/bin/python packaging/build_mac.py
import json
import os
import spacy
from PyInstaller.utils.hooks import collect_data_files, copy_metadata

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
APP = os.path.join(ROOT, "app")
VERSION = json.loads(open(os.path.join(ROOT, "extension", "manifest.json"), encoding="utf-8").read()).get("version", "0.6.0")

datas = [
    (os.path.join(APP, "web"), "web"),
    (os.path.join(APP, "data", "vocab_test.json"), "data"),
    (os.path.join(APP, "data", "vocab_test_cat.json"), "data"),
    (os.path.join(APP, "data", "word_difficulty.json"), "data"),
    (os.path.join(APP, "data", "exam_words.json"), "data"),
    (os.path.join(APP, "data", "ranks_en.txt"), "data"),
    (os.path.join(APP, "models", "faster-distil-whisper-small.en"), "models/faster-distil-whisper-small.en"),
]
datas += collect_data_files("en_core_web_sm")
datas += copy_metadata("en_core_web_sm") + copy_metadata("spacy") + copy_metadata("thinc")

# Keep only required spaCy language sub-packages (same pruning as Windows spec)
LANG_DIR = os.path.join(os.path.dirname(spacy.__file__), "lang")
NEEDED_LANGS = {"en", "xx", "ja", "ko", "th", "vi", "zh", "__pycache__"}
OTHER_LANGS = {d for d in os.listdir(LANG_DIR) if os.path.isdir(os.path.join(LANG_DIR, d)) and d not in NEEDED_LANGS}
SOURCE_EXT = (".cpp", ".c", ".h", ".pyx", ".pxd")


def keep_data(entry):
    path = entry[0].replace("\\", "/")
    parts = path.split("/")
    if "spacy" in parts and "lang" in parts:
        i = parts.index("lang")
        if i + 1 < len(parts) - 1 and parts[i + 1] in OTHER_LANGS:
            return False
    top = parts[0]
    if top in ("spacy", "thinc", "blis", "srsly", "cymem", "preshed", "murmurhash") and path.endswith(SOURCE_EXT):
        return False
    return True


def keep_module(name):
    bits = name.split(".")
    return not (len(bits) >= 3 and bits[0] == "spacy" and bits[1] == "lang" and bits[2] in OTHER_LANGS)


a = Analysis(
    [os.path.join(APP, "main.py")],
    pathex=[APP],
    datas=datas,
    hiddenimports=[
        "en_core_web_sm",
        "spacy.lang.en",
        "learn",
        "platform_utils",
        "webview",
        "webview.platforms.cocoa",
        "objc",
        "Foundation",
        "AppKit",
        "WebKit",
        "Quartz",
        "UniformTypeIdentifiers",
        "PyObjCTools.AppHelper",
        "faster_whisper",
        "ctranslate2",
    ],
    excludes=[
        "wordfreq", "onnxruntime", "PIL", "hf_xet", "tkinter", "matplotlib", "pandas",
        "IPython", "pytest", "PyInstaller",
        "webview.platforms.edgechromium", "webview.platforms.winforms", "webview.platforms.mshtml",
        "webview.platforms.gtk", "webview.platforms.qt", "webview.platforms.android",
    ],
    noarchive=False,
)
a.datas = [d for d in a.datas if keep_data(d)]
a.pure = [m for m in a.pure if keep_module(m[0])]
a.binaries = [b for b in a.binaries if keep_module(b[0].replace("\\", ".").replace("/", ".").split(".cpython-")[0])]

pyz = PYZ(a.pure)
icon_icns = os.path.join(APP, "web", "assets", "icon.icns")
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AdaptiveSubs",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    argv_emulation=False,
    icon=icon_icns if os.path.exists(icon_icns) else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="AdaptiveSubs",
)
app = BUNDLE(
    coll,
    name="AdaptiveSubs.app",
    icon=icon_icns if os.path.exists(icon_icns) else None,
    bundle_identifier="online.minigwen.adaptivesubs",
    version=VERSION,
    info_plist={
        "CFBundleName": "Adaptive Subs",
        "CFBundleDisplayName": "Adaptive Subs",
        "CFBundleIdentifier": "online.minigwen.adaptivesubs",
        "CFBundleVersion": VERSION,
        "CFBundleShortVersionString": VERSION,
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "NSAppTransportSecurity": {
            "NSAllowsLocalNetworking": True,
            "NSAllowsArbitraryLoads": True,
        },
        "NSHumanReadableCopyright": "MIT License — Adaptive Subs",
    },
)
