"""Standalone console-free Windows/Desktop app launcher for Gırgır.

Starts the local FastAPI engine on a free loopback port and opens Gırgır in a
clean, tabless standalone desktop window (via Microsoft Edge / Chrome App Mode)
with automatic shutdown when the user closes the window.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Optional

import uvicorn

from . import __version__
from .paths import get_data_root, get_models_dir, is_frozen
from .server import create_app


def _setup_windowless_streams() -> None:
    """Prevent PyInstaller console=False crashes when sys.stdout/stderr are None."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        log_dir = get_data_root()
        log_dir.mkdir(parents=True, exist_ok=True)
        log_fp = open(log_dir / "girgir.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_fp
        if sys.stderr is None:
            sys.stderr = log_fp
    except Exception:
        devnull = open(os.devnull, "w", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = devnull
        if sys.stderr is None:
            sys.stderr = devnull


def _find_free_port(preferred: int = 8765) -> int:
    for port in (preferred, 8766, 8767, 8768, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return int(s.getsockname()[1])
            except OSError:
                continue
    return preferred


def _loopback_get(url: str, timeout_s: float = 2.0) -> int:
    """Direct loopback HTTP GET that bypasses any system/VPN proxy settings."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=timeout_s) as resp:
        return int(resp.status)


def _wait_for_server(url: str, timeout_s: float = 12.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if _loopback_get(f"{url}/api/status", timeout_s=1.0) == 200:
                return True
        except Exception:
            time.sleep(0.12)
    return False


def _find_chromium_app_browser() -> Optional[str]:
    """Locate Microsoft Edge (built into Windows 10/11) or Chrome for tabless App Mode."""
    candidates: list[Path] = []
    if sys.platform == "win32":
        pf86 = Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        pf = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        candidates = [
            pf86 / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            pf / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            pf / "Google" / "Chrome" / "Application" / "chrome.exe",
            pf86 / "Google" / "Chrome" / "Application" / "chrome.exe",
            local / "Google" / "Chrome" / "Application" / "chrome.exe",
            pf / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
        ]
    elif sys.platform == "darwin":
        candidates = [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
        ]
    else:
        for cmd in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            found = shutil.which(cmd)
            if found:
                return found

    for p in candidates:
        if p.exists():
            return str(p)
    return None


def main() -> int:
    _setup_windowless_streams()

    port = _find_free_port(8765)
    url = f"http://127.0.0.1:{port}"
    models_dir = get_models_dir()
    models_dir.mkdir(parents=True, exist_ok=True)

    app = create_app()
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        log_config=None,  # Safe under PyInstaller console=False
    )
    server = uvicorn.Server(config)

    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    ready = _wait_for_server(url, timeout_s=12.0)

    if "--smoke-test" in sys.argv:
        ok = False
        if ready:
            try:
                ok = _loopback_get(f"{url}/", timeout_s=3.0) == 200
            except Exception:
                ok = False
        server.should_exit = True
        server_thread.join(timeout=3.0)
        return 0 if ok else 1

    force_browser_tab = "--browser" in sys.argv
    browser_exe = None if force_browser_tab else _find_chromium_app_browser()

    if browser_exe:
        profile_dir = get_data_root() / "app_window_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            browser_exe,
            f"--app={url}",
            f"--user-data-dir={profile_dir}",
            "--window-size=1420,900",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=msEdgeSidebarV2",
        ]
        try:
            t_start = time.monotonic()
            proc = subprocess.Popen(cmd)
            proc.wait()
            # If user already had another Girgir window open using the same profile,
            # Chromium hands off immediately (<1.2s); let that existing process stay primary.
            if time.monotonic() - t_start >= 1.2:
                server.should_exit = True
                server_thread.join(timeout=3.0)
                return 0
            server.should_exit = True
            return 0
        except Exception:
            pass

    # Fallback: open in default browser tab and stay alive until interrupted
    if not is_frozen():
        print("=" * 56)
        print(f"  Girgir v{__version__} -> {url}")
        print(f"  Modeller / Models: {models_dir}")
        print("  Kapatmak icin Ctrl+C / Press Ctrl+C to quit.")
        print("=" * 56)
    webbrowser.open(url)
    try:
        server_thread.join()
    except KeyboardInterrupt:
        server.should_exit = True
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
