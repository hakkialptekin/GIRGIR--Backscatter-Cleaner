"""Lightweight GitHub Releases update checker for non-technical users."""

from __future__ import annotations

import json
import os
import re
import urllib.request
from typing import Optional

from . import __version__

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


def parse_release_payload(data: dict, current_version: str = __version__) -> dict:
    """Extract normalized update info from a GitHub Releases API JSON response."""
    tag = str(data.get("tag_name") or "").strip()
    html_url = str(data.get("html_url") or "").strip()
    notes = str(data.get("body") or "").strip()

    windows_setup_url: Optional[str] = None
    windows_zip_url: Optional[str] = None
    detector_onnx_assets: list[dict] = []

    for asset in data.get("assets") or []:
        name = str(asset.get("name") or "")
        dl_url = str(asset.get("browser_download_url") or "")
        low = name.lower()
        if low.endswith(".exe") and ("setup" in low or "installer" in low):
            windows_setup_url = dl_url
        elif low.endswith(".zip") and ("win" in low or "windows" in low or "portable" in low):
            windows_zip_url = dl_url
        elif low.endswith(".onnx") and "lama" not in low and "u2netp" not in low:
            detector_onnx_assets.append(
                {
                    "name": name,
                    "url": dl_url,
                    "size_bytes": int(asset.get("size") or 0),
                }
            )

    return {
        "configured": True,
        "current_version": current_version,
        "latest_version": tag.lstrip("vV") if tag else current_version,
        "latest_tag": tag,
        "update_available": bool(tag and is_newer_version(tag, current_version)),
        "release_url": html_url,
        "download_url": windows_setup_url or windows_zip_url or html_url,
        "detector_models": detector_onnx_assets,
        "notes_preview": notes[:300],
    }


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
