"""Standalone console-free Windows/Desktop app launcher for Gırgır.

Starts the local FastAPI engine on a free loopback port and opens Gırgır in a
clean, tabless standalone desktop window (via Microsoft Edge / Chrome App Mode)
with automatic shutdown when the user closes the window.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path
from typing import Optional

import uvicorn

from . import __version__
from .paths import get_bundle_root, get_data_root, get_models_dir, get_web_dir, is_frozen
from .server import create_app


def _log_launcher(msg: str) -> None:
    """Append a timestamped diagnostic line to girgir.log without failing."""
    try:
        log_dir = get_data_root()
        log_dir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(log_dir / "girgir.log", "a", encoding="utf-8") as fp:
            fp.write(f"[{ts}] [launcher] {msg}\n")
    except Exception:
        pass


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
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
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


def _loopback_get_json(url: str, timeout_s: float = 1.0) -> Optional[dict]:
    """Direct loopback HTTP GET returning parsed JSON, bypassing system proxies."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout_s) as resp:
            if int(resp.status) != 200:
                return None
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _instance_file() -> Path:
    return get_data_root() / "server_instance.json"


def _find_running_instance() -> Optional[str]:
    """Return URL of an already-running Gırgır server if healthy, else None."""
    inst_path = _instance_file()
    if not inst_path.exists():
        return None
    try:
        data = json.loads(inst_path.read_text(encoding="utf-8"))
        url = str(data.get("url") or "").strip().rstrip("/")
        if not url.startswith("http://127.0.0.1:"):
            return None
        payload = _loopback_get_json(f"{url}/api/status?probe=1", timeout_s=0.6)
        if isinstance(payload, dict) and "app_version" in payload:
            return url
    except Exception:
        return None
    return None


def _write_instance_file(port: int, url: str) -> None:
    try:
        inst_path = _instance_file()
        inst_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"pid": os.getpid(), "port": port, "url": url, "version": __version__}
        inst_path.write_text(json.dumps(payload), encoding="utf-8")
    except Exception as exc:
        _log_launcher(f"Could not write instance file: {exc}")


def _cleanup_instance_file() -> None:
    try:
        inst_path = _instance_file()
        if not inst_path.exists():
            return
        data = json.loads(inst_path.read_text(encoding="utf-8"))
        if int(data.get("pid", -1)) == os.getpid():
            inst_path.unlink(missing_ok=True)
    except Exception:
        pass


def _build_app_mode_cmd(browser_exe: str, url: str, profile_dir: Path) -> list[str]:
    return [
        browser_exe,
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        "--window-size=1420,900",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
        "--disable-features=msEdgeSidebarV2",
    ]


def _wait_for_server(
    url: str,
    timeout_s: float = 30.0,
    server_thread: Optional[threading.Thread] = None,
) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if server_thread is not None and not server_thread.is_alive():
            return False
        try:
            if _loopback_get(f"{url}/api/status?probe=1", timeout_s=1.0) == 200:
                return True
        except Exception:
            time.sleep(0.12)
    return False


def _wait_for_app_window(
    proc: Optional[subprocess.Popen],
    lifecycle,
    has_active_jobs=None,
    *,
    connect_grace_s: float = 45.0,
    disconnect_grace_s: float = 4.0,
    stale_client_s: float = 120.0,
    first_heartbeat_grace_s: float = 20.0,
    poll_interval_s: float = 0.25,
) -> str:
    """Keep the local server alive across Edge early exits, reloads, and active jobs."""
    t_launch = time.monotonic()
    proc_exited_at: Optional[float] = None if proc is not None else t_launch

    while True:
        now = time.monotonic()

        if proc is not None and proc_exited_at is None:
            rc = proc.poll()
            if rc is None:
                time.sleep(poll_interval_s)
                continue
            proc_exited_at = now
            elapsed = now - t_launch
            kind = "early" if elapsed < 3.0 else "normal"
            _log_launcher(f"Browser process exited ({kind}, rc={rc}, elapsed={elapsed:.2f}s)")

        if has_active_jobs is not None and has_active_jobs():
            time.sleep(poll_interval_s)
            continue

        snap = lifecycle.snapshot(stale_s=stale_client_s, now=now)
        if snap["active_clients"] > 0:
            time.sleep(poll_interval_s)
            continue

        if not snap["ever_connected"]:
            if (now - t_launch) >= connect_grace_s:
                return "never_connected"
            time.sleep(poll_interval_s)
            continue

        last_disconnect = snap["last_disconnect"]
        if last_disconnect is not None:
            if (now - last_disconnect) >= disconnect_grace_s:
                return "all_clients_closed"
            time.sleep(poll_interval_s)
            continue

        # GET / was served, still waiting for the first JS heartbeat.
        if (now - snap["last_activity"]) >= first_heartbeat_grace_s:
            return "no_heartbeat"
        time.sleep(poll_interval_s)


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


def _resolve_window_icon() -> Optional[Path]:
    """Locate Gırgır window icon (.ico) in bundled web assets or packaging dir."""
    for candidate in (
        get_web_dir() / "favicon.ico",
        get_bundle_root() / "packaging" / "girgir.ico",
    ):
        if candidate.exists():
            return candidate
    return None


def _apply_win32_window_polish(window, icon_path: Optional[Path]) -> None:
    """Apply dark title bar and native window icon on Windows (64-bit safe ctypes)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        native = getattr(window, "native", None)
        if native is None:
            return
        handle_obj = getattr(native, "Handle", None)
        if handle_obj is None:
            return
        hwnd = int(handle_obj.ToInt64())
        if not hwnd:
            return

        # Dark title bar matching #191919 darkroom theme (Win11 attr 20, older Win10 attr 19)
        try:
            dwmapi = ctypes.windll.dwmapi
            dwmapi.DwmSetWindowAttribute.argtypes = [
                wintypes.HWND,
                wintypes.DWORD,
                ctypes.c_void_p,
                wintypes.DWORD,
            ]
            dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
            dark_val = ctypes.c_int(1)
            hr = dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd),
                20,
                ctypes.byref(dark_val),
                ctypes.sizeof(dark_val),
            )
            if hr != 0:
                dwmapi.DwmSetWindowAttribute(
                    wintypes.HWND(hwnd),
                    19,
                    ctypes.byref(dark_val),
                    ctypes.sizeof(dark_val),
                )
        except Exception:
            pass

        # Set native small/big window icons from .ico file
        if icon_path is not None and icon_path.exists():
            try:
                user32 = ctypes.windll.user32
                user32.LoadImageW.argtypes = [
                    wintypes.HINSTANCE,
                    wintypes.LPCWSTR,
                    wintypes.UINT,
                    ctypes.c_int,
                    ctypes.c_int,
                    wintypes.UINT,
                ]
                user32.LoadImageW.restype = wintypes.HANDLE
                user32.SendMessageW.argtypes = [
                    wintypes.HWND,
                    wintypes.UINT,
                    wintypes.WPARAM,
                    wintypes.LPARAM,
                ]
                user32.SendMessageW.restype = ctypes.c_ssize_t

                IMAGE_ICON = 1
                LR_LOADFROMFILE = 0x0010
                LR_DEFAULTSIZE = 0x0040
                WM_SETICON = 0x0080
                ICON_SMALL = 0
                ICON_BIG = 1

                hicon = user32.LoadImageW(
                    None,
                    str(icon_path),
                    IMAGE_ICON,
                    0,
                    0,
                    LR_LOADFROMFILE | LR_DEFAULTSIZE,
                )
                if hicon:
                    hicon_param = int(hicon)
                    user32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, ICON_SMALL, hicon_param)
                    user32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, ICON_BIG, hicon_param)
            except Exception:
                pass
    except Exception:
        pass


def _launch_native_window(
    url: str,
    *,
    debug: bool = False,
    window_ref: Optional[list] = None,
) -> bool:
    """Open Gırgır inside a native pywebview (WebView2) desktop window.

    Returns True if the native window ran and closed cleanly, or False if
    pywebview/WebView2 is unavailable so the caller can fall back to a browser.
    """
    try:
        import webview
    except Exception as exc:
        _log_launcher(f"pywebview unavailable, falling back to browser: {exc}")
        return False

    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True

        storage_dir = get_data_root() / "webview_profile"
        storage_dir.mkdir(parents=True, exist_ok=True)
        icon_path = _resolve_window_icon()

        window = webview.create_window(
            title="Gırgır — Sualtı Backscatter Temizleyici",
            url=url,
            width=1420,
            height=900,
            min_size=(960, 620),
            background_color="#191919",
            text_select=True,
        )
        if window_ref is not None:
            window_ref.append(window)

        try:
            window.events.shown += lambda: _apply_win32_window_polish(window, icon_path)
        except Exception:
            pass

        gui = "edgechromium" if sys.platform == "win32" else None
        webview.start(
            gui=gui,
            private_mode=False,
            storage_path=str(storage_dir),
            debug=debug,
        )
        return True
    except Exception as exc:
        _log_launcher(f"Native pywebview window failed, falling back to browser: {exc}\n{traceback.format_exc()}")
        return False


def main() -> int:
    _setup_windowless_streams()

    is_smoke = "--smoke-test" in sys.argv
    force_browser_tab = "--browser" in sys.argv
    force_edge_app = "--edge-app" in sys.argv
    debug_mode = "--debug" in sys.argv
    use_native = (not is_smoke) and (not force_browser_tab) and (not force_edge_app)

    if not is_smoke and not use_native:
        existing_url = _find_running_instance()
        if existing_url:
            _log_launcher(f"Reusing running instance at {existing_url}")
            browser_exe = None if force_browser_tab else _find_chromium_app_browser()
            if browser_exe:
                profile_dir = get_data_root() / "app_window_profile"
                profile_dir.mkdir(parents=True, exist_ok=True)
                try:
                    subprocess.Popen(_build_app_mode_cmd(browser_exe, existing_url, profile_dir))
                    return 0
                except Exception as exc:
                    _log_launcher(f"Failed to open window for existing instance: {exc}")
            webbrowser.open(existing_url)
            return 0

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
    native_window_ref: list = []

    def _request_shutdown() -> None:
        _log_launcher("Shutdown requested by app (self-update)")
        if native_window_ref:
            try:
                native_window_ref[0].destroy()
            except Exception as exc:
                _log_launcher(f"Could not destroy native window cleanly: {exc}")
        server.should_exit = True

    app.state.request_shutdown = _request_shutdown
    server_error: list[BaseException] = []

    def _run_server() -> None:
        try:
            server.run()
        except BaseException as exc:
            server_error.append(exc)
            _log_launcher(f"Server crashed: {exc}\n{traceback.format_exc()}")

    server_thread = threading.Thread(target=_run_server, daemon=True)
    server_thread.start()

    ready = _wait_for_server(url, timeout_s=30.0, server_thread=server_thread)

    if is_smoke:
        ok = False
        if ready:
            try:
                ok = _loopback_get(f"{url}/", timeout_s=3.0) == 200
            except Exception:
                ok = False
        if ok and is_frozen() and sys.platform == "win32":
            try:
                import webview  # noqa: F401
            except Exception as exc:
                _log_launcher(f"Smoke test failed to import webview: {exc}")
                ok = False
        server.should_exit = True
        server_thread.join(timeout=3.0)
        return 0 if ok else 1

    if not ready:
        detail = str(server_error[0]) if server_error else "Timed out waiting for local API server."
        _log_launcher(f"Server failed to become ready at {url}: {detail}")
        if sys.platform == "win32" and is_frozen():
            try:
                import ctypes

                log_path = get_data_root() / "girgir.log"
                ctypes.windll.user32.MessageBoxW(
                    None,
                    f"Gırgır yerel sunucusu başlatılamadı.\n\nDetay: {detail}\nLog: {log_path}",
                    "Gırgır — Başlatma Hatası",
                    0x10,
                )
            except Exception:
                pass
        server.should_exit = True
        server_thread.join(timeout=3.0)
        return 1

    _log_launcher(f"Server ready at {url} (pid={os.getpid()})")

    if use_native:
        ran_native = _launch_native_window(
            url,
            debug=debug_mode,
            window_ref=native_window_ref,
        )
        if ran_native:
            _log_launcher("Shutting down server (reason=native_window_closed)")
            server.should_exit = True
            server_thread.join(timeout=3.0)
            return 0
        _log_launcher("Continuing with browser fallback after native window failure")

    _write_instance_file(port, url)

    try:
        browser_exe = None if force_browser_tab else _find_chromium_app_browser()

        if browser_exe:
            profile_dir = get_data_root() / "app_window_profile"
            profile_dir.mkdir(parents=True, exist_ok=True)
            cmd = _build_app_mode_cmd(browser_exe, url, profile_dir)
            try:
                proc = subprocess.Popen(cmd)
            except Exception as exc:
                _log_launcher(f"Failed to spawn app-mode browser {browser_exe}: {exc}")
                proc = None

            if proc is not None:
                try:
                    reason = _wait_for_app_window(
                        proc,
                        app.state.lifecycle,
                        app.state.has_active_jobs,
                    )
                    _log_launcher(f"Shutting down server (reason={reason})")
                except KeyboardInterrupt:
                    _log_launcher("Shutting down server (reason=keyboard_interrupt)")
                server.should_exit = True
                server_thread.join(timeout=3.0)
                return 0

        # Fallback: open in default browser tab
        if not is_frozen():
            print("=" * 56)
            print(f"  Girgir v{__version__} -> {url}")
            print(f"  Modeller / Models: {models_dir}")
            print("  Kapatmak icin Ctrl+C / Press Ctrl+C to quit.")
            print("=" * 56)
        webbrowser.open(url)
        if is_frozen():
            try:
                reason = _wait_for_app_window(
                    None,
                    app.state.lifecycle,
                    app.state.has_active_jobs,
                )
                _log_launcher(f"Shutting down server (reason={reason})")
            except KeyboardInterrupt:
                _log_launcher("Shutting down server (reason=keyboard_interrupt)")
            server.should_exit = True
            server_thread.join(timeout=3.0)
        else:
            try:
                server_thread.join()
            except KeyboardInterrupt:
                server.should_exit = True
        return 0
    finally:
        _cleanup_instance_file()


if __name__ == "__main__":
    raise SystemExit(main())
