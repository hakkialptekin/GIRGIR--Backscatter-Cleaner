"""In-app user feedback packager and sender (Cloudflare Worker / Google Sheets / local fallback)."""

from __future__ import annotations

import json
import os
import platform
import time
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import __version__
from .donate import DonationBundle, _encode_multipart
from .paths import get_data_root

try:
    from ._build_config import FEEDBACK_URL as _BUILT_FEEDBACK_URL
except Exception:
    _BUILT_FEEDBACK_URL = ""

try:
    from ._build_config import DONATE_URL as _BUILT_DONATE_URL
except Exception:
    _BUILT_DONATE_URL = ""


def get_feedback_url() -> str:
    """Resolve feedback endpoint: explicit FEEDBACK_URL, or derive /feedback from DONATE_URL."""
    explicit = os.environ.get("BACKSCATTER_FEEDBACK_URL", _BUILT_FEEDBACK_URL).strip()
    if explicit:
        return explicit
    donate = os.environ.get("BACKSCATTER_DONATE_URL", _BUILT_DONATE_URL).strip()
    if donate and donate.rstrip("/").endswith("/upload"):
        return donate.rstrip("/")[:-7] + "/feedback"
    return ""


def get_feedback_form_url() -> str:
    """Optional external Google Form / GitHub Issues fallback link."""
    return os.environ.get("BACKSCATTER_FEEDBACK_FORM_URL", "").strip()


def get_feedback_dir() -> Path:
    return get_data_root() / "feedback"


@dataclass
class FeedbackRecord:
    feedback_id: str
    payload: dict
    bundle: Optional[DonationBundle] = None


def build_feedback_record(
    category: str,
    message: str,
    contact: str = "",
    include_diagnostics: bool = True,
    lang: str = "tr",
    detector: str = "",
    healer: str = "",
    bundle: Optional[DonationBundle] = None,
) -> FeedbackRecord:
    """Build a structured, privacy-respecting feedback record."""
    msg = message.strip()
    if len(msg) < 3:
        raise ValueError("Feedback message must be at least 3 characters")

    fid = uuid.uuid4().hex
    payload: dict = {
        "feedback_id": fid,
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "category": category.strip()[:32] or "general",
        "message": msg[:2000],
        "contact": contact.strip()[:120],
        "has_photo_attachment": bundle is not None,
    }
    if include_diagnostics:
        payload["diagnostics"] = {
            "app_version": __version__,
            "os": f"{platform.system()} {platform.release()}".strip(),
            "lang": lang[:8],
            "detector": detector[:48],
            "healer": healer[:24],
        }
    if bundle is not None:
        payload["photo_meta"] = bundle.meta

    return FeedbackRecord(feedback_id=fid, payload=payload, bundle=bundle)


def save_feedback_locally(record: FeedbackRecord, dest_dir: Optional[Path] = None) -> Path:
    """Persist feedback record (+ optional scrubbed photo zip) locally as fallback."""
    out_dir = (dest_dir or get_feedback_dir()) / f"fb_{record.feedback_id[:10]}"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "feedback.json"
    json_path.write_text(json.dumps(record.payload, indent=2, ensure_ascii=False), encoding="utf-8")
    if record.bundle is not None:
        (out_dir / "photo_bundle.zip").write_bytes(record.bundle.to_zip_bytes())
    return out_dir


def send_feedback_remote(record: FeedbackRecord, endpoint_url: str, timeout_s: int = 30) -> dict:
    """POST feedback to Cloudflare Worker (/feedback) or directly to a Google Apps Script Web App."""
    url = endpoint_url.strip()
    if not url:
        raise ValueError("No remote feedback URL configured")

    # Direct Google Apps Script webhook accepts clean JSON (no multipart photo upload)
    if "script.google.com" in url.lower() or record.bundle is None:
        data = json.dumps(record.payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "User-Agent": f"Girgir/{__version__}",
            },
        )
    else:
        files = [
            ("before", "before.jpg", "image/jpeg", record.bundle.before_jpg),
            ("mask", "mask.png", "image/png", record.bundle.mask_png),
        ]
        if record.bundle.after_jpg is not None:
            files.append(("after", "after.jpg", "image/jpeg", record.bundle.after_jpg))
        body, content_type = _encode_multipart(
            fields={"feedback": json.dumps(record.payload, ensure_ascii=False)},
            files=files,
        )
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": content_type,
                "User-Agent": f"Girgir/{__version__}",
            },
        )

    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        try:
            return json.loads(raw)
        except Exception:
            return {"status": "ok", "http_status": resp.status, "body": raw[:200]}
