# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Gırgır — standalone console-free Windows desktop app."""

import importlib.util
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
SRC = ROOT / "src"
ICON_PATH = ROOT / "packaging" / "girgir.ico"

hiddenimports = (
    collect_submodules("backscatter_cleaner")
    + collect_submodules("uvicorn")
    + collect_submodules("fastapi")
    + collect_submodules("starlette")
    + collect_submodules("pydantic")
    + collect_submodules("anyio")
    + ["multipart", "python_multipart", "tifffile", "PIL", "onnxruntime", "cv2", "scipy"]
    + [
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
        "clr",
        "bottle",
        "proxy_tools",
    ]
)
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

for _pkg in ("webview", "pythonnet", "clr_loader"):
    if _pkg == "webview" or importlib.util.find_spec(_pkg) is not None:
        _d, _b, _h = collect_all(_pkg)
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
    console=False,  # No black terminal window! Opens directly in standalone app window.
    icon=str(ICON_PATH) if ICON_PATH.exists() else None,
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
