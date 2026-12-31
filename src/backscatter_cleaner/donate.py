"""Privacy-safe training data packager and opt-in uploader.

Prepares compact community training bundles (before.jpg + mask.png + optional
after.jpg + non-PII meta.json) strictly on user opt-in:
- Strips ALL EXIF, GPS, XMP, IPTC, ICC, and camera serial metadata locally,
  EXCEPT photographer owner/copyright tags (Artist, Copyright, XPAuthor, CameraOwnerName).
- Resizes images to <= 2400 px sRGB JPEG (~1-3 MB) so photographers keep their
  full-resolution 16-bit masters private.
- Supports either uploading to a configured Cloudflare Worker collector endpoint
  (via BACKSCATTER_DONATE_URL) OR saving a local .zip bundle ready for training.
"""

from __future__ import annotations

import io
import json
import os
import time
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

import cv2
import numpy as np
from PIL import Image
from PIL.ExifTags import IFD

from . import __version__
from .paths import get_submissions_dir

try:
    from ._build_config import DONATE_URL as _BUILT_DONATE_URL
except Exception:
    _BUILT_DONATE_URL = ""

def get_donate_url() -> str:
    """Resolve remote training collector endpoint URL dynamically."""
    if "BACKSCATTER_DONATE_URL" in os.environ:
        return os.environ["BACKSCATTER_DONATE_URL"].strip()
    return _BUILT_DONATE_URL.strip()


DEFAULT_DONATE_URL = get_donate_url()
DEFAULT_SUBMISSIONS_DIR = get_submissions_dir()
DONATE_MAX_DIM = 2400
MAX_BUFFERED_PASSES = 8
DONATE_UPLOAD_BUDGET_BYTES = 9_200_000
CONSENT_VERSION = "2026-01-training-only-v1"


@dataclass
class DonationIteration:
    pass_index: int
    mask_u8: np.ndarray
    after_rgb: Optional[np.ndarray] = None  # float32 [0..1] or uint8 [0..255] RGB
    detector_name: str = "classical"
    healer_method: str = ""
    had_brush_edits: bool = False
    used_eyedropper: bool = False
    spots_detected: int = 0
    mask_params: Optional[dict] = None


@dataclass
class DonationBundle:
    submission_id: str
    before_jpg: bytes
    mask_png: bytes
    after_jpg: Optional[bytes]
    meta: dict
    width: int
    height: int
    extra_files: dict[str, tuple[str, bytes]] = field(default_factory=dict)

    @property
    def total_bytes(self) -> int:
        return (
            len(self.before_jpg)
            + len(self.mask_png)
            + (len(self.after_jpg) if self.after_jpg else 0)
            + sum(len(raw) for _, raw in self.extra_files.values())
            + len(json.dumps(self.meta).encode("utf-8"))
        )

    def to_zip_bytes(self) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("before.jpg", self.before_jpg)
            zf.writestr("mask.png", self.mask_png)
            if self.after_jpg is not None:
                zf.writestr("after.jpg", self.after_jpg)
            for fname, (_, raw) in self.extra_files.items():
                zf.writestr(fname, raw)
            zf.writestr("meta.json", json.dumps(self.meta, indent=2))
        return buf.getvalue()


# EXIF tag whitelist kept so photographers retain ownership/copyright attribution
# while GPS, camera serials, lens, timestamps, and all other metadata are stripped.
_EXIF_TAG_ARTIST = 315          # 0x013B IFD0 Artist
_EXIF_TAG_COPYRIGHT = 33432     # 0x8298 IFD0 Copyright
_EXIF_TAG_XP_AUTHOR = 40093     # 0x9C9D IFD0 Windows XPAuthor (UTF-16LE)
_EXIF_TAG_CAMERA_OWNER = 42032  # 0xA430 Exif Sub-IFD CameraOwnerName


def get_thanks_url() -> str:
    """Derive public GET /thanks endpoint from configured donate Worker URL."""
    donate = get_donate_url()
    if donate and donate.rstrip("/").endswith("/upload"):
        return donate.rstrip("/")[:-7] + "/thanks"
    return ""


def _clean_display_name(raw: Optional[str]) -> str:
    if not raw:
        return ""
    cleaned = " ".join(str(raw).replace("\x00", " ").split()).strip()
    return cleaned[:60]


def extract_owner_display_name(raw_exif_bytes: Optional[bytes]) -> str:
    """Extract a readable photographer name from EXIF (XPAuthor -> Artist -> CameraOwnerName -> Copyright)."""
    if not raw_exif_bytes:
        return ""
    try:
        src = Image.Exif()
        src.load(raw_exif_bytes)
    except Exception:
        return ""

    xp_val = src.get(_EXIF_TAG_XP_AUTHOR)
    if isinstance(xp_val, (bytes, bytearray)) and xp_val:
        try:
            name = _clean_display_name(bytes(xp_val).decode("utf-16le", errors="ignore"))
            if name:
                return name
        except Exception:
            pass

    for tag_id in (_EXIF_TAG_ARTIST,):
        val = src.get(tag_id)
        if val:
            text = val.decode("utf-8", errors="ignore") if isinstance(val, (bytes, bytearray)) else str(val)
            name = _clean_display_name(text)
            if name:
                return name

    try:
        owner = src.get_ifd(IFD.Exif).get(_EXIF_TAG_CAMERA_OWNER)
        if owner:
            text = owner.decode("utf-8", errors="ignore") if isinstance(owner, (bytes, bytearray)) else str(owner)
            name = _clean_display_name(text)
            if name:
                return name
    except Exception:
        pass

    cr = src.get(_EXIF_TAG_COPYRIGHT)
    if cr:
        text = cr.decode("utf-8", errors="ignore") if isinstance(cr, (bytes, bytearray)) else str(cr)
        name = _clean_display_name(text)
        if name:
            return name
    return ""


def extract_owner_only_exif(
    raw_exif_bytes: Optional[bytes],
    fallback_artist: str = "",
) -> Optional[bytes]:
    """Return minimal EXIF bytes containing ONLY owner/copyright tags, stripping everything else.

    Preserves Artist (315), Copyright (33432), XPAuthor (40093), and CameraOwnerName (42032)
    when present; removes GPS, camera make/model/serial, lens, timestamps, thumbnails, and MakerNotes.
    If ``fallback_artist`` is provided and the photo had no Artist/XPAuthor tag, embeds it cleanly.
    """
    src = Image.Exif()
    if raw_exif_bytes:
        try:
            src.load(raw_exif_bytes)
        except Exception:
            src = Image.Exif()

    dst = Image.Exif()
    kept_any = False
    unicode_author: Optional[str] = None

    for tag_id in (_EXIF_TAG_ARTIST, _EXIF_TAG_COPYRIGHT):
        val = src.get(tag_id)
        if val is not None:
            text = val.decode("utf-8", errors="ignore") if isinstance(val, (bytes, bytearray)) else str(val)
            text = text.strip().rstrip("\x00").strip()
            if text:
                dst[tag_id] = text
                kept_any = True
                if tag_id == _EXIF_TAG_ARTIST and any(ord(ch) > 127 for ch in text):
                    unicode_author = text

    xp_val = src.get(_EXIF_TAG_XP_AUTHOR)
    if xp_val:
        if isinstance(xp_val, (bytes, bytearray)):
            dst[_EXIF_TAG_XP_AUTHOR] = bytes(xp_val)
            kept_any = True
        elif isinstance(xp_val, str) and xp_val.strip():
            dst[_EXIF_TAG_XP_AUTHOR] = (xp_val.strip() + "\x00").encode("utf-16le")
            kept_any = True
    elif unicode_author:
        # Preserve exact UTF-16LE characters (e.g. Turkish letters) alongside ASCII Artist tag
        dst[_EXIF_TAG_XP_AUTHOR] = (unicode_author + "\x00").encode("utf-16le")

    try:
        src_exif_ifd = src.get_ifd(IFD.Exif)
        owner = src_exif_ifd.get(_EXIF_TAG_CAMERA_OWNER)
        if owner is not None:
            owner_str = owner.decode("utf-8", errors="ignore") if isinstance(owner, (bytes, bytearray)) else str(owner)
            owner_str = owner_str.strip().rstrip("\x00").strip()
            if owner_str:
                dst.get_ifd(IFD.Exif)[_EXIF_TAG_CAMERA_OWNER] = owner_str
                kept_any = True
    except Exception:
        pass

    clean_fb = _clean_display_name(fallback_artist)
    if clean_fb:
        if _EXIF_TAG_ARTIST not in dst:
            dst[_EXIF_TAG_ARTIST] = clean_fb
            kept_any = True
        if _EXIF_TAG_XP_AUTHOR not in dst:
            dst[_EXIF_TAG_XP_AUTHOR] = (clean_fb + "\x00").encode("utf-16le")
            kept_any = True

    if not kept_any:
        return None
    try:
        return dst.tobytes()
    except Exception:
        return None


def _to_float32_rgb(arr: np.ndarray) -> np.ndarray:
    """Convert uint8 [0..255] or float [0..1] RGB array to clipped float32 [0..1]."""
    if arr.dtype == np.uint8:
        return arr.astype(np.float32) / 255.0
    return np.clip(arr.astype(np.float32, copy=False), 0.0, 1.0)


def _resize_rgb(rgb_f32: np.ndarray, target_w: int, target_h: int) -> np.ndarray:
    """Resize float32 RGB image to exact (target_w, target_h) with high-quality filtering."""
    arr = np.clip(rgb_f32, 0.0, 1.0)
    h, w = arr.shape[:2]
    if w == target_w and h == target_h:
        return arr.astype(np.float32, copy=False)
    interp = cv2.INTER_AREA if (target_w <= w and target_h <= h) else cv2.INTER_LINEAR
    return cv2.resize(arr, (target_w, target_h), interpolation=interp).astype(np.float32, copy=False)


def _encode_scrubbed_jpeg_exact(
    rgb_f32: np.ndarray,
    target_w: int,
    target_h: int,
    quality: int = 92,
    owner_exif_bytes: Optional[bytes] = None,
) -> bytes:
    """Resize to exact dimensions and encode 8-bit sRGB JPEG with all metadata stripped except optional owner EXIF."""
    arr = _resize_rgb(rgb_f32, target_w, target_h)
    arr8 = np.round(np.clip(arr, 0.0, 1.0) * 255.0).astype(np.uint8)
    # Construct fresh Image with no info/icc/xmp baggage; attach ONLY sanitized owner/copyright EXIF if present
    im = Image.fromarray(arr8, mode="RGB")
    buf = io.BytesIO()
    save_kwargs: dict = {"format": "JPEG", "quality": quality, "subsampling": 0}
    if owner_exif_bytes:
        save_kwargs["exif"] = owner_exif_bytes
    im.save(buf, **save_kwargs)
    return buf.getvalue()


def _encode_scrubbed_jpeg(
    rgb_f32: np.ndarray,
    max_dim: int = DONATE_MAX_DIM,
    quality: int = 92,
    owner_exif_bytes: Optional[bytes] = None,
) -> tuple[bytes, int, int]:
    """Resize if needed and encode 8-bit sRGB JPEG with all metadata stripped except optional owner EXIF."""
    h, w = rgb_f32.shape[:2]
    if max(h, w) > max_dim:
        scale = max_dim / float(max(h, w))
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
    else:
        new_w, new_h = w, h

    jpg = _encode_scrubbed_jpeg_exact(
        rgb_f32, new_w, new_h, quality=quality, owner_exif_bytes=owner_exif_bytes
    )
    return jpg, new_w, new_h


def derive_diff_mask(before_rgb: np.ndarray, after_rgb: np.ndarray) -> tuple[np.ndarray, dict]:
    """Auto-derive a binary uint8 change mask (0/255) from an aligned external before/after pair.

    Handles both pixel-exact edits (only backscatter removed) and edits where minor global
    exposure/white-balance grading also shifted between before and after.
    """
    raw_diff = before_rgb - after_rgb
    raw_abs = np.max(np.abs(raw_diff), axis=2)
    median_abs = float(np.median(raw_abs))

    tone_shift_detected = median_abs > 0.015
    if tone_shift_detected:
        # Robust per-channel linear tone alignment (10th-90th percentile) so global WB/exposure
        # changes do not flood the mask while localized removed specks still stand out.
        aligned_after = np.empty_like(after_rgb)
        for c in range(3):
            b_ch = before_rgb[:, :, c]
            a_ch = after_rgb[:, :, c]
            b10, b90 = np.percentile(b_ch, (10.0, 90.0))
            a10, a90 = np.percentile(a_ch, (10.0, 90.0))
            scale = (b90 - b10) / max(1e-4, a90 - a10)
            scale = float(np.clip(scale, 0.5, 2.0))
            shift = float(b10 - a10 * scale)
            aligned_after[:, :, c] = np.clip(a_ch * scale + shift, 0.0, 1.0)
        diff_map = np.max(np.abs(before_rgb - aligned_after), axis=2)
    else:
        diff_map = raw_abs

    noise_floor = float(np.percentile(diff_map, 80.0))
    thresh = max(0.035, min(0.14, noise_floor * 3.5 + 0.018))
    raw_mask = (diff_map > thresh).astype(np.uint8) * 255

    # Remove isolated 1-pixel compression specks while preserving real small backscatter spots
    n_labels, labels, stats, _ = cv2.connectedComponentsWithStats(raw_mask, connectivity=8)
    if n_labels > 1:
        keep = np.zeros(n_labels, dtype=np.uint8)
        areas = stats[:, cv2.CC_STAT_AREA]
        keep[1:] = np.where(areas[1:] >= 2, 255, 0).astype(np.uint8)
        mask_u8 = keep[labels]
    else:
        mask_u8 = raw_mask

    # Gentle 3x3 close keeps healed spot silhouettes clean without merging distant specks
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask_u8 = cv2.morphologyEx(mask_u8, cv2.MORPH_CLOSE, kernel)

    info = {
        "tone_shift_detected": tone_shift_detected,
        "median_abs_diff": round(median_abs, 4),
        "diff_threshold": round(thresh, 4),
    }
    return mask_u8, info


def _encode_mask_png(mask_u8: np.ndarray, target_w: int, target_h: int) -> bytes:
    """Encode aligned lossless binary mask PNG (0 or 255)."""
    if mask_u8.shape[1] != target_w or mask_u8.shape[0] != target_h:
        resized = cv2.resize(mask_u8, (target_w, target_h), interpolation=cv2.INTER_NEAREST)
    else:
        resized = mask_u8
    bin_mask = ((resized > 127).astype(np.uint8)) * 255
    ok, buf = cv2.imencode(".png", bin_mask)
    if not ok:
        raise RuntimeError("Failed to encode binary mask PNG")
    return buf.tobytes()


def _sanitize_tricky_elements(items: Optional[Iterable[str]]) -> list[str]:
    """Normalize optional hard-negative / tricky scene tags into clean unique slugs."""
    if not items:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        slug = str(raw or "").strip().lower()[:32]
        if slug and slug not in seen:
            seen.add(slug)
            out.append(slug)
            if len(out) >= 8:
                break
    return out


def build_donation_bundle(
    before_rgb: np.ndarray,
    full_mask_u8: np.ndarray,
    after_rgb: Optional[np.ndarray] = None,
    include_after: bool = False,
    scene_type: str = "unspecified",
    water_type: str = "unspecified",
    backscatter_type: str = "unspecified",
    tricky_elements: Optional[Iterable[str]] = None,
    rating: str = "unspecified",
    detector_name: str = "classical",
    had_brush_edits: bool = False,
    used_eyedropper: bool = False,
    mask_params: Optional[dict] = None,
    notes: str = "",
    source_exif_bytes: Optional[bytes] = None,
    anonymous: bool = True,
    contributor_name: str = "",
    iterations: Optional[list[DonationIteration]] = None,
) -> DonationBundle:
    """Build a resized training bundle.

    If ``anonymous`` is True, ALL EXIF metadata (including owner/copyright) is stripped.
    If ``anonymous`` is False, GPS/camera/technical EXIF are stripped while owner/copyright
    tags are preserved and ``contributor_name`` (or EXIF Artist) is recorded for the Thanks page.
    When multiple ``iterations`` are provided, top-level ``mask.png`` stores the cumulative
    union of every pass and ``extra_files`` stores each pass's mask and intermediate result.
    """
    sub_id = uuid.uuid4().hex
    clean_name = "" if anonymous else (_clean_display_name(contributor_name) or extract_owner_display_name(source_exif_bytes))
    owner_exif = None if anonymous else extract_owner_only_exif(source_exif_bytes, fallback_artist=clean_name)

    before_jpg, out_w, out_h = _encode_scrubbed_jpeg(
        before_rgb, max_dim=DONATE_MAX_DIM, quality=92, owner_exif_bytes=owner_exif
    )

    after_jpg = None
    if include_after and after_rgb is not None:
        after_jpg, _, _ = _encode_scrubbed_jpeg(
            _to_float32_rgb(after_rgb), max_dim=DONATE_MAX_DIM, quality=92, owner_exif_bytes=owner_exif
        )

    def _to_bin_target(m: np.ndarray) -> np.ndarray:
        if m.shape[1] != out_w or m.shape[0] != out_h:
            resized = cv2.resize(m, (out_w, out_h), interpolation=cv2.INTER_NEAREST)
        else:
            resized = m
        return (resized > 127).astype(np.uint8) * 255

    extra_files: dict[str, tuple[str, bytes]] = {}
    iterations_meta: list[dict] = []
    intermediate_after_sources: list[tuple[int, str, np.ndarray]] = []  # (meta_idx, fname, rgb_f32)

    valid_iters = [it for it in (iterations or []) if it is not None and it.mask_u8 is not None]
    if valid_iters:
        cum_mask = np.zeros((out_h, out_w), dtype=np.uint8)
        multi = len(valid_iters) > 1
        for idx, it in enumerate(valid_iters, 1):
            m_bin = _to_bin_target(it.mask_u8)
            cum_mask = cv2.bitwise_or(cum_mask, m_bin)
            it_cov = round(100.0 * float(np.count_nonzero(m_bin)) / max(1, out_h * out_w), 3)
            if multi:
                mask_fname = f"pass_{idx:02d}_mask.png"
                extra_files[mask_fname] = ("image/png", _encode_mask_png(m_bin, out_w, out_h))
                after_fname: Optional[str] = None
                if idx == len(valid_iters):
                    after_fname = "after.jpg" if after_jpg is not None else None
                elif include_after and it.after_rgb is not None:
                    after_fname = f"pass_{idx:02d}_after.jpg"
                    f32_after = _to_float32_rgb(it.after_rgb)
                    extra_files[after_fname] = (
                        "image/jpeg",
                        _encode_scrubbed_jpeg_exact(
                            f32_after, out_w, out_h, quality=86, owner_exif_bytes=owner_exif
                        ),
                    )
                    intermediate_after_sources.append((len(iterations_meta), after_fname, f32_after))
            else:
                mask_fname = "mask.png"
                after_fname = "after.jpg" if after_jpg is not None else None

            iterations_meta.append(
                {
                    "pass_index": int(it.pass_index or idx),
                    "mask_file": mask_fname,
                    "after_file": after_fname,
                    "detector": str(it.detector_name or detector_name)[:64],
                    "healer_method": str(it.healer_method or "")[:32],
                    "had_brush_edits": bool(it.had_brush_edits),
                    "used_eyedropper": bool(it.used_eyedropper),
                    "spots_detected": int(it.spots_detected),
                    "mask_coverage_pct": it_cov,
                    "mask_params": it.mask_params or {},
                }
            )
        mask_png = _encode_mask_png(cum_mask, out_w, out_h)
        mask_cov = round(100.0 * float(np.count_nonzero(cum_mask)) / max(1, out_h * out_w), 3)
        pass_count = len(valid_iters)
        cumulative_flag = multi
        eff_had_brush = bool(had_brush_edits or any(it.had_brush_edits for it in valid_iters))
        eff_used_eye = bool(used_eyedropper or any(it.used_eyedropper for it in valid_iters))
    else:
        mask_bin = _to_bin_target(full_mask_u8)
        mask_png = _encode_mask_png(mask_bin, out_w, out_h)
        mask_cov = round(100.0 * float(np.count_nonzero(mask_bin)) / max(1, out_h * out_w), 3)
        pass_count = 1
        cumulative_flag = False
        eff_had_brush = bool(had_brush_edits)
        eff_used_eye = bool(used_eyedropper)
        iterations_meta.append(
            {
                "pass_index": 1,
                "mask_file": "mask.png",
                "after_file": "after.jpg" if after_jpg is not None else None,
                "detector": detector_name[:64],
                "healer_method": "",
                "had_brush_edits": eff_had_brush,
                "used_eyedropper": eff_used_eye,
                "spots_detected": 0,
                "mask_coverage_pct": mask_cov,
                "mask_params": mask_params or {},
            }
        )

    orig_h, orig_w = before_rgb.shape[:2]

    meta = {
        "submission_id": sub_id,
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "app_version": __version__,
        "source": "in_app",
        "consent": {
            "accepted": True,
            "version": CONSENT_VERSION,
            "scope": "app_development_training_only",
        },
        "contributor": {
            "anonymous": bool(anonymous),
            "display_name": clean_name,
        },
        "image": {
            "original_resolution": [int(orig_w), int(orig_h)],
            "donated_resolution": [int(out_w), int(out_h)],
            "exif_stripped": True,
            "exif_stripped_all": bool(anonymous),
            "exif_stripped_except_owner": not bool(anonymous),
            "owner_exif_preserved": owner_exif is not None,
            "includes_after": after_jpg is not None,
        },
        "labels": {
            "scene_type": scene_type[:32],
            "water_type": water_type[:32],
            "backscatter_type": backscatter_type[:32],
            "tricky_elements": _sanitize_tricky_elements(tricky_elements),
            "rating": rating[:32],
            "detector": detector_name[:64],
            "had_brush_edits": eff_had_brush,
            "used_eyedropper": eff_used_eye,
            "mask_coverage_pct": mask_cov,
            "pass_count": pass_count,
            "cumulative_mask": cumulative_flag,
            "mask_params": mask_params or {},
            "notes": notes.strip()[:300],
        },
        "iterations": iterations_meta,
    }

    bundle = DonationBundle(
        submission_id=sub_id,
        before_jpg=before_jpg,
        mask_png=mask_png,
        after_jpg=after_jpg,
        meta=meta,
        width=out_w,
        height=out_h,
        extra_files=extra_files,
    )

    # Stay safely under Cloudflare Worker's 10 MB upload cap:
    # 1) lower intermediate JPEG quality; 2) drop oldest intermediate after JPEGs (masks are ALWAYS kept).
    if intermediate_after_sources and bundle.total_bytes > DONATE_UPLOAD_BUDGET_BYTES:
        for _, fname, f32_after in intermediate_after_sources:
            bundle.extra_files[fname] = (
                "image/jpeg",
                _encode_scrubbed_jpeg_exact(
                    f32_after, out_w, out_h, quality=74, owner_exif_bytes=owner_exif
                ),
            )
    if intermediate_after_sources and bundle.total_bytes > DONATE_UPLOAD_BUDGET_BYTES:
        for meta_idx, fname, _ in intermediate_after_sources:
            if bundle.total_bytes <= DONATE_UPLOAD_BUDGET_BYTES:
                break
            bundle.extra_files.pop(fname, None)
            bundle.meta["iterations"][meta_idx]["after_file"] = None

    return bundle


def build_external_pair_bundle(
    before_rgb: np.ndarray,
    after_rgb: np.ndarray,
    scene_type: str = "unspecified",
    water_type: str = "unspecified",
    backscatter_type: str = "unspecified",
    tricky_elements: Optional[Iterable[str]] = None,
    cleaned_with: str = "other",
    only_backscatter_removed: bool = True,
    notes: str = "",
    max_dim: int = DONATE_MAX_DIM,
    before_exif_bytes: Optional[bytes] = None,
    after_exif_bytes: Optional[bytes] = None,
    anonymous: bool = True,
    contributor_name: str = "",
) -> DonationBundle:
    """Build a resized training bundle from an externally cleaned Before/After pair.

    If ``anonymous`` is True, ALL EXIF metadata is stripped. If False, owner/copyright tags
    are preserved (while GPS & technical EXIF are stripped) and the contributor's name is
    included for the Thanks page.
    """
    bh, bw = before_rgb.shape[:2]
    ah, aw = after_rgb.shape[:2]

    ratio_b = bw / float(max(1, bh))
    ratio_a = aw / float(max(1, ah))
    rel_ratio_diff = abs(ratio_b - ratio_a) / max(ratio_b, ratio_a, 1e-6)
    if rel_ratio_diff > 0.03:
        raise ValueError(
            f"aspect_mismatch: Before ({bw}x{bh}) and After ({aw}x{ah}) have different aspect ratios"
        )

    # Target the smaller of the two resolutions (capped at max_dim) so neither photo is upscaled
    base_w, base_h = (bw, bh) if (bw * bh <= aw * ah) else (aw, ah)
    if max(base_w, base_h) > max_dim:
        scale = max_dim / float(max(base_w, base_h))
        out_w = max(1, int(round(base_w * scale)))
        out_h = max(1, int(round(base_h * scale)))
    else:
        out_w, out_h = base_w, base_h

    before_s = _resize_rgb(before_rgb, out_w, out_h)
    after_s = _resize_rgb(after_rgb, out_w, out_h)

    if float(np.max(np.abs(before_s - after_s))) < 1e-3:
        raise ValueError("identical_images: Before and After photos appear identical")

    diff_mask_u8, diff_info = derive_diff_mask(before_s, after_s)

    if anonymous:
        clean_name = ""
        owner_exif = None
        after_owner_exif = None
    else:
        clean_name = (
            _clean_display_name(contributor_name)
            or extract_owner_display_name(before_exif_bytes)
            or extract_owner_display_name(after_exif_bytes)
        )
        owner_exif = (
            extract_owner_only_exif(before_exif_bytes, fallback_artist=clean_name)
            or extract_owner_only_exif(after_exif_bytes, fallback_artist=clean_name)
        )
        after_owner_exif = extract_owner_only_exif(after_exif_bytes) or owner_exif

    sub_id = uuid.uuid4().hex
    before_jpg = _encode_scrubbed_jpeg_exact(
        before_s, out_w, out_h, quality=92, owner_exif_bytes=owner_exif
    )
    after_jpg = _encode_scrubbed_jpeg_exact(
        after_s, out_w, out_h, quality=92, owner_exif_bytes=after_owner_exif
    )
    mask_png = _encode_mask_png(diff_mask_u8, out_w, out_h)

    mask_cov = round(100.0 * float(np.count_nonzero(diff_mask_u8 > 127)) / max(1, out_h * out_w), 3)

    meta = {
        "submission_id": sub_id,
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "app_version": __version__,
        "source": "external_pair",
        "consent": {
            "accepted": True,
            "version": CONSENT_VERSION,
            "scope": "app_development_training_only",
        },
        "contributor": {
            "anonymous": bool(anonymous),
            "display_name": clean_name,
        },
        "image": {
            "original_resolution": [int(bw), int(bh)],
            "after_original_resolution": [int(aw), int(ah)],
            "donated_resolution": [int(out_w), int(out_h)],
            "exif_stripped": True,
            "exif_stripped_all": bool(anonymous),
            "exif_stripped_except_owner": not bool(anonymous),
            "owner_exif_preserved": (owner_exif is not None) or (after_owner_exif is not None),
            "includes_after": True,
        },
        "labels": {
            "scene_type": scene_type[:32],
            "water_type": water_type[:32],
            "backscatter_type": backscatter_type[:32],
            "tricky_elements": _sanitize_tricky_elements(tricky_elements),
            "rating": "external_clean",
            "cleaned_with": cleaned_with[:32],
            "only_backscatter_removed": bool(only_backscatter_removed),
            "detector": "external_pair",
            "had_brush_edits": False,
            "used_eyedropper": False,
            "mask_coverage_pct": mask_cov,
            "diff_mask_auto_derived": True,
            "tone_shift_detected": bool(diff_info["tone_shift_detected"]),
            "mask_params": diff_info,
            "notes": notes.strip()[:300],
        },
    }
    return DonationBundle(
        submission_id=sub_id,
        before_jpg=before_jpg,
        mask_png=mask_png,
        after_jpg=after_jpg,
        meta=meta,
        width=out_w,
        height=out_h,
    )


def fetch_thanks_contributors(timeout_s: float = 4.0) -> dict:
    """Load bundled contributors.json merged with live credited contributors from Worker GET /thanks."""
    merged: dict[str, dict] = {}

    bundled_path = Path(__file__).resolve().parent / "contributors.json"
    if bundled_path.exists():
        try:
            raw_local = json.loads(bundled_path.read_text(encoding="utf-8"))
            for item in raw_local.get("contributors", []):
                name = _clean_display_name(item.get("name") if isinstance(item, dict) else item)
                if name:
                    key = name.casefold()
                    cnt = int(item.get("count", 1)) if isinstance(item, dict) else 1
                    merged[key] = {"name": name, "count": max(1, cnt)}
        except Exception:
            pass

    live_ok = False
    thanks_url = get_thanks_url()
    if thanks_url:
        try:
            req = urllib.request.Request(
                thanks_url,
                method="GET",
                headers={"User-Agent": f"Girgir/{__version__}"},
            )
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            for item in data.get("contributors", []):
                name = _clean_display_name(item.get("name") if isinstance(item, dict) else item)
                if name:
                    key = name.casefold()
                    cnt = int(item.get("count", 1)) if isinstance(item, dict) else 1
                    if key in merged:
                        merged[key]["count"] = max(merged[key]["count"], cnt)
                    else:
                        merged[key] = {"name": name, "count": max(1, cnt)}
            live_ok = True
        except Exception:
            live_ok = False

    ordered = sorted(merged.values(), key=lambda x: (-int(x.get("count", 1)), x["name"].casefold()))
    return {
        "contributors": ordered,
        "live": live_ok,
        "total": len(ordered),
    }


def save_bundle_locally(bundle: DonationBundle, dest_dir: Optional[Path | str] = None) -> Path:
    """Save a donated training bundle as a clean .zip file locally."""
    out_dir = Path(dest_dir) if dest_dir is not None else get_submissions_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = "external" if bundle.meta.get("source") == "external_pair" else "donation"
    out_path = out_dir / f"{prefix}_{bundle.submission_id[:12]}.zip"
    out_path.write_bytes(bundle.to_zip_bytes())
    return out_path


def _encode_multipart(fields: dict[str, str], files: list[tuple[str, str, str, bytes]]) -> tuple[bytes, str]:
    """Zero-dependency multipart/form-data encoder for standard urllib upload."""
    boundary = f"----BackscatterDonate{uuid.uuid4().hex}"
    body = io.BytesIO()
    for name, val in fields.items():
        body.write(f"--{boundary}\r\n".encode())
        body.write(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        body.write(val.encode("utf-8"))
        body.write(b"\r\n")
    for field_name, filename, content_type, data in files:
        body.write(f"--{boundary}\r\n".encode())
        body.write(
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode()
        )
        body.write(f"Content-Type: {content_type}\r\n\r\n".encode())
        body.write(data)
        body.write(b"\r\n")
    body.write(f"--{boundary}--\r\n".encode())
    return body.getvalue(), f"multipart/form-data; boundary={boundary}"


def upload_donation_bundle(bundle: DonationBundle, endpoint_url: str, timeout_s: int = 45) -> dict:
    """Upload a scrubbed training bundle to the Cloudflare Worker collector endpoint."""
    url = endpoint_url.strip()
    if not url:
        raise ValueError("No collector endpoint URL configured (set BACKSCATTER_DONATE_URL)")

    files = [
        ("before", "before.jpg", "image/jpeg", bundle.before_jpg),
        ("mask", "mask.png", "image/png", bundle.mask_png),
    ]
    if bundle.after_jpg is not None:
        files.append(("after", "after.jpg", "image/jpeg", bundle.after_jpg))
    for fname, (ctype, raw) in bundle.extra_files.items():
        files.append((Path(fname).stem, fname, ctype, raw))

    payload, content_type = _encode_multipart(
        fields={"meta": json.dumps(bundle.meta)},
        files=files,
    )
    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": content_type,
            "User-Agent": f"BackscatterCleaner/{__version__}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        try:
            return json.loads(raw)
        except Exception:
            return {"status": "ok", "http_status": resp.status, "body": raw[:200]}
