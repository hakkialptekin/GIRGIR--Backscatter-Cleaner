"""FastAPI local Web Studio backend for interactive backscatter cleaning."""

from __future__ import annotations

import atexit
import base64
import io
import json
import os
import sys
import threading
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from fastapi import Body, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field

from . import __version__
from .detector import BaseDetector, ClassicalBackscatterDetector, DetectionResult, OnnxBackscatterDetector
from .donate import (
    DONATE_MAX_DIM,
    MAX_BUFFERED_PASSES,
    DonationBundle,
    DonationIteration,
    build_donation_bundle,
    build_external_pair_bundle,
    extract_owner_display_name,
    fetch_thanks_contributors,
    get_donate_url,
    upload_donation_bundle,
)
from .eyedropper import EyedropperSample, extract_spot_sample, match_similar_spots
from .feedback import (
    build_feedback_record,
    get_feedback_form_url,
    get_feedback_url,
    save_feedback_locally,
    send_feedback_remote,
)
from .healer import (
    DEFAULT_LAMA_PATH,
    DEFAULT_MODELS_DIR,
    BackscatterHealer,
    HealCancelledError,
    HealParams,
    download_lama_model,
    is_lama_available,
)
from .io_utils import (
    SUPPORTED_EXTS,
    ImageData,
    encode_preview_image,
    load_image,
    load_image_bytes,
    save_image,
    save_image_bytes,
)
from .mask_ops import MaskParams, MaskStats, build_mask
from .ort_utils import get_ort_acceleration_info
from .paths import get_data_root, get_web_dir, is_frozen
from .subject_protect import SubjectProtector, U2NETP_FILENAME
from .updater import (
    check_for_updates,
    download_update_artifact,
    launch_windows_self_update,
    select_update_asset,
)


WEB_DIR = get_web_dir()
PREVIEW_MAX_DIM = 2200


MAX_POST_HISTORY = 30


class SampleRequest(BaseModel):
    nx: float
    ny: float
    snap_radius_px: Optional[int] = None  # Zoom-aware snap radius in preview pixels (0 = exact click)
    negative: bool = False  # True for Shift+Click exclusion sample


class RestoreStrokeRequest(BaseModel):
    points: list[list[float]]  # Normalized [[nx, ny], ...]
    radius_norm: float
    feather_ratio: float = 0.25
    hardness: Optional[float] = Field(None, ge=0.0, le=1.0)


class TouchUpStrokeRequest(BaseModel):
    points: list[list[float]]  # Normalized [[nx, ny], ...]
    radius_norm: float
    method: str = "hybrid"
    grain_match: float = 0.7
    feather_sigma: float = 1.4
    hardness: Optional[float] = Field(None, ge=0.0, le=1.0)


class OpenLocalRequest(BaseModel):
    path: str
    detector: str = "classical"


class SaveLocalRequest(BaseModel):
    path: str
    fmt: str = "original"
    quality: int = Field(95, ge=70, le=100)


class MaskRequest(BaseModel):
    sensitivity: float = 0.55
    min_spot_area: int = 3
    max_spot_area: int = 18000
    roundness: float = 0.25
    max_bg_brightness: float = 0.88
    halo_px: int = 3
    adaptive_halo: bool = True
    protect_mask_b64: Optional[str] = None
    add_mask_b64: Optional[str] = None
    # Eyedropper similarity matching controls
    use_eyedropper: bool = False
    eyedropper_combine_auto: bool = False
    eyedropper_tolerance: float = 0.45


class HealRequest(MaskRequest):
    method: str = "hybrid"
    grain_match: float = 0.7
    feather_sigma: float = 1.4


class SaveMaskLocalRequest(MaskRequest):
    path: str


class AutoProtectRequest(BaseModel):
    threshold: float = 0.5
    dilate_px: int = 2


class DonateRequest(MaskRequest):
    consent_accepted: bool = False
    include_after: bool = False
    scene_type: str = "unspecified"
    water_type: str = "unspecified"
    backscatter_type: str = "unspecified"
    tricky_elements: list[str] = Field(default_factory=list)
    rating: str = "unspecified"
    notes: str = ""
    anonymous: bool = True
    contributor_name: str = ""
    mode: str = "upload"  # Server upload only


class FeedbackRequest(MaskRequest):
    session_id: Optional[str] = None
    category: str = "bug"  # bug | quality | feature | other
    message: str = ""
    contact: str = ""
    include_diagnostics: bool = True
    attach_photo: bool = False
    lang: str = "tr"
    healer: str = "hybrid"


class ClientHeartbeatRequest(BaseModel):
    client_id: str = ""


class ClientLifecycle:
    """Thread-safe tracker for connected Studio browser windows/tabs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clients: dict[str, float] = {}
        self._ever_connected: bool = False
        self._last_disconnect: Optional[float] = None
        self._last_activity: float = time.monotonic()

    @staticmethod
    def _normalize_id(client_id: str) -> str:
        cid = (client_id or "").strip()[:128]
        return cid or "default"

    def note_page_request(self) -> None:
        now = time.monotonic()
        with self._lock:
            self._ever_connected = True
            self._last_activity = now

    def heartbeat(self, client_id: str) -> None:
        cid = self._normalize_id(client_id)
        now = time.monotonic()
        with self._lock:
            self._clients[cid] = now
            self._ever_connected = True
            self._last_disconnect = None
            self._last_activity = now

    def goodbye(self, client_id: str) -> None:
        cid = self._normalize_id(client_id)
        now = time.monotonic()
        with self._lock:
            self._clients.pop(cid, None)
            self._last_activity = now
            if not self._clients:
                self._last_disconnect = now

    def snapshot(self, stale_s: float = 120.0, now: Optional[float] = None) -> dict:
        t = time.monotonic() if now is None else now
        with self._lock:
            stale_keys = [cid for cid, seen in self._clients.items() if (t - seen) > stale_s]
            for cid in stale_keys:
                self._clients.pop(cid, None)
            if stale_keys and not self._clients and self._last_disconnect is None:
                self._last_disconnect = t
            return {
                "ever_connected": self._ever_connected,
                "active_clients": len(self._clients),
                "last_disconnect": self._last_disconnect,
                "last_activity": self._last_activity,
            }


@dataclass
class AutoProtectJobState:
    state: str = "idle"  # idle | running | done | error
    stage: str = ""
    started_at: float = 0.0
    png_bytes: Optional[bytes] = None
    coverage_pct: float = 0.0
    elapsed_ms: float = 0.0
    error: Optional[str] = None


@dataclass
class HealJobState:
    state: str = "idle"  # idle | running | done | cancelled | error
    stage: str = ""
    current: int = 0
    total: int = 0
    started_at: float = 0.0
    result: Optional[dict] = None
    error: Optional[str] = None
    cancel_event: threading.Event = field(default_factory=threading.Event)


@dataclass
class PostEditDiff:
    y0: int
    y1: int
    x0: int
    x1: int
    before_patch: np.ndarray
    after_patch: np.ndarray
    kind: str  # "restore" | "touchup"


@dataclass
class PhotoSession:
    session_id: str
    filename: str
    image: ImageData
    detection: DetectionResult
    preview_width: int
    preview_height: int
    preview_scale: float
    preview_rgb: np.ndarray
    preview_prob: np.ndarray
    preview_bg: np.ndarray
    preview_sigma: Optional[np.ndarray]
    original_preview_bytes: bytes
    source_path: Optional[Path] = None
    samples: list[EyedropperSample] = field(default_factory=list)
    negative_samples: list[EyedropperSample] = field(default_factory=list)
    cleaned_rgb: Optional[np.ndarray] = None
    cleaned_preview_bytes: Optional[bytes] = None
    working_rgb: Optional[np.ndarray] = None
    working_preview_bytes: Optional[bytes] = None
    pass_count: int = 1
    last_full_mask: Optional[np.ndarray] = None
    post_undo_stack: list[PostEditDiff] = field(default_factory=list)
    post_redo_stack: list[PostEditDiff] = field(default_factory=list)
    heal_job: HealJobState = field(default_factory=HealJobState)
    auto_protect_job: AutoProtectJobState = field(default_factory=AutoProtectJobState)
    pass_history: list[DonationIteration] = field(default_factory=list)
    current_pass_iteration: Optional[DonationIteration] = None
    created_at: float = field(default_factory=time.time)

    def clear_iteration_buffer(self) -> None:
        """Delete all buffered multi-pass masks and intermediate results."""
        self.pass_history.clear()
        self.current_pass_iteration = None
        self.last_full_mask = None


def _compact_for_buffer(rgb_f32: np.ndarray, max_dim: int = DONATE_MAX_DIM) -> np.ndarray:
    """Downscale float32 RGB image to <= max_dim uint8 RGB for compact in-memory pass buffering."""
    h, w = rgb_f32.shape[:2]
    arr = np.clip(rgb_f32, 0.0, 1.0)
    if max(h, w) > max_dim:
        scale = max_dim / float(max(h, w))
        nw = max(1, int(round(w * scale)))
        nh = max(1, int(round(h * scale)))
        arr = cv2.resize(arr, (nw, nh), interpolation=cv2.INTER_AREA)
    return np.round(np.clip(arr, 0.0, 1.0) * 255.0).astype(np.uint8)


def _compact_mask_for_buffer(mask_u8: np.ndarray, max_dim: int = DONATE_MAX_DIM) -> np.ndarray:
    """Downscale binary mask to <= max_dim uint8 (0/255) for compact in-memory pass buffering."""
    h, w = mask_u8.shape[:2]
    if max(h, w) > max_dim:
        scale = max_dim / float(max(h, w))
        nw = max(1, int(round(w * scale)))
        nh = max(1, int(round(h * scale)))
        resized = cv2.resize(mask_u8, (nw, nh), interpolation=cv2.INTER_NEAREST)
    else:
        resized = mask_u8
    return (resized > 127).astype(np.uint8) * 255


def _active_input_rgb(sess: PhotoSession) -> np.ndarray:
    """Return the active source image for detection/sampling/healing (supports 2nd-pass cleaning)."""
    return sess.working_rgb if sess.working_rgb is not None else sess.image.rgb


def _decode_b64_mask(b64_str: Optional[str]) -> Optional[np.ndarray]:
    if not b64_str:
        return None
    if "," in b64_str:
        b64_str = b64_str.split(",", 1)[1]
    raw = base64.b64decode(b64_str)
    with Image.open(io.BytesIO(raw)) as im:
        if im.mode == "RGBA":
            arr = np.asarray(im)
            return arr[:, :, 3]
        return np.asarray(im.convert("L"))


def _mask_to_red_overlay_png(mask_u8: np.ndarray) -> bytes:
    """Encode binary uint8 mask (0/255) as a compact transparent red rubylith PNG."""
    h, w = mask_u8.shape[:2]
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    active = mask_u8 > 127
    rgba[active, 0] = 255
    rgba[active, 1] = 56
    rgba[active, 2] = 76
    rgba[active, 3] = 205
    buf = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG", compress_level=1)
    return buf.getvalue()


def _mask_to_green_protect_png(mask_u8: np.ndarray) -> bytes:
    """Encode binary uint8 mask (0/255) as editable green protectCanvas RGBA PNG."""
    h, w = mask_u8.shape[:2]
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    active = mask_u8 > 127
    rgba[active, 0] = 52
    rgba[active, 1] = 211
    rgba[active, 2] = 153
    rgba[active, 3] = 255
    buf = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG", compress_level=1)
    return buf.getvalue()


def _discover_detectors() -> list[dict]:
    items = [
        {
            "id": "classical",
            "label": "Classical Multi-Scale (No ML)",
            "kind": "classical",
        }
    ]
    if DEFAULT_MODELS_DIR.exists():
        for p in sorted(DEFAULT_MODELS_DIR.glob("*.onnx")):
            if p.name.lower() in (DEFAULT_LAMA_PATH.name.lower(), U2NETP_FILENAME.lower()):
                continue
            items.append(
                {
                    "id": str(p),
                    "label": f"ONNX AI: {p.stem}",
                    "kind": "onnx",
                }
            )
    return items


def _build_preview_maps(
    det_res: DetectionResult, pw: int, ph: int, scale: float
) -> tuple[np.ndarray, np.ndarray, Optional[np.ndarray]]:
    if scale >= 1.0:
        return det_res.prob_map, det_res.bg_luma, det_res.local_sigma
    p_prob = cv2.resize(det_res.prob_map, (pw, ph), interpolation=cv2.INTER_LINEAR)
    p_prob_max = cv2.resize(
        cv2.dilate(det_res.prob_map, np.ones((3, 3), np.uint8)),
        (pw, ph),
        interpolation=cv2.INTER_AREA,
    )
    p_prob = np.maximum(p_prob, p_prob_max * 0.90).astype(np.float32)
    p_bg = cv2.resize(det_res.bg_luma, (pw, ph), interpolation=cv2.INTER_AREA)
    p_sig = (
        cv2.resize(det_res.local_sigma, (pw, ph), interpolation=cv2.INTER_AREA)
        if det_res.local_sigma is not None
        else None
    )
    return p_prob, p_bg, p_sig


def _rasterize_stroke_roi(
    h: int,
    w: int,
    points: list[list[float]],
    radius_norm: float,
    pad_px: int,
) -> Optional[tuple[int, int, int, int, np.ndarray, int]]:
    """Rasterize a normalized brush polyline onto a tight padded ROI uint8 mask (0/255)."""
    valid_pts: list[tuple[int, int]] = []
    for pt in points:
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            continue
        nx = float(np.clip(float(pt[0]), 0.0, 1.0))
        ny = float(np.clip(float(pt[1]), 0.0, 1.0))
        px = int(np.clip(round(nx * max(0, w - 1)), 0, max(0, w - 1)))
        py = int(np.clip(round(ny * max(0, h - 1)), 0, max(0, h - 1)))
        valid_pts.append((px, py))

    if not valid_pts:
        return None

    full_r = max(2, int(round(float(np.clip(radius_norm, 0.0005, 0.25)) * max(w, h))))
    xs = [p[0] for p in valid_pts]
    ys = [p[1] for p in valid_pts]
    pad = full_r + max(0, int(pad_px))
    x0 = max(0, min(xs) - pad)
    y0 = max(0, min(ys) - pad)
    x1 = min(w, max(xs) + pad + 1)
    y1 = min(h, max(ys) + pad + 1)
    if x1 <= x0 or y1 <= y0:
        return None

    mask = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
    local_pts = [(p[0] - x0, p[1] - y0) for p in valid_pts]
    if len(local_pts) == 1:
        cv2.circle(mask, local_pts[0], full_r, 255, -1)
    else:
        for i in range(len(local_pts) - 1):
            cv2.line(mask, local_pts[i], local_pts[i + 1], 255, thickness=full_r * 2, lineType=cv2.LINE_AA)
            cv2.circle(mask, local_pts[i + 1], full_r, 255, -1)
        cv2.circle(mask, local_pts[0], full_r, 255, -1)
    _, mask = cv2.threshold(mask, 127, 255, cv2.THRESH_BINARY)
    return x0, y0, x1, y1, mask, full_r


def _resolve_export_target(fmt: str) -> tuple[Optional[str], Optional[int]]:
    if fmt == "tiff16":
        return "TIFF", 16
    if fmt == "png16":
        return "PNG", 16
    if fmt == "png":
        return "PNG", 8
    if fmt == "jpeg":
        return "JPEG", 8
    return None, None


MAX_RECENT_FILES = 10
_RECENT_LOCK = threading.Lock()


def _recent_files_path() -> Path:
    return get_data_root() / "recent_photos.json"


def _make_recent_thumb_b64(rgb_f32: np.ndarray) -> str:
    """Create a tiny embedded JPEG thumbnail (max dim 72px) for the Recent Photos menu."""
    try:
        raw = encode_preview_image(rgb_f32, max_dim=72, fmt="JPEG", quality=72)
        return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
    except Exception:
        return ""


def _norm_path_key(path_str: str) -> str:
    norm = os.path.normpath(path_str)
    return norm.lower() if sys.platform == "win32" else norm


def _read_recent_raw() -> list[dict]:
    p = _recent_files_path()
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_recent_raw(items: list[dict]) -> None:
    p = _recent_files_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def _record_recent_file(path: Path, img: ImageData) -> None:
    """Persistently record a locally opened photo (most recent first, capped at 10)."""
    try:
        resolved = path.resolve()
        key = _norm_path_key(str(resolved))
        entry = {
            "path": str(resolved),
            "filename": resolved.name,
            "parent_dir": str(resolved.parent),
            "width": img.width,
            "height": img.height,
            "bit_depth": img.bit_depth,
            "format": img.source_format,
            "opened_at": time.time(),
            "thumb_b64": _make_recent_thumb_b64(img.rgb),
        }
        with _RECENT_LOCK:
            existing = _read_recent_raw()
            filtered = [
                it for it in existing
                if isinstance(it, dict) and it.get("path") and _norm_path_key(str(it["path"])) != key
            ]
            updated = [entry] + filtered
            _write_recent_raw(updated[:MAX_RECENT_FILES])
    except Exception:
        pass


def _load_recent_files() -> list[dict]:
    """Return existing recent photos from disk, pruning deleted files automatically."""
    with _RECENT_LOCK:
        raw = _read_recent_raw()
        valid: list[dict] = []
        pruned = False
        for it in raw:
            if not isinstance(it, dict) or not it.get("path"):
                pruned = True
                continue
            try:
                if Path(str(it["path"])).is_file():
                    valid.append(it)
                else:
                    pruned = True
            except Exception:
                pruned = True
        if pruned:
            try:
                _write_recent_raw(valid[:MAX_RECENT_FILES])
            except Exception:
                pass
        return valid[:MAX_RECENT_FILES]


def _build_restore_alpha(
    roi_mask: np.ndarray,
    full_r: int,
    hardness: Optional[float],
    feather_ratio: float,
) -> np.ndarray:
    """Build float32 alpha mask [0,1] for Restore brush.

    When ``hardness`` (0..1) is supplied, uses an exact C1 smoothstep ramp from
    the stroke's Euclidean distance transform so 100% is a crisp 1-px edge and
    0% feathers smoothly across the full radius without leaking past the cursor.
    """
    bin_u8 = (roi_mask > 127).astype(np.uint8)
    if hardness is not None:
        h_val = float(np.clip(hardness, 0.0, 1.0))
        dist = cv2.distanceTransform(bin_u8, cv2.DIST_L2, 5)
        feather_px = max(1.0, float(full_r) * (1.0 - h_val))
        t = np.clip(dist / feather_px, 0.0, 1.0)
        return (t * t * (3.0 - 2.0 * t)).astype(np.float32)

    feather_sigma = float(np.clip(full_r * feather_ratio, 1.2, 12.0))
    alpha = bin_u8.astype(np.float32)
    if feather_sigma > 0.1:
        alpha = cv2.GaussianBlur(alpha, (0, 0), sigmaX=feather_sigma, sigmaY=feather_sigma)
        alpha = np.clip(alpha, 0.0, 1.0)
    return alpha


def _compute_session_mask(
    sess: PhotoSession,
    req: MaskRequest,
    full_res: bool,
) -> tuple[np.ndarray, MaskStats, Optional[np.ndarray]]:
    """Compute either preview-res or full-res mask supporting Auto + Eyedropper Sample Match."""
    prot = _decode_b64_mask(req.protect_mask_b64)
    add = _decode_b64_mask(req.add_mask_b64)

    s = 1.0 if full_res else sess.preview_scale
    area_scale = s * s
    halo_scaled = max(0, int(round(req.halo_px * s))) if req.halo_px > 0 else 0

    use_samples = bool(req.use_eyedropper and len(sess.samples) > 0)
    run_auto = (not use_samples) or bool(req.eyedropper_combine_auto)

    auto_mask: Optional[np.ndarray] = None
    auto_stats: Optional[MaskStats] = None
    if run_auto:
        params = MaskParams(
            sensitivity=req.sensitivity,
            min_spot_area=max(1, int(round(req.min_spot_area * area_scale))),
            max_spot_area=max(4, int(round(req.max_spot_area * area_scale))),
            roundness=req.roundness,
            max_bg_brightness=req.max_bg_brightness,
            halo_px=halo_scaled,
            adaptive_halo=req.adaptive_halo,
        )
        prob_arr = sess.detection.prob_map if full_res else sess.preview_prob
        bg_arr = sess.detection.bg_luma if full_res else sess.preview_bg
        auto_mask, auto_stats = build_mask(
            prob_arr,
            bg_arr,
            params,
            protect_mask=prot,
            add_mask=add,
        )

    sample_mask: Optional[np.ndarray] = None
    sample_stats: Optional[MaskStats] = None
    if use_samples:
        rgb_arr = _active_input_rgb(sess) if full_res else sess.preview_rgb
        sig_arr = sess.detection.local_sigma if full_res else sess.preview_sigma
        sample_mask, sample_stats = match_similar_spots(
            rgb_arr,
            sess.samples,
            tolerance=req.eyedropper_tolerance,
            halo_px=halo_scaled,
            roundness=req.roundness,
            scale_to_full=s,
            local_sigma_work=sig_arr,
            protect_mask=prot,
            add_mask=add,
            negative_samples=sess.negative_samples or None,
        )

    if auto_mask is not None and sample_mask is not None:
        merged = cv2.bitwise_or(auto_mask, sample_mask)
        if prot is not None:
            h, w = merged.shape[:2]
            prot_r = cv2.resize(prot, (w, h), interpolation=cv2.INTER_NEAREST) if prot.shape[:2] != (h, w) else prot
            merged[prot_r > 127] = 0
        n_cc, _ = cv2.connectedComponents(merged, connectivity=8)
        m_px = int(np.count_nonzero(merged))
        cov = round(100.0 * m_px / max(1, merged.shape[0] * merged.shape[1]), 3)
        return merged, MaskStats(spot_count=max(0, n_cc - 1), mask_pixels=m_px, coverage_pct=cov), prot

    if sample_mask is not None and sample_stats is not None:
        return sample_mask, sample_stats, prot

    assert auto_mask is not None and auto_stats is not None
    return auto_mask, auto_stats, prot


def create_app(initial_file: Optional[Path | str] = None) -> FastAPI:
    sessions: dict[str, PhotoSession] = {}

    def clear_all_session_buffers() -> None:
        for s in list(sessions.values()):
            s.clear_iteration_buffer()
        sessions.clear()

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        try:
            yield
        finally:
            clear_all_session_buffers()

    atexit.register(clear_all_session_buffers)
    app = FastAPI(
        title="Gırgır — Underwater Backscatter Studio",
        version=__version__,
        lifespan=_lifespan,
    )
    app.state.clear_session_buffers = clear_all_session_buffers
    detectors_cache: dict[str, BaseDetector] = {"classical": ClassicalBackscatterDetector()}
    healer = BackscatterHealer(DEFAULT_LAMA_PATH)
    subject_protector = SubjectProtector()

    download_state = {
        "downloading": False,
        "downloaded_bytes": 0,
        "total_bytes": 0,
        "error": None,
    }
    download_lock = threading.Lock()
    startup_lock = threading.Lock()
    lifecycle = ClientLifecycle()

    def has_active_jobs() -> bool:
        with download_lock:
            if download_state["downloading"]:
                return True
        return any(
            s.heal_job.state == "running" or s.auto_protect_job.state == "running"
            for s in list(sessions.values())
        )

    app.state.lifecycle = lifecycle
    app.state.has_active_jobs = has_active_jobs
    app.state.request_shutdown = None
    app.state.native_desktop = False
    app.state.initial_file = str(Path(initial_file).resolve()) if initial_file else ""

    update_state = {
        "state": "idle",  # idle | downloading | applying | error
        "downloaded_bytes": 0,
        "total_bytes": 0,
        "target_version": "",
        "error": None,
    }
    update_lock = threading.Lock()

    def get_detector(detector_id: str) -> BaseDetector:
        if detector_id not in detectors_cache:
            if detector_id == "classical":
                detectors_cache[detector_id] = ClassicalBackscatterDetector()
            else:
                detectors_cache[detector_id] = OnnxBackscatterDetector(detector_id)
        return detectors_cache[detector_id]

    def _run_heal_core(
        sess: PhotoSession,
        req: HealRequest,
        progress_cb=None,
        cancel_event: Optional[threading.Event] = None,
    ) -> dict:
        t0 = time.perf_counter()
        if progress_cb:
            progress_cb(0, 1, "Building full-resolution mask…")

        full_mask, m_stats, prot = _compute_session_mask(sess, req, full_res=True)
        sess.last_full_mask = full_mask

        h_params = HealParams(
            method=req.method,
            grain_match=req.grain_match,
            feather_sigma=req.feather_sigma,
        )
        cleaned_rgb, h_stats = healer.heal(
            _active_input_rgb(sess),
            full_mask,
            params=h_params,
            protect_mask=prot,
            local_sigma=sess.detection.local_sigma,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        sess.cleaned_rgb = cleaned_rgb
        sess.current_pass_iteration = DonationIteration(
            pass_index=sess.pass_count,
            mask_u8=_compact_mask_for_buffer(full_mask),
            after_rgb=None,  # Captured lazily on commit-pass or donate so post-clean retouches are included
            detector_name=sess.detection.detector_name,
            healer_method=h_stats.method_used,
            had_brush_edits=bool(req.protect_mask_b64 or req.add_mask_b64),
            used_eyedropper=bool(req.use_eyedropper and len(sess.samples) > 0),
            spots_detected=int(m_stats.spot_count),
            mask_params={
                "sensitivity": req.sensitivity,
                "min_spot_area": req.min_spot_area,
                "max_spot_area": req.max_spot_area,
                "roundness": req.roundness,
                "max_bg_brightness": req.max_bg_brightness,
                "halo_px": req.halo_px,
                "eyedropper_tolerance": req.eyedropper_tolerance,
            },
        )
        sess.post_undo_stack.clear()
        sess.post_redo_stack.clear()
        sess.cleaned_preview_bytes = encode_preview_image(
            cleaned_rgb, max_dim=PREVIEW_MAX_DIM, fmt="JPEG", quality=94
        )
        heal_s = round(time.perf_counter() - t0, 2)

        return {
            "healer": h_stats.method_used,
            "spots_detected": m_stats.spot_count,
            "coverage_pct": m_stats.coverage_pct,
            "patches_processed": h_stats.patches_processed,
            "lama_patches": h_stats.lama_patches,
            "telea_patches": h_stats.telea_patches,
            "pixels_healed": h_stats.pixels_healed,
            "heal_s": heal_s,
            "can_undo": False,
            "can_redo": False,
            "cleaned_url": f"/api/session/{sess.session_id}/cleaned?t={int(time.time() * 1000)}",
        }

    def _create_session_from_image(
        img: ImageData,
        filename: str,
        detector: str,
        t0: float,
    ) -> dict:
        try:
            det = get_detector(detector)
            det_res = det.detect(img.rgb)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Detection failed: {exc}")
        detect_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        max_dim = max(img.width, img.height)
        if max_dim > PREVIEW_MAX_DIM:
            scale = PREVIEW_MAX_DIM / float(max_dim)
            pw = max(1, int(round(img.width * scale)))
            ph = max(1, int(round(img.height * scale)))
            p_rgb = cv2.resize(img.rgb, (pw, ph), interpolation=cv2.INTER_AREA).astype(np.float32)
        else:
            scale = 1.0
            pw, ph = img.width, img.height
            p_rgb = img.rgb

        p_prob, p_bg, p_sig = _build_preview_maps(det_res, pw, ph, scale)
        orig_preview = encode_preview_image(img.rgb, max_dim=PREVIEW_MAX_DIM, fmt="JPEG", quality=93)

        # Clear iteration buffers from previous photo(s) whenever a new photo is opened
        for old_sess in list(sessions.values()):
            old_sess.clear_iteration_buffer()
        sessions.clear()

        sid = uuid.uuid4().hex[:12]
        sessions[sid] = PhotoSession(
            session_id=sid,
            filename=filename,
            image=img,
            detection=det_res,
            preview_width=pw,
            preview_height=ph,
            preview_scale=scale,
            preview_rgb=p_rgb,
            preview_prob=p_prob,
            preview_bg=p_bg,
            preview_sigma=p_sig,
            original_preview_bytes=orig_preview,
            source_path=img.source_path,
        )
        if "PYTEST_CURRENT_TEST" not in os.environ:
            healer.warmup_lama_async()
            subject_protector.warmup_async()

        src_path = str(img.source_path) if img.source_path else ""
        src_dir = str(img.source_path.parent) if img.source_path else ""
        return {
            "session_id": sid,
            "filename": filename,
            "source_path": src_path,
            "source_dir": src_dir,
            "width": img.width,
            "height": img.height,
            "preview_width": pw,
            "preview_height": ph,
            "bit_depth": img.bit_depth,
            "format": img.source_format,
            "detector": det_res.detector_name,
            "detect_ms": detect_ms,
            "detected_owner": extract_owner_display_name(img.exif_bytes),
            "original_url": f"/api/session/{sid}/original",
        }

    def _push_post_diff(sess: PhotoSession, diff: PostEditDiff) -> None:
        sess.post_undo_stack.append(diff)
        if len(sess.post_undo_stack) > MAX_POST_HISTORY:
            sess.post_undo_stack.pop(0)
        sess.post_redo_stack.clear()

    @app.get("/api/status")
    def api_status():
        accel = get_ort_acceleration_info()
        return {
            "app_version": __version__,
            "lama_available": is_lama_available(DEFAULT_LAMA_PATH),
            "lama_path": str(DEFAULT_LAMA_PATH),
            "subject_protect_available": subject_protector.available,
            "ort_provider": accel["provider"],
            "gpu_active": accel["gpu_active"],
            "gpu_device": accel["device_name"],
            "native_desktop": bool(getattr(app.state, "native_desktop", False)),
            "downloading": download_state["downloading"],
            "downloaded_bytes": download_state["downloaded_bytes"],
            "total_bytes": download_state["total_bytes"],
            "download_error": download_state["error"],
            "donate_upload_configured": bool(get_donate_url()),
            "feedback_remote_configured": bool(get_feedback_url()),
            "feedback_form_url": get_feedback_form_url(),
            "detectors": _discover_detectors(),
        }

    @app.get("/api/startup-file")
    def api_startup_file():
        """Return and clear the one-shot startup image file path passed via CLI / Open With."""
        with startup_lock:
            path = str(getattr(app.state, "initial_file", "") or "")
            app.state.initial_file = ""
        return {"path": path, "launched_from_arg": bool(path)}

    @app.get("/api/recent-files")
    def api_recent_files():
        """Return up to 10 recently opened local photos (auto-pruning missing files)."""
        return {"items": _load_recent_files()}

    @app.post("/api/recent-files/clear")
    def api_recent_files_clear():
        with _RECENT_LOCK:
            try:
                _write_recent_raw([])
            except Exception:
                pass
        return {"items": []}

    @app.post("/api/client/heartbeat")
    def api_client_heartbeat(
        req: Optional[ClientHeartbeatRequest] = Body(default=None),
        client_id: str = Query(""),
    ):
        cid = (req.client_id if req is not None else "") or client_id
        lifecycle.heartbeat(cid)
        return {"ok": True}

    @app.post("/api/client/goodbye")
    def api_client_goodbye(client_id: str = Query("")):
        lifecycle.goodbye(client_id or "default")
        return {"ok": True}

    @app.get("/api/update/check")
    def api_update_check():
        """Non-blocking GitHub Releases update check for the Studio banner."""
        return check_for_updates()

    @app.get("/api/update/status")
    def api_update_status():
        with update_lock:
            return dict(update_state)

    @app.post("/api/update/install")
    def api_update_install():
        """Download and silently apply an in-place Windows update, then relaunch Gırgır."""
        if not (is_frozen() and sys.platform == "win32"):
            raise HTTPException(
                status_code=400,
                detail="In-app self-update is only available in the installed Windows app.",
            )

        with update_lock:
            if update_state["state"] in ("downloading", "verifying", "applying"):
                return {"status": update_state["state"]}
            update_state["state"] = "downloading"
            update_state["downloaded_bytes"] = 0
            update_state["total_bytes"] = 0
            update_state["target_version"] = ""
            update_state["error"] = None

        def _trigger_shutdown() -> None:
            fn = getattr(app.state, "request_shutdown", None)
            if callable(fn):
                fn()
            else:
                os._exit(0)

        def _update_worker() -> None:
            try:
                info = check_for_updates()
                if not info.get("update_available"):
                    raise RuntimeError("No newer update is currently available.")
                kind, dl_url = select_update_asset(info)
                ver = str(info.get("latest_version") or "latest")
                with update_lock:
                    update_state["target_version"] = ver

                updates_dir = get_data_root() / "updates"
                filename = f"Girgir-Setup-{ver}.exe" if kind == "installer" else f"Girgir-v{ver}-Portable.zip"
                dest = updates_dir / filename

                def _cb(done: int, total: int) -> None:
                    with update_lock:
                        update_state["downloaded_bytes"] = done
                        update_state["total_bytes"] = total

                download_update_artifact(dl_url, dest, kind, progress_cb=_cb)
                with update_lock:
                    update_state["state"] = "applying"
                launch_windows_self_update(dest, kind)
                threading.Timer(0.7, _trigger_shutdown).start()
            except Exception as exc:
                with update_lock:
                    update_state["state"] = "error"
                    update_state["error"] = str(exc)

        threading.Thread(target=_update_worker, daemon=True).start()
        return {"status": "started"}

    @app.get("/api/thanks")
    def api_thanks():
        """Return list of credited photographers who contributed to Gırgır's development."""
        return fetch_thanks_contributors()

    @app.post("/api/model/download")
    def api_download_lama():
        if is_lama_available(DEFAULT_LAMA_PATH):
            return {"status": "ready"}
        with download_lock:
            if download_state["downloading"]:
                return {"status": "downloading"}
            download_state["downloading"] = True
            download_state["downloaded_bytes"] = 0
            download_state["total_bytes"] = 0
            download_state["error"] = None

        def _worker():
            try:
                def _cb(done: int, total: int):
                    download_state["downloaded_bytes"] = done
                    download_state["total_bytes"] = total

                download_lama_model(DEFAULT_LAMA_PATH, progress_cb=_cb)
            except Exception as exc:
                download_state["error"] = str(exc)
            finally:
                download_state["downloading"] = False

        threading.Thread(target=_worker, daemon=True).start()
        return {"status": "started"}

    @app.post("/api/upload")
    async def api_upload(
        file: UploadFile = File(...),
        detector: str = Form("classical"),
    ):
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="Empty upload")

        t0 = time.perf_counter()
        fname = file.filename or "photo.png"
        try:
            img = load_image_bytes(raw, filename=fname)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not decode image: {exc}")

        return _create_session_from_image(img, fname, detector, t0)

    @app.post("/api/open-local")
    def api_open_local(req: OpenLocalRequest):
        """Open a photo directly from disk (avoids HTTP upload buffering on large 16-bit TIFFs)."""
        raw_path = (req.path or "").strip()
        if not raw_path:
            raise HTTPException(status_code=400, detail="Missing file path")
        p = Path(raw_path).expanduser()
        if not p.is_file():
            raise HTTPException(status_code=404, detail=f"File not found: {p}")
        if p.suffix.lower() not in SUPPORTED_EXTS:
            raise HTTPException(status_code=400, detail=f"Unsupported file format: {p.suffix}")

        t0 = time.perf_counter()
        try:
            img = load_image(p)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not decode image: {exc}")

        _record_recent_file(p, img)
        return _create_session_from_image(img, p.name, req.detector, t0)

    @app.post("/api/session/{sid}/sample")
    def api_add_sample(sid: str, req: SampleRequest):
        """Sample a clicked backscatter point (or Shift+Click negative exclusion) with Eyedropper."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")

        sample_id = uuid.uuid4().hex[:8]
        full_snap = None
        if req.snap_radius_px is not None:
            full_snap = max(0, int(round(req.snap_radius_px / max(0.05, sess.preview_scale))))
        samp = extract_spot_sample(
            _active_input_rgb(sess),
            nx=float(np.clip(req.nx, 0.0, 1.0)),
            ny=float(np.clip(req.ny, 0.0, 1.0)),
            sample_id=sample_id,
            local_sigma_map=sess.detection.local_sigma,
            snap_radius_px=full_snap,
            negative=req.negative,
        )
        if req.negative:
            sess.negative_samples.append(samp)
        else:
            sess.samples.append(samp)
        return {
            "sample": samp.to_dict(),
            "samples": [s.to_dict() for s in sess.samples],
            "negative_samples": [s.to_dict() for s in sess.negative_samples],
        }

    @app.delete("/api/session/{sid}/samples/{sample_id}")
    def api_delete_sample(sid: str, sample_id: str):
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        sess.samples = [s for s in sess.samples if s.id != sample_id]
        sess.negative_samples = [s for s in sess.negative_samples if s.id != sample_id]
        return {
            "samples": [s.to_dict() for s in sess.samples],
            "negative_samples": [s.to_dict() for s in sess.negative_samples],
        }

    @app.post("/api/session/{sid}/samples/clear")
    def api_clear_samples(sid: str):
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        sess.samples.clear()
        sess.negative_samples.clear()
        return {"samples": [], "negative_samples": []}

    @app.post("/api/session/{sid}/redetect")
    def api_redetect(sid: str, detector: str = Query("classical")):
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")

        t0 = time.perf_counter()
        try:
            det = get_detector(detector)
            det_res = det.detect(_active_input_rgb(sess))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Detection failed: {exc}")

        sess.detection = det_res
        sess.preview_prob, sess.preview_bg, sess.preview_sigma = _build_preview_maps(
            det_res, sess.preview_width, sess.preview_height, sess.preview_scale
        )
        return {
            "detector": det_res.detector_name,
            "detect_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }

    @app.get("/api/session/{sid}/original")
    def api_original(sid: str):
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        return Response(content=sess.original_preview_bytes, media_type="image/jpeg")

    @app.get("/api/session/{sid}/working")
    def api_working(sid: str):
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        data = sess.working_preview_bytes if sess.working_preview_bytes is not None else sess.original_preview_bytes
        return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.post("/api/session/{sid}/commit-pass")
    def api_commit_pass(sid: str, detector: str = Query("classical")):
        """Promote the cleaned result as input for a 2nd detection/heal pass.

        Preserves ``sess.image`` untouched so Split Compare, Restore Brush, and
        before/after donation always reference the true original photo.
        """
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        if sess.cleaned_rgb is None:
            raise HTTPException(status_code=400, detail="Run Heal before starting a 2nd pass")
        if sess.heal_job.state == "running":
            sess.heal_job.cancel_event.set()

        t0 = time.perf_counter()
        # Buffer the completed pass mask + healed result (including any Touch-Up / Restore strokes)
        pass_rec = sess.current_pass_iteration
        if pass_rec is None and sess.last_full_mask is not None:
            pass_rec = DonationIteration(
                pass_index=sess.pass_count,
                mask_u8=_compact_mask_for_buffer(sess.last_full_mask),
                detector_name=sess.detection.detector_name,
            )
        if pass_rec is not None:
            pass_rec.after_rgb = _compact_for_buffer(sess.cleaned_rgb)
            if len(sess.pass_history) < MAX_BUFFERED_PASSES:
                sess.pass_history.append(pass_rec)
        sess.current_pass_iteration = None
        sess.last_full_mask = None

        sess.working_rgb = sess.cleaned_rgb.copy()
        sess.working_preview_bytes = sess.cleaned_preview_bytes or encode_preview_image(
            sess.working_rgb, max_dim=PREVIEW_MAX_DIM, fmt="JPEG", quality=93
        )
        sess.pass_count += 1

        if sess.preview_scale < 1.0:
            sess.preview_rgb = cv2.resize(
                sess.working_rgb,
                (sess.preview_width, sess.preview_height),
                interpolation=cv2.INTER_AREA,
            ).astype(np.float32)
        else:
            sess.preview_rgb = sess.working_rgb

        try:
            det = get_detector(detector)
            det_res = det.detect(sess.working_rgb)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Detection failed: {exc}")

        sess.detection = det_res
        sess.preview_prob, sess.preview_bg, sess.preview_sigma = _build_preview_maps(
            det_res, sess.preview_width, sess.preview_height, sess.preview_scale
        )
        sess.samples.clear()
        sess.negative_samples.clear()
        sess.cleaned_rgb = None
        sess.cleaned_preview_bytes = None
        sess.current_pass_iteration = None
        sess.last_full_mask = None
        sess.post_undo_stack.clear()
        sess.post_redo_stack.clear()
        sess.heal_job = HealJobState(state="idle")

        return {
            "pass_count": sess.pass_count,
            "detector": det_res.detector_name,
            "detect_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "working_url": f"/api/session/{sid}/working?t={int(time.time() * 1000)}",
        }

    @app.post("/api/session/{sid}/auto-protect")
    def api_auto_protect(sid: str, req: Optional[AutoProtectRequest] = None):
        """Predict an editable green Protect mask over the main foreground subject."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        if not subject_protector.available:
            raise HTTPException(status_code=503, detail="Subject protection model is not available")

        params = req or AutoProtectRequest()
        t0 = time.perf_counter()
        mask_u8, cov = subject_protector.predict_mask(
            sess.preview_rgb,
            threshold=params.threshold,
            dilate_px=params.dilate_px,
        )
        png_bytes = _mask_to_green_protect_png(mask_u8)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return Response(
            content=png_bytes,
            media_type="image/png",
            headers={
                "X-Subject-Coverage-Pct": str(cov),
                "X-Protect-Ms": str(elapsed_ms),
                "Cache-Control": "no-store",
            },
        )

    @app.post("/api/session/{sid}/auto-protect/start")
    def api_auto_protect_start(sid: str, req: Optional[AutoProtectRequest] = None):
        """Start an async subject-protection job so the desktop UI never freezes."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        if not subject_protector.available:
            raise HTTPException(status_code=503, detail="Subject protection model is not available")
        if sess.auto_protect_job.state == "running":
            return {"status": "running"}

        params = req or AutoProtectRequest()
        job = AutoProtectJobState(
            state="running",
            stage="Detecting subject…",
            started_at=time.time(),
        )
        sess.auto_protect_job = job
        preview_snapshot = sess.preview_rgb

        def _worker():
            t0 = time.perf_counter()

            def _stage(label: str) -> None:
                job.stage = label

            try:
                mask_u8, cov = subject_protector.predict_mask(
                    preview_snapshot,
                    threshold=params.threshold,
                    dilate_px=params.dilate_px,
                    stage_cb=_stage,
                )
                png_bytes = _mask_to_green_protect_png(mask_u8)
                job.png_bytes = png_bytes
                job.coverage_pct = float(cov)
                job.elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                job.state = "done"
            except Exception as exc:
                job.error = str(exc)
                job.state = "error"

        threading.Thread(target=_worker, daemon=True).start()
        return {"status": "started"}

    @app.get("/api/session/{sid}/auto-protect/status")
    def api_auto_protect_status(sid: str):
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        job = sess.auto_protect_job
        elapsed_s = round(time.time() - job.started_at, 1) if job.started_at else 0.0
        result_url = (
            f"/api/session/{sid}/auto-protect/result?t={int(time.time() * 1000)}"
            if job.state == "done" and job.png_bytes is not None
            else None
        )
        return JSONResponse(
            {
                "state": job.state,
                "stage": job.stage,
                "elapsed_s": elapsed_s,
                "coverage_pct": job.coverage_pct,
                "elapsed_ms": job.elapsed_ms,
                "result_url": result_url,
                "error": job.error,
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/session/{sid}/auto-protect/result")
    def api_auto_protect_result(sid: str):
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        job = sess.auto_protect_job
        if job.state != "done" or job.png_bytes is None:
            raise HTTPException(status_code=404, detail="Auto-protect result not ready")
        return Response(
            content=job.png_bytes,
            media_type="image/png",
            headers={
                "X-Subject-Coverage-Pct": str(job.coverage_pct),
                "X-Protect-Ms": str(job.elapsed_ms),
                "Cache-Control": "no-store",
            },
        )

    @app.post("/api/session/{sid}/mask")
    def api_preview_mask(sid: str, req: MaskRequest):
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")

        t0 = time.perf_counter()
        mask_u8, stats, _ = _compute_session_mask(sess, req, full_res=False)
        overlay_png = _mask_to_red_overlay_png(mask_u8)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        return Response(
            content=overlay_png,
            media_type="image/png",
            headers={
                "X-Spot-Count": str(stats.spot_count),
                "X-Coverage-Pct": str(stats.coverage_pct),
                "X-Mask-Ms": str(elapsed_ms),
                "Cache-Control": "no-store",
            },
        )

    @app.post("/api/session/{sid}/heal")
    def api_heal_sync(sid: str, req: HealRequest):
        """Synchronous heal endpoint (kept for API simplicity and tests)."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        return JSONResponse(_run_heal_core(sess, req))

    @app.post("/api/session/{sid}/heal/start")
    def api_heal_start(sid: str, req: HealRequest):
        """Start an async heal job with live patch progress and cancellation."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")

        if sess.heal_job.state == "running":
            sess.heal_job.cancel_event.set()

        job = HealJobState(
            state="running",
            stage="Preparing mask…",
            current=0,
            total=0,
            started_at=time.time(),
        )
        sess.heal_job = job

        def _worker():
            def _progress(cur: int, tot: int, label: str):
                job.current = cur
                job.total = tot
                job.stage = label

            try:
                res = _run_heal_core(sess, req, progress_cb=_progress, cancel_event=job.cancel_event)
                job.result = res
                job.state = "done"
            except HealCancelledError:
                job.state = "cancelled"
                job.stage = "Cancelled"
            except Exception as exc:
                job.error = str(exc)
                job.state = "error"

        threading.Thread(target=_worker, daemon=True).start()
        return {"status": "started"}

    @app.get("/api/session/{sid}/heal/status")
    def api_heal_status(sid: str):
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        job = sess.heal_job
        elapsed = round(time.time() - job.started_at, 1) if job.started_at else 0.0
        return {
            "state": job.state,
            "stage": job.stage,
            "current": job.current,
            "total": job.total,
            "elapsed_s": elapsed,
            "result": job.result,
            "error": job.error,
        }

    @app.post("/api/session/{sid}/heal/cancel")
    def api_heal_cancel(sid: str):
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        sess.heal_job.cancel_event.set()
        return {"status": "cancelling"}

    @app.post("/api/session/{sid}/restore-stroke")
    def api_restore_stroke(sid: str, req: RestoreStrokeRequest):
        """Paint original unhealed pixels back onto any over-healed area on the After view."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        if sess.cleaned_rgb is None:
            raise HTTPException(status_code=400, detail="Run Heal before restoring original pixels")

        t0 = time.perf_counter()
        h, w = sess.cleaned_rgb.shape[:2]
        full_r_est = max(2, int(round(float(np.clip(req.radius_norm, 0.0005, 0.25)) * max(w, h))))
        if req.hardness is not None:
            pad = 4
        else:
            feather_sigma = float(np.clip(full_r_est * req.feather_ratio, 1.2, 12.0))
            pad = int(np.ceil(feather_sigma * 3.5)) + 2

        roi = _rasterize_stroke_roi(h, w, req.points, req.radius_norm, pad_px=pad)
        if roi is None:
            raise HTTPException(status_code=400, detail="No valid stroke points provided")
        x0, y0, x1, y1, roi_mask, full_r = roi

        alpha = _build_restore_alpha(roi_mask, full_r, req.hardness, req.feather_ratio)
        alpha3 = alpha[:, :, None]

        before_patch = sess.cleaned_rgb[y0:y1, x0:x1].copy()
        orig_patch = sess.image.rgb[y0:y1, x0:x1]
        after_patch = np.clip(before_patch * (1.0 - alpha3) + orig_patch * alpha3, 0.0, 1.0).astype(np.float32)

        sess.cleaned_rgb[y0:y1, x0:x1] = after_patch
        _push_post_diff(
            sess,
            PostEditDiff(
                y0=y0,
                y1=y1,
                x0=x0,
                x1=x1,
                before_patch=before_patch,
                after_patch=after_patch.copy(),
                kind="restore",
            ),
        )
        sess.cleaned_preview_bytes = encode_preview_image(
            sess.cleaned_rgb, max_dim=PREVIEW_MAX_DIM, fmt="JPEG", quality=94
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return {
            "cleaned_url": f"/api/session/{sid}/cleaned?t={int(time.time() * 1000)}",
            "can_undo": len(sess.post_undo_stack) > 0,
            "can_redo": len(sess.post_redo_stack) > 0,
            "elapsed_ms": elapsed_ms,
        }

    @app.post("/api/session/{sid}/touchup-stroke")
    def api_touchup_stroke(sid: str, req: TouchUpStrokeRequest):
        """Incrementally heal a single brushed speck/stroke on the cleaned result."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        if sess.cleaned_rgb is None:
            raise HTTPException(status_code=400, detail="Run Heal before spot touch-up")

        t0 = time.perf_counter()
        h, w = sess.cleaned_rgb.shape[:2]
        if req.hardness is not None:
            full_r_est = max(2, int(round(float(np.clip(req.radius_norm, 0.0005, 0.25)) * max(w, h))))
            eff_feather = float(
                np.clip(0.45 + (1.0 - float(req.hardness)) * max(2.2, full_r_est * 0.28), 0.45, 10.0)
            )
        else:
            eff_feather = float(req.feather_sigma)

        # First rasterize tight stroke bbox to measure stroke span and diff bbox
        tight_pad = max(12, int(np.ceil(max(0.0, eff_feather) * 4.0)) + 4)
        tight_roi = _rasterize_stroke_roi(h, w, req.points, req.radius_norm, pad_px=tight_pad)
        if tight_roi is None:
            raise HTTPException(status_code=400, detail="No valid stroke points provided")
        tx0, ty0, tx1, ty1, _, _ = tight_roi

        stroke_span = max(tx1 - tx0, ty1 - ty0)
        ctx_pad = max(256, stroke_span)
        roi = _rasterize_stroke_roi(h, w, req.points, req.radius_norm, pad_px=ctx_pad)
        assert roi is not None
        x0, y0, x1, y1, roi_mask, _ = roi

        roi_rgb = sess.cleaned_rgb[y0:y1, x0:x1]
        roi_sigma = sess.detection.local_sigma[y0:y1, x0:x1] if sess.detection.local_sigma is not None else None
        h_params = HealParams(
            method=req.method,
            grain_match=req.grain_match,
            feather_sigma=eff_feather,
        )
        healed_roi, h_stats = healer.heal(
            roi_rgb,
            roi_mask,
            params=h_params,
            local_sigma=roi_sigma,
        )

        # Store only the tight stroke bbox diff to keep undo/redo memory tiny
        ly0, ly1 = ty0 - y0, ty1 - y0
        lx0, lx1 = tx0 - x0, tx1 - x0
        before_patch = roi_rgb[ly0:ly1, lx0:lx1].copy()
        after_patch = healed_roi[ly0:ly1, lx0:lx1].copy()

        sess.cleaned_rgb[y0:y1, x0:x1] = healed_roi
        _push_post_diff(
            sess,
            PostEditDiff(
                y0=ty0,
                y1=ty1,
                x0=tx0,
                x1=tx1,
                before_patch=before_patch,
                after_patch=after_patch,
                kind="touchup",
            ),
        )
        sess.cleaned_preview_bytes = encode_preview_image(
            sess.cleaned_rgb, max_dim=PREVIEW_MAX_DIM, fmt="JPEG", quality=94
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return {
            "cleaned_url": f"/api/session/{sid}/cleaned?t={int(time.time() * 1000)}",
            "healer": h_stats.method_used,
            "lama_patches": h_stats.lama_patches,
            "telea_patches": h_stats.telea_patches,
            "can_undo": len(sess.post_undo_stack) > 0,
            "can_redo": len(sess.post_redo_stack) > 0,
            "elapsed_ms": elapsed_ms,
        }

    @app.post("/api/session/{sid}/post-undo")
    def api_post_undo(sid: str):
        """Undo the last post-clean Restore or Touch-Up stroke."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        if sess.cleaned_rgb is None or not sess.post_undo_stack:
            return {
                "changed": False,
                "can_undo": len(sess.post_undo_stack) > 0,
                "can_redo": len(sess.post_redo_stack) > 0,
            }

        diff = sess.post_undo_stack.pop()
        sess.cleaned_rgb[diff.y0 : diff.y1, diff.x0 : diff.x1] = diff.before_patch
        sess.post_redo_stack.append(diff)
        sess.cleaned_preview_bytes = encode_preview_image(
            sess.cleaned_rgb, max_dim=PREVIEW_MAX_DIM, fmt="JPEG", quality=94
        )
        return {
            "changed": True,
            "cleaned_url": f"/api/session/{sid}/cleaned?t={int(time.time() * 1000)}",
            "can_undo": len(sess.post_undo_stack) > 0,
            "can_redo": len(sess.post_redo_stack) > 0,
        }

    @app.post("/api/session/{sid}/post-redo")
    def api_post_redo(sid: str):
        """Redo the last undone post-clean Restore or Touch-Up stroke."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        if sess.cleaned_rgb is None or not sess.post_redo_stack:
            return {
                "changed": False,
                "can_undo": len(sess.post_undo_stack) > 0,
                "can_redo": len(sess.post_redo_stack) > 0,
            }

        diff = sess.post_redo_stack.pop()
        sess.cleaned_rgb[diff.y0 : diff.y1, diff.x0 : diff.x1] = diff.after_patch
        sess.post_undo_stack.append(diff)
        sess.cleaned_preview_bytes = encode_preview_image(
            sess.cleaned_rgb, max_dim=PREVIEW_MAX_DIM, fmt="JPEG", quality=94
        )
        return {
            "changed": True,
            "cleaned_url": f"/api/session/{sid}/cleaned?t={int(time.time() * 1000)}",
            "can_undo": len(sess.post_undo_stack) > 0,
            "can_redo": len(sess.post_redo_stack) > 0,
        }

    @app.post("/api/session/{sid}/revert")
    def api_revert(sid: str):
        """Discard the healed result and return cleanly to the original image + mask editor."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        if sess.heal_job.state == "running":
            sess.heal_job.cancel_event.set()
        sess.cleaned_rgb = None
        sess.cleaned_preview_bytes = None
        sess.current_pass_iteration = None
        sess.last_full_mask = None
        sess.post_undo_stack.clear()
        sess.post_redo_stack.clear()
        sess.heal_job = HealJobState(state="idle")
        return {"status": "reverted"}

    @app.get("/api/session/{sid}/cleaned")
    def api_cleaned(sid: str):
        sess = sessions.get(sid)
        if not sess or sess.cleaned_preview_bytes is None:
            raise HTTPException(status_code=404, detail="Cleaned image not available yet")
        return Response(
            content=sess.cleaned_preview_bytes,
            media_type="image/jpeg",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/session/{sid}/export")
    def api_export(
        sid: str,
        fmt: str = Query("original", pattern="^(original|tiff16|png16|png|jpeg)$"),
        quality: int = Query(95, ge=70, le=100),
    ):
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        if sess.cleaned_rgb is None:
            raise HTTPException(status_code=400, detail="Run Heal before exporting")

        stem = Path(sess.filename).stem
        target_fmt, target_bits = _resolve_export_target(fmt)

        raw_out, mime, ext = save_image_bytes(
            sess.image,
            rgb_override=sess.cleaned_rgb,
            fmt=target_fmt,
            bit_depth=target_bits,
            jpeg_quality=quality,
        )
        out_name = f"{stem}_cleaned{ext}"
        return Response(
            content=raw_out,
            media_type=mime,
            headers={"Content-Disposition": f'attachment; filename="{out_name}"'},
        )

    @app.post("/api/session/{sid}/save-inplace")
    def api_save_inplace(sid: str):
        """Atomically overwrite the local source file in-place (for Lightroom Edit In round-trip)."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        if sess.cleaned_rgb is None:
            raise HTTPException(status_code=400, detail="Run Heal before exporting")
        if sess.source_path is None:
            raise HTTPException(status_code=400, detail="No local source file path associated with this session")

        try:
            saved = save_image(
                sess.image,
                sess.source_path,
                rgb_override=sess.cleaned_rgb,
                bit_depth=None,
                jpeg_quality=95,
                preserve_exiftool=True,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to overwrite source file: {exc}")

        return {
            "status": "saved_inplace",
            "path": str(saved),
            "filename": saved.name,
            "bytes": saved.stat().st_size,
        }

    @app.post("/api/session/{sid}/save-local")
    def api_save_local(sid: str, req: SaveLocalRequest):
        """Save the cleaned photo directly to a chosen local path (used by native Save As dialog)."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        if sess.cleaned_rgb is None:
            raise HTTPException(status_code=400, detail="Run Heal before exporting")
        out_raw = (req.path or "").strip()
        if not out_raw:
            raise HTTPException(status_code=400, detail="Missing output file path")

        out_path = Path(out_raw).expanduser()
        _, target_bits = _resolve_export_target(req.fmt)
        try:
            saved = save_image(
                sess.image,
                out_path,
                rgb_override=sess.cleaned_rgb,
                bit_depth=target_bits,
                jpeg_quality=req.quality,
                preserve_exiftool=True,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to save image: {exc}")

        return {
            "status": "saved",
            "path": str(saved),
            "filename": saved.name,
            "bytes": saved.stat().st_size,
        }

    @app.post("/api/session/{sid}/save-mask-local")
    def api_save_mask_local(sid: str, req: SaveMaskLocalRequest):
        """Write full-res binary mask PNG (0/255) directly to disk."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        out_raw = (req.path or "").strip()
        if not out_raw:
            raise HTTPException(status_code=400, detail="Missing output file path")

        full_mask, _, _ = _compute_session_mask(sess, req, full_res=True)
        ok, buf = cv2.imencode(".png", full_mask)
        if not ok:
            raise HTTPException(status_code=500, detail="Failed to encode mask")
        out_p = Path(out_raw).expanduser()
        if out_p.suffix.lower() != ".png":
            out_p = out_p.with_suffix(".png")
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_bytes(buf.tobytes())
        return {"status": "saved", "path": str(out_p), "filename": out_p.name}

    @app.post("/api/session/{sid}/export-mask")
    def api_export_mask(sid: str, req: MaskRequest):
        """Export full-res binary mask PNG (0/255) for future Option B Colab training."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")

        full_mask, _, _ = _compute_session_mask(sess, req, full_res=True)
        ok, buf = cv2.imencode(".png", full_mask)
        if not ok:
            raise HTTPException(status_code=500, detail="Failed to encode mask")
        stem = Path(sess.filename).stem
        return Response(
            content=buf.tobytes(),
            media_type="image/png",
            headers={"Content-Disposition": f'attachment; filename="{stem}_mask.png"'},
        )

    def _finalize_donation_response(bundle: DonationBundle, mode: str):
        if mode != "upload":
            raise HTTPException(
                status_code=400,
                detail="Downloading training bundles as .zip is disabled; server upload only.",
            )

        endpoint = get_donate_url()
        if not endpoint:
            raise HTTPException(
                status_code=503,
                detail="Training upload server is not configured.",
            )

        mask_cov = bundle.meta.get("labels", {}).get("mask_coverage_pct", 0.0)
        tone_shifted = bool(bundle.meta.get("labels", {}).get("tone_shift_detected", False))
        try:
            remote_resp = upload_donation_bundle(bundle, endpoint)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Upload failed: {exc}")
        return {
            "status": "uploaded",
            "submission_id": bundle.submission_id,
            "size_kb": round(bundle.total_bytes / 1024.0, 1),
            "resolution": f"{bundle.width}x{bundle.height}",
            "mask_coverage_pct": mask_cov,
            "pass_count": int(bundle.meta.get("labels", {}).get("pass_count", 1)),
            "tone_shift_detected": tone_shifted,
            "remote": remote_resp,
        }

    @app.post("/api/session/{sid}/donate")
    def api_donate(sid: str, req: DonateRequest):
        """Package a resized training bundle (owner EXIF kept, other EXIF stripped) and upload to server."""
        sess = sessions.get(sid)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        if not req.consent_accepted:
            raise HTTPException(status_code=400, detail="Explicit training consent is required")

        mask_meta = {
            "sensitivity": req.sensitivity,
            "min_spot_area": req.min_spot_area,
            "max_spot_area": req.max_spot_area,
            "roundness": req.roundness,
            "max_bg_brightness": req.max_bg_brightness,
            "halo_px": req.halo_px,
            "eyedropper_tolerance": req.eyedropper_tolerance,
        }
        iterations: list[DonationIteration] = list(sess.pass_history)
        had_brush = bool(req.protect_mask_b64 or req.add_mask_b64)
        used_eye = bool(req.use_eyedropper and len(sess.samples) > 0)

        if sess.current_pass_iteration is not None and sess.cleaned_rgb is not None:
            cur = sess.current_pass_iteration
            iterations.append(
                DonationIteration(
                    pass_index=cur.pass_index,
                    mask_u8=cur.mask_u8,
                    after_rgb=sess.cleaned_rgb,
                    detector_name=cur.detector_name,
                    healer_method=cur.healer_method,
                    had_brush_edits=cur.had_brush_edits,
                    used_eyedropper=cur.used_eyedropper,
                    spots_detected=cur.spots_detected,
                    mask_params=cur.mask_params,
                )
            )
            full_mask = cur.mask_u8
        else:
            full_mask, m_stats, _ = _compute_session_mask(sess, req, full_res=True)
            if not iterations or np.any(full_mask > 127):
                iterations.append(
                    DonationIteration(
                        pass_index=sess.pass_count,
                        mask_u8=_compact_mask_for_buffer(full_mask),
                        after_rgb=sess.cleaned_rgb,
                        detector_name=sess.detection.detector_name,
                        had_brush_edits=had_brush,
                        used_eyedropper=used_eye,
                        spots_detected=int(m_stats.spot_count),
                        mask_params=mask_meta,
                    )
                )

        effective_after = sess.cleaned_rgb if sess.cleaned_rgb is not None else sess.working_rgb
        bundle = build_donation_bundle(
            before_rgb=sess.image.rgb,
            full_mask_u8=full_mask,
            after_rgb=effective_after,
            include_after=req.include_after and effective_after is not None,
            scene_type=req.scene_type,
            water_type=req.water_type,
            backscatter_type=req.backscatter_type,
            tricky_elements=req.tricky_elements,
            rating=req.rating,
            detector_name=sess.detection.detector_name,
            had_brush_edits=had_brush,
            used_eyedropper=used_eye,
            mask_params=mask_meta,
            notes=req.notes,
            source_exif_bytes=sess.image.exif_bytes,
            anonymous=req.anonymous,
            contributor_name=req.contributor_name,
            iterations=iterations,
        )
        return _finalize_donation_response(bundle, req.mode)

    @app.post("/api/donate/external")
    async def api_donate_external(
        before_file: UploadFile = File(...),
        after_file: UploadFile = File(...),
        consent_accepted: bool = Form(False),
        scene_type: str = Form("unspecified"),
        water_type: str = Form("unspecified"),
        backscatter_type: str = Form("unspecified"),
        tricky_elements: str = Form(""),
        cleaned_with: str = Form("other"),
        only_backscatter_removed: bool = Form(True),
        notes: str = Form(""),
        anonymous: bool = Form(True),
        contributor_name: str = Form(""),
        mode: str = Form("upload"),
    ):
        """Package a Before/After pair cleaned outside Gırgır and upload to the training server."""
        if not consent_accepted:
            raise HTTPException(status_code=400, detail="Explicit training consent is required")

        before_raw = await before_file.read()
        after_raw = await after_file.read()
        if not before_raw or not after_raw:
            raise HTTPException(status_code=400, detail="Both before and after photo files are required")

        try:
            before_img = load_image_bytes(before_raw, filename=before_file.filename or "before.jpg")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not decode before image: {exc}")

        try:
            after_img = load_image_bytes(after_raw, filename=after_file.filename or "after.jpg")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not decode after image: {exc}")

        tricky_list = [s.strip() for s in tricky_elements.split(",") if s.strip()]
        try:
            bundle = build_external_pair_bundle(
                before_rgb=before_img.rgb,
                after_rgb=after_img.rgb,
                scene_type=scene_type,
                water_type=water_type,
                backscatter_type=backscatter_type,
                tricky_elements=tricky_list,
                cleaned_with=cleaned_with,
                only_backscatter_removed=only_backscatter_removed,
                notes=notes,
                before_exif_bytes=before_img.exif_bytes,
                after_exif_bytes=after_img.exif_bytes,
                anonymous=anonymous,
                contributor_name=contributor_name,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        return _finalize_donation_response(bundle, mode)

    @app.post("/api/feedback")
    def api_feedback(req: FeedbackRequest):
        """Submit user feedback (+ optional EXIF-scrubbed photo/mask) to Worker/Sheet or local fallback."""
        if len(req.message.strip()) < 3:
            raise HTTPException(status_code=400, detail="Please enter at least 3 characters of feedback.")

        bundle = None
        det_name = ""
        sess = sessions.get(req.session_id) if req.session_id else None
        if sess is not None:
            det_name = sess.detection.detector_name
            if req.attach_photo:
                full_mask, _, _ = _compute_session_mask(sess, req, full_res=True)
                bundle = build_donation_bundle(
                    before_rgb=sess.image.rgb,
                    full_mask_u8=full_mask,
                    after_rgb=sess.cleaned_rgb,
                    include_after=sess.cleaned_rgb is not None,
                    water_type="feedback_attachment",
                    rating=req.category,
                    detector_name=det_name,
                    had_brush_edits=bool(req.protect_mask_b64 or req.add_mask_b64),
                    used_eyedropper=bool(req.use_eyedropper and len(sess.samples) > 0),
                    notes=req.message[:250],
                    source_exif_bytes=sess.image.exif_bytes,
                )

        record = build_feedback_record(
            category=req.category,
            message=req.message,
            contact=req.contact,
            include_diagnostics=req.include_diagnostics,
            lang=req.lang,
            detector=det_name,
            healer=req.healer,
            bundle=bundle,
        )

        endpoint = get_feedback_url()
        if endpoint:
            try:
                remote = send_feedback_remote(record, endpoint)
                return {
                    "status": "sent",
                    "feedback_id": record.feedback_id,
                    "attached_photo": bundle is not None,
                    "remote": remote,
                }
            except Exception as exc:
                # Never lose user feedback if offline: save locally and report cleanly
                saved = save_feedback_locally(record)
                return {
                    "status": "saved_local_offline",
                    "feedback_id": record.feedback_id,
                    "path": str(saved),
                    "error": str(exc),
                }

        saved = save_feedback_locally(record)
        return {
            "status": "saved_local",
            "feedback_id": record.feedback_id,
            "attached_photo": bundle is not None,
            "path": str(saved),
        }

    if WEB_DIR.exists():
        class _NoCacheStaticFiles(StaticFiles):
            async def get_response(self, path: str, scope):
                resp = await super().get_response(path, scope)
                resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
                resp.headers["Pragma"] = "no-cache"
                return resp

        app.mount("/static", _NoCacheStaticFiles(directory=str(WEB_DIR)), name="static")

        @app.get("/favicon.ico")
        def favicon_ico():
            ico = WEB_DIR / "favicon.ico"
            if ico.exists():
                return FileResponse(str(ico), media_type="image/x-icon", headers={"Cache-Control": "no-store"})
            png = WEB_DIR / "favicon.png"
            if png.exists():
                return FileResponse(str(png), media_type="image/png", headers={"Cache-Control": "no-store"})
            raise HTTPException(status_code=404, detail="Favicon not found")

        @app.get("/")
        def index():
            lifecycle.note_page_request()
            html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
            for asset in ("/static/style.css", "/static/i18n.js", "/static/app.js"):
                html = html.replace(f'"{asset}"', f'"{asset}?v={__version__}"')
            return HTMLResponse(
                content=html,
                headers={
                    "Cache-Control": "no-store, no-cache, must-revalidate",
                    "Pragma": "no-cache",
                },
            )

    return app
