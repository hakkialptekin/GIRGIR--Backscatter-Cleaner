"""Lightweight GitHub Releases update checker for non-technical users."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional

from . import __version__
from .paths import get_data_root, is_frozen

try:
    from ._build_config import GITHUB_REPO as _BUILT_GITHUB_REPO
except Exception:
    _BUILT_GITHUB_REPO = ""

# Auto-populated by GitHub Actions release builds, or override via BACKSCATTER_GITHUB_REPO.
DEFAULT_GITHUB_REPO = os.environ.get("BACKSCATTER_GITHUB_REPO", _BUILT_GITHUB_REPO).strip()


def parse_version(tag: str) -> tuple[int, ...]:
    """Parse semver-like version tags such as 'v0.2.1' or '0.3.0' into integer tuples."""
    cleaned = tag.strip().lstrip("vV")
    nums = [int(x) for x in re.findall(r"\d+", cleaned)]
    return tuple(nums) if nums else (0,)


def is_newer_version(latest_tag: str, current_version: str = __version__) -> bool:
    """Return True if latest_tag is strictly newer than current_version."""
    lat = parse_version(latest_tag)
    cur = parse_version(current_version)
    max_len = max(len(lat), len(cur))
    lat_pad = lat + (0,) * (max_len - len(lat))
    cur_pad = cur + (0,) * (max_len - len(cur))
    return lat_pad > cur_pad


_TRUSTED_UPDATE_HOSTS = {
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}


def get_app_install_dir() -> Optional[Path]:
    """Return the directory containing the frozen executable, or None in dev mode."""
    if not is_frozen():
        return None
    return Path(sys.executable).resolve().parent


def is_inno_install(app_dir: Optional[Path] = None) -> bool:
    """Return True if app_dir looks like an Inno Setup installation."""
    target = app_dir if app_dir is not None else get_app_install_dir()
    return bool(target is not None and (target / "unins000.exe").exists())


def _is_trusted_github_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except Exception:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and host in _TRUSTED_UPDATE_HOSTS


def _ps_single_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def parse_release_payload(
    data: dict,
    current_version: str = __version__,
    platform: Optional[str] = None,
) -> dict:
    """Extract normalized update info from a GitHub Releases API JSON response."""
    target_platform = platform if platform is not None else sys.platform
    tag = str(data.get("tag_name") or "").strip()
    html_url = str(data.get("html_url") or "").strip()
    notes = str(data.get("body") or "").strip()

    windows_setup_url: Optional[str] = None
    windows_zip_url: Optional[str] = None
    macos_dmg_url: Optional[str] = None
    macos_dmg_preferred = False
    detector_onnx_assets: list[dict] = []

    for asset in data.get("assets") or []:
        name = str(asset.get("name") or "")
        dl_url = str(asset.get("browser_download_url") or "")
        low = name.lower()
        if low.endswith(".exe") and ("setup" in low or "installer" in low):
            windows_setup_url = dl_url
        elif low.endswith(".zip") and ("win" in low or "windows" in low or "portable" in low):
            windows_zip_url = dl_url
        elif low.endswith(".dmg"):
            is_preferred = "arm64" in low or "macos" in low
            if macos_dmg_url is None or (is_preferred and not macos_dmg_preferred):
                macos_dmg_url = dl_url
                macos_dmg_preferred = is_preferred
        elif low.endswith(".onnx") and "lama" not in low and "u2netp" not in low:
            detector_onnx_assets.append(
                {
                    "name": name,
                    "url": dl_url,
                    "size_bytes": int(asset.get("size") or 0),
                }
            )

    if target_platform == "darwin":
        download_url = macos_dmg_url or html_url
    else:
        download_url = windows_setup_url or windows_zip_url or html_url

    return {
        "configured": True,
        "current_version": current_version,
        "latest_version": tag.lstrip("vV") if tag else current_version,
        "latest_tag": tag,
        "update_available": bool(tag and is_newer_version(tag, current_version)),
        "release_url": html_url,
        "download_url": download_url,
        "setup_url": windows_setup_url or "",
        "portable_zip_url": windows_zip_url or "",
        "macos_dmg_url": macos_dmg_url or "",
        "can_self_update": bool(is_frozen() and target_platform == "win32" and (windows_setup_url or windows_zip_url)),
        "detector_models": detector_onnx_assets,
        "notes_preview": notes[:300],
    }


def select_update_asset(release_info: dict, app_dir: Optional[Path] = None) -> tuple[str, str]:
    """Choose the best in-place update asset ('installer' or 'portable_zip') for this install."""
    setup_url = str(release_info.get("setup_url") or "").strip()
    zip_url = str(release_info.get("portable_zip_url") or "").strip()
    if is_inno_install(app_dir) and setup_url:
        return "installer", setup_url
    if zip_url:
        return "portable_zip", zip_url
    if setup_url:
        return "installer", setup_url
    raise ValueError("No Windows update asset found in release")


def download_update_artifact(
    url: str,
    dest: Path,
    kind: str,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    min_bytes: int = 1_000_000,
) -> Path:
    """Download and validate a GitHub Release update artifact atomically."""
    if not _is_trusted_github_url(url):
        raise ValueError(f"Untrusted update download URL: {url}")

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"Girgir/{__version__}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as f:
            total = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if progress_cb is not None:
                    progress_cb(downloaded, total)

        size = tmp.stat().st_size
        if size < min_bytes:
            raise ValueError(f"Downloaded update file is too small ({size} bytes)")

        if kind == "installer":
            with open(tmp, "rb") as f:
                if f.read(2) != b"MZ":
                    raise ValueError("Downloaded installer is not a valid Windows executable")
        elif kind == "portable_zip":
            if not zipfile.is_zipfile(tmp):
                raise ValueError("Downloaded portable archive is not a valid ZIP file")
            with zipfile.ZipFile(tmp, "r") as zf:
                bad = zf.testzip()
                if bad is not None:
                    raise ValueError(f"Corrupted file inside portable ZIP: {bad}")
        else:
            raise ValueError(f"Unknown update artifact kind: {kind}")

        tmp.replace(dest)
        return dest
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise


def _windows_updater_creationflags() -> int:
    """Return Win32 Popen creationflags safe for headless PowerShell.

    IMPORTANT: Do NOT combine CREATE_NO_WINDOW with DETACHED_PROCESS on Windows;
    they are mutually exclusive and cause powershell.exe to exit 0 immediately
    without executing the script.
    """
    if sys.platform != "win32":
        return 0
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def _resolve_windows_powershell() -> str:
    """Return full path to Windows PowerShell 5.1 when available."""
    sys_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    candidate = sys_root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return str(candidate) if candidate.exists() else "powershell.exe"


def build_windows_updater_script(
    *,
    parent_pid: int,
    app_dir: Path,
    artifact_path: Path,
    kind: str,
    log_path: Path,
) -> str:
    """Generate a UTF-8 PowerShell script that applies an update after Gırgır exits."""
    app_q = _ps_single_quote(str(app_dir))
    art_q = _ps_single_quote(str(artifact_path))
    log_q = _ps_single_quote(str(log_path))
    stage_q = _ps_single_quote(str(artifact_path.parent / "stage"))

    if kind == "installer":
        apply_block = f"""
    $InnoLog = Join-Path (Split-Path -Parent $ArtifactPath) 'inno_update.log'
    Log "Running silent in-place installer: $ArtifactPath -> $AppDir"
    $argsList = @(
        '/VERYSILENT',
        '/SUPPRESSMSGBOXES',
        '/NORESTART',
        '/CLOSEAPPLICATIONS',
        '/FORCECLOSEAPPLICATIONS',
        '/SP-',
        "/DIR=\"\"$AppDir\"\"",
        "/LOG=\"\"$InnoLog\"\""
    )
    $proc = Start-Process -FilePath $ArtifactPath -ArgumentList $argsList -Wait -PassThru
    Log "Installer exit code: $($proc.ExitCode)"
    if ($proc.ExitCode -eq 0) {{
        Remove-Item -LiteralPath $ArtifactPath -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $InnoLog -Force -ErrorAction SilentlyContinue
    }}
"""
    elif kind == "portable_zip":
        apply_block = f"""
    $StageDir = {stage_q}
    Log "Extracting portable ZIP update: $ArtifactPath -> $StageDir"
    if (Test-Path -LiteralPath $StageDir) {{
        Remove-Item -LiteralPath $StageDir -Recurse -Force -ErrorAction SilentlyContinue
    }}
    Expand-Archive -Path $ArtifactPath -DestinationPath $StageDir -Force
    $SubDir = Join-Path $StageDir 'Girgir'
    $SourceRoot = if (Test-Path -LiteralPath (Join-Path $SubDir 'Girgir.exe')) {{ $SubDir }} else {{ $StageDir }}
    Copy-Item -Path (Join-Path $SourceRoot '*') -Destination $AppDir -Recurse -Force
    Log "Portable update copied to: $AppDir"
    Remove-Item -LiteralPath $StageDir -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $ArtifactPath -Force -ErrorAction SilentlyContinue
"""
    else:
        raise ValueError(f"Unsupported update kind: {kind}")

    return f"""$ErrorActionPreference = 'Stop'
$ParentPid = {int(parent_pid)}
$AppDir = {app_q}
$ArtifactPath = {art_q}
$LogPath = {log_q}

function Log([string]$msg) {{
    $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    $line = "[$ts] [updater] $msg"
    for ($attempt = 0; $attempt -lt 5; $attempt++) {{
        try {{
            Add-Content -LiteralPath $LogPath -Value $line -Encoding UTF8 -ErrorAction Stop
            return
        }} catch {{
            Start-Sleep -Milliseconds 120
        }}
    }}
}}

try {{
    Log "Waiting for PID $ParentPid to exit..."
    Wait-Process -Id $ParentPid -Timeout 25 -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 1200
{apply_block}
    $ExePath = Join-Path $AppDir 'Girgir.exe'
    if (Test-Path -LiteralPath $ExePath) {{
        Log "Relaunching $ExePath"
        Start-Process -FilePath $ExePath -WorkingDirectory $AppDir
    }} else {{
        Log "Executable not found after update: $ExePath"
    }}
}} catch {{
    Log "Updater error: $($_.Exception.Message)"
}} finally {{
    try {{
        if ($MyInvocation.MyCommand.Path) {{
            Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue
        }}
    }} catch {{}}
}}
"""


def launch_windows_self_update(
    artifact_path: Path,
    kind: str,
    app_dir: Optional[Path] = None,
) -> Path:
    """Spawn a detached hidden PowerShell updater that applies the update and relaunches Gırgır."""
    target_dir = app_dir if app_dir is not None else get_app_install_dir()
    if target_dir is None:
        raise RuntimeError("Cannot determine installed application directory for self-update")

    updates_dir = get_data_root() / "updates"
    updates_dir.mkdir(parents=True, exist_ok=True)
    script_path = updates_dir / "apply_update.ps1"
    log_path = get_data_root() / "girgir.log"

    script = build_windows_updater_script(
        parent_pid=os.getpid(),
        app_dir=target_dir,
        artifact_path=artifact_path,
        kind=kind,
        log_path=log_path,
    )
    script_path.write_text(script, encoding="utf-8-sig")

    creationflags = _windows_updater_creationflags()
    ps_exe = _resolve_windows_powershell() if sys.platform == "win32" else "powershell.exe"

    subprocess.Popen(
        [
            ps_exe,
            "-NoProfile",
            "-NonInteractive",
            "-WindowStyle",
            "Hidden",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=creationflags,
    )
    return script_path


def check_for_updates(
    repo: Optional[str] = None,
    current_version: str = __version__,
    timeout_s: int = 5,
) -> dict:
    """Query GitHub Releases API without ever crashing offline installs."""
    target_repo = (repo if repo is not None else DEFAULT_GITHUB_REPO).strip()
    if not target_repo or "/" not in target_repo:
        return {
            "configured": False,
            "current_version": current_version,
            "latest_version": current_version,
            "update_available": False,
            "release_url": "",
            "download_url": "",
            "setup_url": "",
            "portable_zip_url": "",
            "macos_dmg_url": "",
            "can_self_update": False,
            "detector_models": [],
            "notes_preview": "",
        }

    api_url = f"https://api.github.com/repos/{target_repo}/releases/latest"
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"BackscatterCleaner/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
        return parse_release_payload(data, current_version=current_version)
    except Exception as exc:
        return {
            "configured": True,
            "current_version": current_version,
            "latest_version": current_version,
            "update_available": False,
            "release_url": f"https://github.com/{target_repo}/releases",
            "download_url": f"https://github.com/{target_repo}/releases",
            "detector_models": [],
            "error": str(exc),
        }
