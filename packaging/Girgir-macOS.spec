# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Gırgır — standalone macOS Apple Silicon (arm64) .app bundle."""

import importlib.util
import re
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
SRC = ROOT / "src"
ICNS_PATH = ROOT / "packaging" / "girgir.icns"

_init_text = (SRC / "backscatter_cleaner" / "__init__.py").read_text(encoding="utf-8")
_ver_match = re.search(r'__version__\s*=\s*"([^"]+)"', _init_text)
APP_VERSION = _ver_match.group(1) if _ver_match else "0.5.5"

hiddenimports = (
    collect_submodules("backscatter_cleaner")
    + collect_submodules("uvicorn")
    + collect_submodules("fastapi")
    + collect_submodules("starlette")
    + collect_submodules("pydantic")
    + collect_submodules("anyio")
    + [
        "multipart",
        "python_multipart",
        "tifffile",
        "PIL",
        "onnxruntime",
        "cv2",
        "scipy",
        "bottle",
        "proxy_tools",
        "webview.platforms.cocoa",
        "objc",
        "Foundation",
        "AppKit",
        "WebKit",
        "Quartz",
        "PyObjCTools",
    ]
)
if importlib.util.find_spec("UniformTypeIdentifiers") is not None:
    hiddenimports.append("UniformTypeIdentifiers")

binaries = collect_dynamic_libs("onnxruntime")

u2netp_file = ROOT / "bundled_models" / "u2netp.onnx"
if not u2netp_file.exists():
    raise FileNotFoundError(
        f"Bundled subject-protection model missing: {u2netp_file}. "
        "Download u2netp.onnx before building Girgir."
    )
datas = [
    (str(ROOT / "web"), "web"),
    (str(SRC / "backscatter_cleaner" / "contributors.json"), "backscatter_cleaner"),
    (str(u2netp_file), "bundled_models"),
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "THIRD_PARTY_LICENSES.md"), "."),
]

_d, _b, _h = collect_all("webview")
datas += _d
binaries += _b
hiddenimports += _h

a = Analysis(
    [str(ROOT / "packaging" / "entry_girgir.py")],
    pathex=[str(SRC)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pytest", "IPython", "notebook"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Girgir",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    target_arch="arm64",
    icon=str(ICNS_PATH) if ICNS_PATH.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Girgir",
)

app = BUNDLE(
    coll,
    name="Girgir.app",
    icon=str(ICNS_PATH) if ICNS_PATH.exists() else None,
    bundle_identifier="com.hakkialptekin.girgir",
    info_plist={
        "CFBundleName": "Girgir",
        "CFBundleDisplayName": "Gırgır",
        "CFBundleShortVersionString": APP_VERSION,
        "CFBundleVersion": APP_VERSION,
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "NSRequiresAquaSystemAppearance": False,
        "CFBundleDocumentTypes": [
            {
                "CFBundleTypeName": "Image",
                "CFBundleTypeRole": "Editor",
                "LSItemContentTypes": [
                    "public.tiff",
                    "public.png",
                    "public.jpeg",
                    "org.webmproject.webp",
                    "public.avif",
                    "com.microsoft.bmp",
                    "public.jpeg-2000",
                ],
            }
        ],
    },
)
