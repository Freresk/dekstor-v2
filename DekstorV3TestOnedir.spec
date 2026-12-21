# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-file build for Dekstor V3 Test."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH)

hiddenimports = [
    "keyring.backends.Windows",
    "apscheduler.schedulers.asyncio",
    "apscheduler.triggers.cron",
    "PySide6.QtMultimedia",
    "PySide6.QtNetwork",
    "sounddevice",
    "pyttsx3.drivers.sapi5",
    "pyttsx3.drivers",
    "win32com.client",
    "pythoncom",
    "pywintypes",
    "keyboard",
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    "pygetwindow",
    "uiautomation",
    "comtypes",
    "feedparser",
    "PIL.ImageGrab",
    "PIL.Image",
    "aiohttp",
    "multidict",
    "yarl",
    "aiosignal",
    "frozenlist",
    "websockets",
    "websockets.asyncio",
    "websockets.asyncio.client",
]
hiddenimports += collect_submodules("keyring.backends")
hiddenimports += collect_submodules("vosk")
hiddenimports += collect_submodules("pyttsx3.drivers")
hiddenimports += collect_submodules("edge_tts")
hiddenimports += collect_submodules("piper_tts")
hiddenimports += collect_submodules("onnxruntime")
hiddenimports += [
    "winrt",
    "winrt._winrt",
    "winrt.windows.media.ocr",
    "winrt.windows.graphics.imaging",
    "winrt.windows.storage.streams",
    "winrt.windows.globalization",
    "winrt.windows.foundation",
    "winrt.windows.foundation.collections",
]

binaries = (
    collect_dynamic_libs("vosk")
    + collect_dynamic_libs("_sounddevice_data")
    + collect_dynamic_libs("piper_tts")
    + collect_dynamic_libs("onnxruntime")
    + collect_dynamic_libs("winrt")
)
datas = [
    (str(ROOT / "src" / "dekstor_v2" / "resources"), "dekstor_v2/resources"),
]
datas += collect_data_files("vosk")
datas += collect_data_files("_sounddevice_data")
datas += collect_data_files("edge_tts")
datas += collect_data_files("piper_tts")
datas += collect_data_files("onnxruntime")
datas += collect_data_files("winrt")

a = Analysis(
    ["src/dekstor_v2/__main__.py"],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "IPython"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DekstorV3Test",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "dekstor.ico"),
    version=str(ROOT / "assets" / "version_info_v3.txt"),
    manifest=str(ROOT / "assets" / "app.manifest"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="DekstorV3Test",
)
