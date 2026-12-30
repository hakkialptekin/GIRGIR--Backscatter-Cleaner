"""Cluster-cropped LaMa ONNX + Hybrid Fast AI healer with local grain matching and cancel support."""

from __future__ import annotations

import os
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np

from .ort_utils import create_cpu_ort_session, create_ort_session
from .paths import get_models_dir


LAMA_ONNX_URL = "https://huggingface.co/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx"
DEFAULT_MODELS_DIR = get_models_dir()
DEFAULT_LAMA_PATH = DEFAULT_MODELS_DIR / "lama_fp32.onnx"

_K_GRAIN_OUTER = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (23, 23))
_K_LAMA_HOLE = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13))


class HealCancelledError(Exception):
    """Raised when the user cancels an in-progress heal job."""


@dataclass
class HealParams:
    """Healer configuration parameters."""

    method: str = "hybrid"  # "hybrid" (fast Telea for small specks + LaMa for big bokeh), "lama", or "telea"
    hybrid_lama_min_px: int = 26  # In hybrid mode, spots wider/taller than this use LaMa AI
    grain_match: float = 0.7  # 0.0..1.0 local ISO grain restoration inside healed regions
    feather_sigma: float = 1.4  # Soft mask blending radius in pixels
    seed: int = 42  # Deterministic grain seed
    smooth_water_fast_telea: bool = True  # Route medium spots over smooth water to fast Telea


@dataclass
class HealStats:
    method_used: str
    patches_processed: int
    lama_patches: int
    telea_patches: int
    pixels_healed: int


def is_lama_available(model_path: Path | str = DEFAULT_LAMA_PATH) -> bool:
    p = Path(model_path)
    return p.exists() and p.stat().st_size > 50_000_000  # ~200 MB expected


def download_lama_model(
    model_path: Path | str = DEFAULT_LAMA_PATH,
    url: str = LAMA_ONNX_URL,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> Path:
    """Atomically download lama_fp32.onnx from Hugging Face."""
    dst = Path(model_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if is_lama_available(dst):
        return dst

    tmp = dst.with_suffix(".onnx.tmp")
    req = urllib.request.Request(url, headers={"User-Agent": "BackscatterCleaner/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as f:
            total = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            chunk_size = 1024 * 512
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if progress_cb is not None:
                    progress_cb(downloaded, total)
        tmp.replace(dst)
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise
    return dst


def _match_local_grain(
    orig_crop: np.ndarray,
    healed_crop: np.ndarray,
    commit_mask: np.ndarray,
    all_masked_crop: np.ndarray,
    grain_strength: float,
    rng: np.random.Generator,
) -> np.ndarray:
    """Restore subtle camera ISO grain inside healed spots so repairs vanish over blue water."""
    if grain_strength <= 0.01:
        return healed_crop

    ys, xs = np.nonzero(commit_mask)
    if ys.size == 0:
        return healed_crop

    h, w = commit_mask.shape
    pad = 16
    y0 = max(0, int(ys.min()) - pad)
    y1 = min(h, int(ys.max()) + 1 + pad)
    x0 = max(0, int(xs.min()) - pad)
    x1 = min(w, int(xs.max()) + 1 + pad)

    orig_sub = orig_crop[y0:y1, x0:x1]
    heal_sub = healed_crop[y0:y1, x0:x1]
    commit_sub = commit_mask[y0:y1, x0:x1]
    all_mask_sub = all_masked_crop[y0:y1, x0:x1]

    outer = cv2.dilate(commit_sub.astype(np.uint8), _K_GRAIN_OUTER) > 0
    ring = outer & (~all_mask_sub)
    if int(np.count_nonzero(ring)) < 48:
        return healed_crop

    hp_orig = orig_sub - cv2.GaussianBlur(orig_sub, (0, 0), sigmaX=1.35, sigmaY=1.35)
    hp_heal = heal_sub - cv2.GaussianBlur(heal_sub, (0, 0), sigmaX=1.35, sigmaY=1.35)

    sub_h, sub_w = commit_sub.shape
    sub_out: Optional[np.ndarray] = None
    g_strength = float(np.clip(grain_strength, 0.0, 1.0))
    for c in range(3):
        vals_ring = hp_orig[ring, c]
        med_r = float(np.median(vals_ring))
        std_orig = 1.4826 * float(np.median(np.abs(vals_ring - med_r)))
        std_orig = min(std_orig, 0.038)

        vals_heal = hp_heal[commit_sub, c]
        med_h = float(np.median(vals_heal))
        std_heal = 1.4826 * float(np.median(np.abs(vals_heal - med_h)))

        missing_var = max(0.0, std_orig * std_orig - std_heal * std_heal)
        if missing_var <= 1e-7:
            continue

        if sub_out is None:
            sub_out = heal_sub.copy()
        noise_std = float(np.sqrt(missing_var)) * g_strength
        noise = rng.normal(0.0, 1.0, size=(sub_h, sub_w)).astype(np.float32)
        noise = cv2.GaussianBlur(noise, (3, 3), sigmaX=0.55, sigmaY=0.55)
        n_std = float(noise.std())
        if n_std > 1e-6:
            noise = noise * (noise_std / n_std)
        sub_out[:, :, c] = np.where(commit_sub, sub_out[:, :, c] + noise, sub_out[:, :, c])

    if sub_out is None:
        return healed_crop

    out = healed_crop.copy()
    out[y0:y1, x0:x1] = np.clip(sub_out, 0.0, 1.0)
    return out


def _feather_blend(
    canvas_crop: np.ndarray,
    healed_crop: np.ndarray,
    commit_mask: np.ndarray,
    protect_crop: Optional[np.ndarray],
    feather_sigma: float,
) -> np.ndarray:
    """Alpha-blend healed pixels back onto the original crop with soft edges."""
    ys, xs = np.nonzero(commit_mask)
    if ys.size == 0:
        return canvas_crop

    h, w = commit_mask.shape
    pad = int(np.ceil(max(0.0, feather_sigma) * 4.0)) + 2
    y0 = max(0, int(ys.min()) - pad)
    y1 = min(h, int(ys.max()) + 1 + pad)
    x0 = max(0, int(xs.min()) - pad)
    x1 = min(w, int(xs.max()) + 1 + pad)

    canvas_sub = canvas_crop[y0:y1, x0:x1]
    heal_sub = healed_crop[y0:y1, x0:x1]
    commit_sub = commit_mask[y0:y1, x0:x1]
    prot_sub = protect_crop[y0:y1, x0:x1] if protect_crop is not None else None

    alpha = commit_sub.astype(np.float32)
    if feather_sigma > 0.1:
        alpha = cv2.GaussianBlur(alpha, (0, 0), sigmaX=feather_sigma, sigmaY=feather_sigma)
        alpha = np.where(commit_sub, np.maximum(alpha, 0.85), alpha)
        alpha = np.clip(alpha, 0.0, 1.0)

    if prot_sub is not None:
        alpha = np.where(prot_sub, 0.0, alpha)

    alpha3 = alpha[:, :, None]
    out = canvas_crop.copy()
    out[y0:y1, x0:x1] = canvas_sub * (1.0 - alpha3) + heal_sub * alpha3
    return out


def _greedy_cluster_components(
    comps: list[dict], max_span: int
) -> list[tuple[bool, tuple[int, int, int, int], list[int]]]:
    """Greedily pack nearby components whose union bbox fits within max_span x max_span."""
    n = len(comps)
    if n == 0:
        return []

    xs = np.array([c["x"] for c in comps], dtype=np.int32)
    ys = np.array([c["y"] for c in comps], dtype=np.int32)
    x2s = np.array([c["x2"] for c in comps], dtype=np.int32)
    y2s = np.array([c["y2"] for c in comps], dtype=np.int32)
    bws = np.array([c["bw"] for c in comps], dtype=np.int32)
    bhs = np.array([c["bh"] for c in comps], dtype=np.int32)
    cxs = np.array([c["cx"] for c in comps], dtype=np.float32)
    cys = np.array([c["cy"] for c in comps], dtype=np.float32)
    ids = [c["id"] for c in comps]
    fits_alone = (bws <= max_span) & (bhs <= max_span)
    done = np.zeros(n, dtype=bool)

    clusters: list[tuple[bool, tuple[int, int, int, int], list[int]]] = []
    for i in range(n):
        if done[i]:
            continue
        done[i] = True
        cx0 = int(xs[i])
        cy0 = int(ys[i])
        cx1 = int(x2s[i])
        cy1 = int(y2s[i])
        batch_ids = [ids[i]]

        if not fits_alone[i]:
            clusters.append((True, (cx0, cy0, cx1, cy1), batch_ids))
            continue

        while True:
            min_x = cx1 - max_span
            max_x2 = cx0 + max_span
            min_y = cy1 - max_span
            max_y2 = cy0 + max_span
            cand_mask = (
                (~done)
                & fits_alone
                & (xs >= min_x)
                & (x2s <= max_x2)
                & (ys >= min_y)
                & (y2s <= max_y2)
            )
            cand_idx = np.nonzero(cand_mask)[0]
            if cand_idx.size == 0:
                break
            ccx = 0.5 * (cx0 + cx1)
            ccy = 0.5 * (cy0 + cy1)
            d2 = (cxs[cand_idx] - ccx) ** 2 + (cys[cand_idx] - ccy) ** 2
            pick = int(cand_idx[int(np.argmin(d2))])
            done[pick] = True
            batch_ids.append(ids[pick])
            if xs[pick] < cx0:
                cx0 = int(xs[pick])
            if ys[pick] < cy0:
                cy0 = int(ys[pick])
            if x2s[pick] > cx1:
                cx1 = int(x2s[pick])
            if y2s[pick] > cy1:
                cy1 = int(y2s[pick])

        clusters.append((False, (cx0, cy0, cx1, cy1), batch_ids))

    return clusters


def _is_smooth_open_water(
    rgb_f32: np.ndarray,
    mask_bool: np.ndarray,
    comp: dict,
    local_sigma: Optional[np.ndarray],
) -> bool:
    """Return True when the unmasked background around a medium spot is smooth open water."""
    h, w = rgb_f32.shape[:2]
    pad = 12
    px0 = max(0, comp["x"] - pad)
    py0 = max(0, comp["y"] - pad)
    px1 = min(w, comp["x2"] + pad)
    py1 = min(h, comp["y2"] + pad)

    if local_sigma is not None:
        patch_sigma = local_sigma[py0:py1, px0:px1]
        if patch_sigma.size == 0:
            return False
        return float(np.mean(patch_sigma)) < 0.014

    ring_mask = ~mask_bool[py0:py1, px0:px1]
    if int(np.count_nonzero(ring_mask)) < 24:
        return False
    ring_px = rgb_f32[py0:py1, px0:px1][ring_mask]
    luma = 0.2126 * ring_px[:, 0] + 0.7152 * ring_px[:, 1] + 0.0722 * ring_px[:, 2]
    return float(np.std(luma)) < 0.018


class LaMaOnnxEngine:
    """Thin ONNX Runtime wrapper for fixed 512x512 Carve/LaMa-ONNX."""

    TILE = 512

    def __init__(self, model_path: Path | str = DEFAULT_LAMA_PATH):
        self.model_path = Path(model_path)
        if not is_lama_available(self.model_path):
            raise FileNotFoundError(
                f"LaMa ONNX model not found at {self.model_path}. "
                "Run download_lama_model() or CLI 'download-model' first."
            )

        self._run_lock = threading.Lock()
        self.session, self.provider, self.device_name = create_ort_session(
            self.model_path,
            cpu_threads_cap=8,
            prefer_gpu=True,
        )

        inputs = self.session.get_inputs()
        self.image_input_name = inputs[0].name
        self.mask_input_name = inputs[1].name
        for inp in inputs:
            if "mask" in inp.name.lower():
                self.mask_input_name = inp.name
            elif "img" in inp.name.lower() or "image" in inp.name.lower():
                self.image_input_name = inp.name
        self.output_name = self.session.get_outputs()[0].name
        # Auto-detected on first real inference (avoids a wasted 15s dummy pass on CPU!)
        self._output_scale: Optional[float] = None

    def _fallback_to_cpu(self) -> None:
        self.session = create_cpu_ort_session(self.model_path, cpu_threads_cap=8)
        self.provider = "CPUExecutionProvider"
        self.device_name = "CPU"

    def inpaint_512(self, rgb_f32_512: np.ndarray, mask_bool_512: np.ndarray) -> np.ndarray:
        """Run LaMa on an exact 512x512 RGB float32 [0,1] image and boolean mask."""
        img_nchw = np.ascontiguousarray(
            np.transpose(rgb_f32_512, (2, 0, 1))[None, ...], dtype=np.float32
        )
        mask_nchw = np.ascontiguousarray(
            mask_bool_512.astype(np.float32)[None, None, :, :], dtype=np.float32
        )
        with self._run_lock:
            try:
                out = self.session.run(
                    [self.output_name],
                    {self.image_input_name: img_nchw, self.mask_input_name: mask_nchw},
                )[0][0]
            except Exception:
                if self.provider == "CPUExecutionProvider":
                    raise
                self._fallback_to_cpu()
                out = self.session.run(
                    [self.output_name],
                    {self.image_input_name: img_nchw, self.mask_input_name: mask_nchw},
                )[0][0]
        if self._output_scale is None:
            self._output_scale = 255.0 if float(np.max(out)) > 2.0 else 1.0
        if self._output_scale > 1.5:
            out = out / 255.0
        return np.ascontiguousarray(np.clip(np.transpose(out, (1, 2, 0)), 0.0, 1.0), dtype=np.float32)


def _telea_inpaint_patch(rgb_f32: np.ndarray, mask_bool: np.ndarray, radius: int = 5) -> np.ndarray:
    """Fast OpenCV Telea inpainting (runs in milliseconds)."""
    img8 = np.clip(np.round(rgb_f32 * 255.0), 0, 255).astype(np.uint8)
    bgr8 = cv2.cvtColor(img8, cv2.COLOR_RGB2BGR)
    mask8 = (mask_bool.astype(np.uint8)) * 255
    healed_bgr = cv2.inpaint(bgr8, mask8, inpaintRadius=max(3, radius), flags=cv2.INPAINT_TELEA)
    healed_rgb = cv2.cvtColor(healed_bgr, cv2.COLOR_BGR2RGB)
    return healed_rgb.astype(np.float32) / 255.0


_LAMA_ENGINE_LOCK = threading.Lock()
_LAMA_ENGINE_CACHE: dict[Path, LaMaOnnxEngine] = {}
_warming_keys: set[Path] = set()


class BackscatterHealer:
    """Cluster-cropped healer supporting Hybrid Fast AI, Full LaMa ONNX, and Fast Telea."""

    TILE = 512
    SAFE_MARGIN = 64
    MAX_TELEA_SPAN = 192

    def __init__(self, lama_model_path: Path | str = DEFAULT_LAMA_PATH):
        self.lama_model_path = Path(lama_model_path)
        self._lama_engine: Optional[LaMaOnnxEngine] = None

    @property
    def lama_available(self) -> bool:
        return is_lama_available(self.lama_model_path)

    def _get_lama(self) -> LaMaOnnxEngine:
        if self._lama_engine is None:
            key = self.lama_model_path.resolve()
            with _LAMA_ENGINE_LOCK:
                engine = _LAMA_ENGINE_CACHE.get(key)
                if engine is None:
                    engine = LaMaOnnxEngine(self.lama_model_path)
                    _LAMA_ENGINE_CACHE[key] = engine
                self._lama_engine = engine
        return self._lama_engine

    def warmup_lama_async(self, delay_s: float = 2.0) -> None:
        """Preload the LaMa ONNX session on a delayed background daemon timer.

        Delaying briefly lets initial photo upload, mask preview, and quick
        Auto-Protect (u2netp) finish with uncontended CPU/memory.
        """
        if not self.lama_available:
            return
        key = self.lama_model_path.resolve()
        with _LAMA_ENGINE_LOCK:
            if key in _LAMA_ENGINE_CACHE or key in _warming_keys:
                return
            _warming_keys.add(key)

        def _load() -> None:
            try:
                self._get_lama()
            except Exception:
                pass
            finally:
                with _LAMA_ENGINE_LOCK:
                    _warming_keys.discard(key)

        timer = threading.Timer(max(0.0, float(delay_s)), _load)
        timer.name = "lama-warmup"
        timer.daemon = True
        timer.start()

    def _heal_telea_pass(
        self,
        canvas: np.ndarray,
        remaining: np.ndarray,
        full_mask_orig: np.ndarray,
        cc_labels: np.ndarray,
        num_cc: int,
        comps: list[dict],
        prot_bool: Optional[np.ndarray],
        cfg: HealParams,
        rng: np.random.Generator,
        cancel_event: Optional[threading.Event],
        progress_cb: Optional[Callable[[int, int, str], None]],
        stage_label: str,
    ) -> int:
        """Heal Telea components using tight clustered crops instead of 512x512 tiles."""
        h, w = canvas.shape[:2]
        patches = 0
        clusters = _greedy_cluster_components(comps, self.MAX_TELEA_SPAN)
        total_batches = len(clusters)

        for b_idx, (_, (cx0, cy0, cx1, cy1), batch_ids) in enumerate(clusters):
            if cancel_event is not None and cancel_event.is_set():
                raise HealCancelledError("Heal cancelled by user")

            if progress_cb is not None:
                progress_cb(b_idx, total_batches, stage_label)

            cbw = cx1 - cx0
            cbh = cy1 - cy0
            pad = max(18, min(36, max(cbw, cbh) // 2 + 16))
            x0 = max(0, cx0 - pad)
            y0 = max(0, cy0 - pad)
            x1 = min(w, cx1 + pad)
            y1 = min(h, cy1 + pad)

            crop_img = canvas[y0:y1, x0:x1]
            crop_all_mask = remaining[y0:y1, x0:x1]
            crop_labels = cc_labels[y0:y1, x0:x1]
            if len(batch_ids) == 1:
                commit_local = (crop_labels == batch_ids[0]) & crop_all_mask
            else:
                in_batch = np.zeros(num_cc, dtype=bool)
                in_batch[batch_ids] = True
                commit_local = in_batch[crop_labels] & crop_all_mask
            crop_prot = prot_bool[y0:y1, x0:x1] if prot_bool is not None else None

            if not np.any(commit_local):
                continue

            healed_crop = _telea_inpaint_patch(crop_img, crop_all_mask)
            healed_crop = _match_local_grain(
                crop_img, healed_crop, commit_local, full_mask_orig[y0:y1, x0:x1], cfg.grain_match, rng
            )
            canvas[y0:y1, x0:x1] = _feather_blend(
                crop_img, healed_crop, commit_local, crop_prot, cfg.feather_sigma
            )
            remaining[y0:y1, x0:x1][commit_local] = False
            patches += 1

            if progress_cb is not None:
                progress_cb(b_idx + 1, total_batches, stage_label)

        return patches

    def _heal_components_pass(
        self,
        canvas: np.ndarray,
        remaining: np.ndarray,
        full_mask_orig: np.ndarray,
        cc_labels: np.ndarray,
        num_cc: int,
        comps: list[dict],
        prot_bool: Optional[np.ndarray],
        lama: Optional[LaMaOnnxEngine],
        cfg: HealParams,
        rng: np.random.Generator,
        cancel_event: Optional[threading.Event],
        progress_cb: Optional[Callable[[int, int, str], None]],
        stage_label: str,
        dist_map: Optional[np.ndarray] = None,
    ) -> int:
        """Process a list of connected components in greedily clustered 512x512 patches."""
        h, w = canvas.shape[:2]
        patches = 0

        # Pre-pack batches using greedy spatial clustering so we know exact total count upfront.
        max_span = self.TILE - 2 * self.SAFE_MARGIN
        clusters = _greedy_cluster_components(comps, max_span)
        batches: list[dict] = []
        for is_large, (cx0, cy0, cx1, cy1), batch_ids in clusters:
            ccx = (cx0 + cx1) // 2
            ccy = (cy0 + cy1) // 2
            if is_large:
                bw = cx1 - cx0
                bh = cy1 - cy0
                side = int(max(bw, bh) * 1.6)
                side = min(max(h, w), max(self.TILE, side))
                x0 = max(0, min(w - side, ccx - side // 2))
                y0 = max(0, min(h - side, ccy - side // 2))
                x1 = min(w, x0 + side)
                y1 = min(h, y0 + side)
                batches.append({"large": True, "box": (x0, y0, x1, y1), "ids": batch_ids})
            else:
                crop_w = min(w, self.TILE)
                crop_h = min(h, self.TILE)
                x0 = max(0, min(w - crop_w, ccx - crop_w // 2))
                y0 = max(0, min(h - crop_h, ccy - crop_h // 2))
                x1 = x0 + crop_w
                y1 = y0 + crop_h
                batches.append({"large": False, "box": (x0, y0, x1, y1), "ids": batch_ids})

        total_batches = len(batches)
        for b_idx, batch in enumerate(batches):
            if cancel_event is not None and cancel_event.is_set():
                raise HealCancelledError("Heal cancelled by user")

            if progress_cb is not None:
                progress_cb(b_idx, total_batches, stage_label)

            x0, y0, x1, y1 = batch["box"]
            crop_img = canvas[y0:y1, x0:x1]
            crop_all_mask = remaining[y0:y1, x0:x1]
            crop_labels = cc_labels[y0:y1, x0:x1]
            batch_ids = batch["ids"]
            if len(batch_ids) == 1:
                commit_local = (crop_labels == batch_ids[0]) & crop_all_mask
            else:
                in_batch = np.zeros(num_cc, dtype=bool)
                in_batch[batch_ids] = True
                commit_local = in_batch[crop_labels] & crop_all_mask
            crop_prot = prot_bool[y0:y1, x0:x1] if prot_bool is not None else None

            if not np.any(commit_local):
                continue

            ch, cw = crop_img.shape[:2]
            if lama is not None:
                # Density-aware LaMa hole expansion:
                # - In dense speck crops (>18% coverage), never dilate the hole or thin gaps collapse.
                # - Otherwise dilate the outer boundary of the batch's thick bokeh components
                #   (commit_local) so faint residual glow rims right outside the orb cannot trick
                #   LaMa's Fourier convolutions into extrapolating a bright white center, while
                #   never expanding thin neighboring masks or protected subjects.
                crop_cov = float(np.mean(crop_all_mask))
                if crop_cov > 0.18:
                    lama_hole_mask = crop_all_mask
                else:
                    lama_hole_mask = crop_all_mask | (
                        cv2.dilate(commit_local.astype(np.uint8), _K_LAMA_HOLE) > 0
                    )
                if crop_prot is not None:
                    lama_hole_mask = lama_hole_mask & (~crop_prot)

                if batch["large"]:
                    img_512 = cv2.resize(crop_img, (self.TILE, self.TILE), interpolation=cv2.INTER_AREA)
                    m_512 = (
                        cv2.resize(
                            lama_hole_mask.astype(np.uint8),
                            (self.TILE, self.TILE),
                            interpolation=cv2.INTER_NEAREST,
                        )
                        > 0
                    )
                    healed_512 = lama.inpaint_512(img_512, m_512)
                    healed_crop = cv2.resize(healed_512, (cw, ch), interpolation=cv2.INTER_CUBIC)
                else:
                    pad_b = self.TILE - ch
                    pad_r = self.TILE - cw
                    if pad_b > 0 or pad_r > 0:
                        img_512 = cv2.copyMakeBorder(crop_img, 0, pad_b, 0, pad_r, cv2.BORDER_REFLECT_101)
                        m_512 = (
                            cv2.copyMakeBorder(
                                lama_hole_mask.astype(np.uint8),
                                0,
                                pad_b,
                                0,
                                pad_r,
                                cv2.BORDER_CONSTANT,
                                value=0,
                            )
                            > 0
                        )
                        healed_512 = lama.inpaint_512(img_512, m_512)
                        healed_crop = healed_512[:ch, :cw]
                    else:
                        healed_crop = lama.inpaint_512(crop_img, lama_hole_mask)
            else:
                healed_crop = _telea_inpaint_patch(crop_img, crop_all_mask)

            healed_crop = _match_local_grain(
                crop_img, healed_crop, commit_local, full_mask_orig[y0:y1, x0:x1], cfg.grain_match, rng
            )
            canvas[y0:y1, x0:x1] = _feather_blend(
                crop_img, healed_crop, commit_local, crop_prot, cfg.feather_sigma
            )
            remaining[y0:y1, x0:x1][commit_local] = False
            patches += 1

            if progress_cb is not None:
                progress_cb(b_idx + 1, total_batches, stage_label)

        return patches

    def heal(
        self,
        rgb_f32: np.ndarray,
        mask_u8: np.ndarray,
        params: Optional[HealParams] = None,
        protect_mask: Optional[np.ndarray] = None,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        local_sigma: Optional[np.ndarray] = None,
    ) -> tuple[np.ndarray, HealStats]:
        """Heal masked backscatter regions while leaving clean pixels 100% untouched."""
        cfg = params or HealParams()
        h, w = rgb_f32.shape[:2]

        if local_sigma is not None and local_sigma.shape[:2] != (h, w):
            local_sigma = None

        remaining = mask_u8 > 127
        if protect_mask is not None:
            if protect_mask.shape[:2] != (h, w):
                prot_bool = cv2.resize(protect_mask, (w, h), interpolation=cv2.INTER_NEAREST) > 127
            else:
                prot_bool = protect_mask > 127
            remaining = remaining & (~prot_bool)
        else:
            prot_bool = None

        total_mask_pixels = int(np.count_nonzero(remaining))
        if total_mask_pixels == 0:
            return rgb_f32.copy(), HealStats(
                method_used=cfg.method, patches_processed=0, lama_patches=0, telea_patches=0, pixels_healed=0
            )

        req_method = cfg.method.lower()
        has_lama = self.lama_available
        if req_method in ("lama", "hybrid") and not has_lama:
            req_method = "telea"

        canvas = rgb_f32.copy()
        full_mask_orig = remaining.copy()
        rng = np.random.default_rng(cfg.seed)

        num_cc, cc_labels, cc_stats, _ = cv2.connectedComponentsWithStats(
            remaining.astype(np.uint8), connectivity=8
        )
        all_comps = []
        for cid in range(1, num_cc):
            x = int(cc_stats[cid, cv2.CC_STAT_LEFT])
            y = int(cc_stats[cid, cv2.CC_STAT_TOP])
            bw = int(cc_stats[cid, cv2.CC_STAT_WIDTH])
            bh = int(cc_stats[cid, cv2.CC_STAT_HEIGHT])
            area = int(cc_stats[cid, cv2.CC_STAT_AREA])
            all_comps.append(
                {
                    "id": cid,
                    "x": x,
                    "y": y,
                    "x2": x + bw,
                    "y2": y + bh,
                    "bw": bw,
                    "bh": bh,
                    "area": area,
                    "cx": x + bw // 2,
                    "cy": y + bh // 2,
                    "done": False,
                }
            )
        all_comps.sort(key=lambda c: (c["cy"] // 256, c["cx"] // 256, c["cy"], c["cx"]))

        lama_patches = 0
        telea_patches = 0
        dist_map: Optional[np.ndarray] = None
        if req_method in ("hybrid", "lama"):
            dist_map = cv2.distanceTransform(remaining.astype(np.uint8), cv2.DIST_L2, 5)

        if req_method == "hybrid":
            res_scale = float(np.clip(max(h, w) / 2400.0, 1.0, 2.2))
            eff_px = int(round(max(12, int(cfg.hybrid_lama_min_px)) * res_scale))
            eff_area = int(round(420 * res_scale * res_scale))
            eff_r = max(8.5, eff_px * 0.36)
            med_px = int(eff_px * 1.65)
            med_area = int(eff_area * 2.4)

            small_comps = []
            big_comps = []
            for c in all_comps:
                max_dim = max(c["bw"], c["bh"])
                area = c["area"]
                if max_dim <= eff_px and area <= eff_area:
                    small_comps.append(c)
                elif (
                    cfg.smooth_water_fast_telea
                    and max_dim <= med_px
                    and area <= med_area
                    and _is_smooth_open_water(rgb_f32, full_mask_orig, c, local_sigma)
                ):
                    small_comps.append(c)
                else:
                    # Thin/porous dense-speck webs (large bbox, small inscribed radius) heal cleanly
                    # with full-resolution local Telea instead of being squished to 512x512 LaMa.
                    y0, y1, x0, x1 = c["y"], c["y2"], c["x"], c["x2"]
                    cid = c["id"]
                    assert dist_map is not None
                    comp_d = dist_map[y0:y1, x0:x1][cc_labels[y0:y1, x0:x1] == cid]
                    max_r = float(comp_d.max()) if comp_d.size else 0.0
                    if max_r <= eff_r:
                        small_comps.append(c)
                    else:
                        big_comps.append(c)

            # 1. Heal all small specks instantaneously with tight-crop Telea + grain matching
            if small_comps:
                telea_patches = self._heal_telea_pass(
                    canvas,
                    remaining,
                    full_mask_orig,
                    cc_labels,
                    num_cc,
                    small_comps,
                    prot_bool,
                    cfg=cfg,
                    rng=rng,
                    cancel_event=cancel_event,
                    progress_cb=progress_cb,
                    stage_label="Fast-healing small specks",
                )

            # 2. Heal larger spots & soft bokeh orbs with LaMa AI
            if big_comps:
                if progress_cb is not None:
                    progress_cb(0, len(big_comps), "Loading LaMa AI model…")
                lama_engine = self._get_lama()
                lama_patches = self._heal_components_pass(
                    canvas,
                    remaining,
                    full_mask_orig,
                    cc_labels,
                    num_cc,
                    big_comps,
                    prot_bool,
                    lama=lama_engine,
                    cfg=cfg,
                    rng=rng,
                    cancel_event=cancel_event,
                    progress_cb=progress_cb,
                    stage_label="LaMa AI healing large bokeh",
                    dist_map=dist_map,
                )
            method_used = "hybrid"
        elif req_method == "lama":
            if progress_cb is not None:
                progress_cb(0, 1, "Loading LaMa AI model…")
            lama_engine = self._get_lama()
            lama_patches = self._heal_components_pass(
                canvas,
                remaining,
                full_mask_orig,
                cc_labels,
                num_cc,
                all_comps,
                prot_bool,
                lama=lama_engine,
                cfg=cfg,
                rng=rng,
                cancel_event=cancel_event,
                progress_cb=progress_cb,
                stage_label="LaMa AI healing",
                dist_map=dist_map,
            )
            method_used = "lama"
        else:
            telea_patches = self._heal_telea_pass(
                canvas,
                remaining,
                full_mask_orig,
                cc_labels,
                num_cc,
                all_comps,
                prot_bool,
                cfg=cfg,
                rng=rng,
                cancel_event=cancel_event,
                progress_cb=progress_cb,
                stage_label="Fast Telea healing",
            )
            method_used = "telea"

        return np.clip(canvas, 0.0, 1.0).astype(np.float32), HealStats(
            method_used=method_used,
            patches_processed=lama_patches + telea_patches,
            lama_patches=lama_patches,
            telea_patches=telea_patches,
            pixels_healed=total_mask_pixels,
        )
