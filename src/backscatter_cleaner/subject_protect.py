"""Lightweight bundled U²-Net-p ONNX salient subject protector (Apache-2.0)."""

from __future__ import annotations

import os
import threading
import urllib.request
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np

from .ort_utils import create_cpu_ort_session, create_ort_session
from .paths import get_bundled_models_dir, get_models_dir


U2NETP_FILENAME = "u2netp.onnx"
U2NETP_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx"
_INPUT_SIZE = 320
_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

_SUBJECT_ENGINE_LOCK = threading.Lock()
_SUBJECT_ENGINE_CACHE: dict[Path, tuple[object, str, threading.Lock]] = {}


def resolve_subject_model_path(model_path: Optional[Path | str] = None) -> Path:
    """Resolve u2netp.onnx from explicit path, bundled app assets, or user models dir."""
    if model_path is not None:
        return Path(model_path)
    bundled = get_bundled_models_dir() / U2NETP_FILENAME
    if bundled.exists():
        return bundled
    user_dir = get_models_dir() / U2NETP_FILENAME
    if user_dir.exists():
        return user_dir
    return bundled


def is_subject_model_available(model_path: Optional[Path | str] = None) -> bool:
    p = resolve_subject_model_path(model_path)
    return p.exists() and p.stat().st_size > 1_000_000


def download_subject_model(dest: Optional[Path | str] = None) -> Path:
    """Atomically download u2netp.onnx if the bundled copy is unavailable."""
    dst = Path(dest) if dest is not None else (get_models_dir() / U2NETP_FILENAME)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and dst.stat().st_size > 1_000_000:
        return dst

    tmp = dst.with_suffix(".onnx.tmp")
    req = urllib.request.Request(U2NETP_URL, headers={"User-Agent": "Girgir/0.2"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as f:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                f.write(chunk)
        tmp.replace(dst)
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise
    return dst


def _resize_to_u2netp_input(rgb_f32: np.ndarray) -> np.ndarray:
    """Resize RGB float32 image to (_INPUT_SIZE, _INPUT_SIZE) clipped to [0, 1]."""
    arr = np.clip(rgb_f32, 0.0, 1.0).astype(np.float32, copy=False)
    h, w = arr.shape[:2]
    if h != _INPUT_SIZE or w != _INPUT_SIZE:
        interp = cv2.INTER_AREA if (h > _INPUT_SIZE or w > _INPUT_SIZE) else cv2.INTER_LINEAR
        arr = cv2.resize(arr, (_INPUT_SIZE, _INPUT_SIZE), interpolation=interp)
        arr = np.clip(arr, 0.0, 1.0)
    return arr


def _preprocess_u2netp(rgb_f32: np.ndarray, wb_stretch: bool = True) -> np.ndarray:
    """Resize RGB float32 [0,1] image to 320x320 ImageNet-normalized NCHW tensor."""
    arr = _resize_to_u2netp_input(rgb_f32)
    if wb_stretch:
        out = np.empty_like(arr)
        for c in range(3):
            lo, hi = np.percentile(arr[:, :, c], [2.0, 98.0])
            if hi - lo > 0.05:
                out[:, :, c] = np.clip((arr[:, :, c] - lo) / (hi - lo), 0.0, 1.0)
            else:
                out[:, :, c] = arr[:, :, c]
        arr = out

    x = arr / max(float(arr.max()), 1e-6)
    x = (x - _MEAN) / _STD
    return np.ascontiguousarray(np.transpose(x, (2, 0, 1))[None, ...], dtype=np.float32)


class SubjectProtector:
    """Thread-safe ONNX Runtime wrapper for u2netp.onnx salient subject protection."""

    def __init__(self, model_path: Optional[Path | str] = None):
        self.model_path = resolve_subject_model_path(model_path)

    @property
    def available(self) -> bool:
        return is_subject_model_available(self.model_path)

    def warmup_async(self) -> None:
        """Warm up the bundled u2netp ONNX session in a background daemon thread."""
        if not self.available:
            return
        key = resolve_subject_model_path(self.model_path).resolve()
        with _SUBJECT_ENGINE_LOCK:
            if key in _SUBJECT_ENGINE_CACHE:
                return

        def _warm() -> None:
            try:
                self._get_session_entry()
            except Exception:
                pass

        threading.Thread(target=_warm, daemon=True).start()

    def _get_session_entry(self) -> tuple[object, str, threading.Lock, Path]:
        path = resolve_subject_model_path(self.model_path)
        if not is_subject_model_available(path):
            raise FileNotFoundError(
                f"Subject protection model not found at {path}. "
                "Reinstall Gırgır or call download_subject_model()."
            )
        key = path.resolve()
        with _SUBJECT_ENGINE_LOCK:
            if key not in _SUBJECT_ENGINE_CACHE:
                sess, provider, _ = create_ort_session(
                    path,
                    cpu_threads_cap=6,
                    prefer_gpu=False,
                )
                _SUBJECT_ENGINE_CACHE[key] = (sess, provider, threading.Lock())
            sess, provider, run_lock = _SUBJECT_ENGINE_CACHE[key]
            return sess, provider, run_lock, key

    def _run_u2netp_raw(
        self,
        sess: object,
        provider: str,
        run_lock: threading.Lock,
        key: Path,
        rgb_f32: np.ndarray,
        wb_stretch: bool = True,
    ) -> np.ndarray:
        """Run one u2netp pass and return unnormalized sigmoid probabilities (320, 320)."""
        inp = _preprocess_u2netp(rgb_f32, wb_stretch=wb_stretch)
        with run_lock:
            in_name = sess.get_inputs()[0].name
            out_name = sess.get_outputs()[0].name
            try:
                pred = sess.run([out_name], {in_name: inp})[0][0, 0]
            except Exception:
                if provider == "CPUExecutionProvider":
                    raise
                cpu_sess = create_cpu_ort_session(key, cpu_threads_cap=6)
                with _SUBJECT_ENGINE_LOCK:
                    _SUBJECT_ENGINE_CACHE[key] = (cpu_sess, "CPUExecutionProvider", run_lock)
                in_name = cpu_sess.get_inputs()[0].name
                out_name = cpu_sess.get_outputs()[0].name
                pred = cpu_sess.run([out_name], {in_name: inp})[0][0, 0]
        return np.clip(pred.astype(np.float32), 0.0, 1.0)

    def predict_prob(
        self,
        rgb_f32: np.ndarray,
        wb_stretch: bool = True,
        multi_subject: bool = True,
        stage_cb: Optional[Callable[[str], None]] = None,
    ) -> np.ndarray:
        """Predict per-pixel foreground subject probability in [0, 1]."""
        h, w = rgb_f32.shape[:2]
        key_preview = resolve_subject_model_path(self.model_path).resolve()
        with _SUBJECT_ENGINE_LOCK:
            is_cached = key_preview in _SUBJECT_ENGINE_CACHE
        if not is_cached and stage_cb is not None:
            stage_cb("Loading subject model…")
        sess, provider, run_lock, key = self._get_session_entry()

        if stage_cb is not None:
            stage_cb("Detecting subject…")
        small_rgb = _resize_to_u2netp_input(rgb_f32)
        p1_raw = self._run_u2netp_raw(sess, provider, run_lock, key, small_rgb, wb_stretch=wb_stretch)
        # Empty-water guard: u2netp outputs sigmoid probs in [0,1]; only rescale
        # upward when a genuine salient subject peak (> 0.35) is present.
        rmax1 = float(np.max(p1_raw))
        prob_small = np.clip(p1_raw / rmax1, 0.0, 1.0) if rmax1 > 0.35 else p1_raw

        # Guarded secondary-subject pass: when a clear compact foreground subject dominates
        # u2netp (e.g. a foreground turtle), seamlessly inpaint it out on a 320x320 copy and
        # re-run so secondary subjects (e.g. a background scuba diver) are also protected.
        if multi_subject:
            prim_bin = (prob_small >= 0.40).astype(np.uint8)
            prim_cov = float(np.mean(prim_bin))
            if rmax1 > 0.50 and 0.008 <= prim_cov <= 0.45:
                if stage_cb is not None:
                    stage_cb("Checking background subjects…")
                small_u8 = np.clip(np.round(small_rgb * 255.0), 0, 255).astype(np.uint8)
                dil_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))
                prim_dil = cv2.dilate(prim_bin, dil_k)
                inpainted_bgr = cv2.inpaint(
                    cv2.cvtColor(small_u8, cv2.COLOR_RGB2BGR),
                    prim_dil * 255,
                    7,
                    cv2.INPAINT_TELEA,
                )
                work2_f32 = cv2.cvtColor(inpainted_bgr, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
                # Re-fetch cached entry in case pass 1 fell back to CPU
                sess, provider, run_lock, key = self._get_session_entry()
                p2_raw = self._run_u2netp_raw(
                    sess, provider, run_lock, key, work2_f32, wb_stretch=wb_stretch
                )
                rmax2 = float(np.max(p2_raw))
                if rmax2 > 0.60:
                    p2 = np.clip(p2_raw / rmax2, 0.0, 1.0)
                    p2[prim_dil > 0] = 0.0
                    p2_bin = (p2 >= 0.45).astype(np.uint8)
                    n_cc, lbls, st, _ = cv2.connectedComponentsWithStats(p2_bin, connectivity=8)
                    if n_cc > 1:
                        total_320 = float(_INPUT_SIZE * _INPUT_SIZE)
                        keep_lut = np.zeros(n_cc, dtype=np.uint8)
                        for cid in range(1, n_cc):
                            a = int(st[cid, cv2.CC_STAT_AREA])
                            if 0.012 * total_320 <= a <= 0.35 * total_320:
                                keep_lut[cid] = 1
                        if np.any(keep_lut):
                            keep_p2 = keep_lut[lbls].astype(np.float32)
                            keep_soft = cv2.GaussianBlur(keep_p2, (5, 5), 1.0)
                            prob_small = np.maximum(prob_small, p2 * keep_soft)

        prob = cv2.resize(prob_small, (w, h), interpolation=cv2.INTER_LINEAR)
        return np.clip(prob.astype(np.float32), 0.0, 1.0)

    def predict_mask(
        self,
        rgb_f32: np.ndarray,
        threshold: float = 0.5,
        dilate_px: int = 2,
        wb_stretch: bool = True,
        stage_cb: Optional[Callable[[str], None]] = None,
    ) -> tuple[np.ndarray, float]:
        """Return (uint8 binary mask 0/255, coverage_pct)."""
        h, w = rgb_f32.shape[:2]
        thr = float(np.clip(threshold, 0.1, 0.9))
        prob = self.predict_prob(rgb_f32, wb_stretch=wb_stretch, stage_cb=stage_cb)
        mask_u8 = (prob >= thr).astype(np.uint8) * 255
        if dilate_px > 0 and np.any(mask_u8):
            rad = max(1, int(round(float(dilate_px) * max(h, w) / 1000.0)))
            k = 2 * rad + 1
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
            mask_u8 = cv2.dilate(mask_u8, kernel)
        cov = round(100.0 * int(np.count_nonzero(mask_u8)) / max(1, h * w), 2)
        return mask_u8, cov
