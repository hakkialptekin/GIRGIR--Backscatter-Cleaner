"""Modular backscatter detectors.

Both the classical multi-scale detector (zero ML training) and the future
Option B ONNX U-Net detector share the exact same ``BaseDetector`` interface:
``detect(rgb_f32) -> DetectionResult(prob_map, bg_luma)``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


@dataclass
class DetectionResult:
    """Continuous probability map plus auxiliary local background brightness & texture."""

    prob_map: np.ndarray  # float32, shape (H, W), values in [0.0, 1.0]
    bg_luma: np.ndarray  # float32, shape (H, W), local background luminance [0.0, 1.0]
    detector_name: str
    local_sigma: np.ndarray | None = None  # float32, shape (H, W), backscatter-immune texture floor


class BaseDetector(ABC):
    """Common interface for classical and trained ONNX backscatter detectors."""

    name: str = "base"

    @abstractmethod
    def detect(self, rgb_f32: np.ndarray) -> DetectionResult:
        """Return per-pixel backscatter probability in [0, 1]."""


def _odd(n: float, min_val: int = 3, max_val: int = 31) -> int:
    v = int(round(n))
    v = max(min_val, min(max_val, v))
    return v if v % 2 == 1 else v + 1


def _resize_if_needed(arr: np.ndarray, w: int, h: int) -> np.ndarray:
    """Bilinearly resize ``arr`` to ``(h, w)`` only when its shape differs."""
    if arr.shape[0] == h and arr.shape[1] == w:
        return arr
    return cv2.resize(arr, (w, h), interpolation=cv2.INTER_LINEAR)


def _shadow_lifted_median(arr: np.ndarray, ksize: int, smooth_sigma: float) -> np.ndarray:
    """Fast 8-bit median in sqrt (shadow-lifted) space to preserve shadow precision."""
    arr_clip = np.clip(arr, 0.0, 1.0)
    min_dim = min(arr_clip.shape[0], arr_clip.shape[1])
    if min_dim < 5:
        return cv2.GaussianBlur(arr_clip, (0, 0), sigmaX=max(0.8, smooth_sigma)).astype(np.float32)

    k = _odd(ksize, min_val=5, max_val=25)
    if k >= min_dim:
        k = _odd(max(3, min_dim - 1), min_val=3, max_val=25)

    med_in = np.clip(np.round(np.sqrt(arr_clip) * 255.0), 0, 255).astype(np.uint8)
    med_u8 = cv2.medianBlur(med_in, k)
    bg = med_u8.astype(np.float32) * (1.0 / 255.0)
    bg *= bg
    return cv2.GaussianBlur(bg, (0, 0), sigmaX=smooth_sigma).astype(np.float32)


def _scale_background_and_gain(
    channel_clean: np.ndarray,
    ksize: int,
    downsample: int,
    c0: float,
    c1: float,
    c2: float,
    c3: float,
    weight: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Compute downsampled background, fused gain (with ridge penalty), local sigma, and work grid.

    Why shadow-lifted local median + negative deviation + 2-pass dense-snow recovery:
    - Shadow-lifting via ``sqrt`` before 8-bit ``cv2.medianBlur`` keeps fine precision in
      dark blue water without giving up OpenCV's fast uint8 median implementation.
    - Measuring local negative deviation ``max(0, bg - work)`` estimates true texture +
      ISO noise WITHOUT being inflated by bright white backscatter spots.
    - Conditional 2-pass recovery prevents dense marine snow from pulling the local
      median upward when a region has >12% bright coverage.
    - Hessian ridge penalty dampens linear bright edges/filaments while leaving circular
      Gaussian blobs (``ridge_ratio ~= 0.5``) and flat-top bokeh interiors (``lam1 ~= 0``)
      untouched.
    - Fusing noise/gradient/ridge terms into a single ``gain`` map cuts upsampling work
      before multiplying with the full-resolution positive residual.
    """
    h, w = channel_clean.shape
    ds = max(1, int(downsample))
    if ds > 1:
        sw = max(24, w // ds)
        sh = max(24, h // ds)
        work = cv2.resize(channel_clean, (sw, sh), interpolation=cv2.INTER_AREA)
    else:
        work = channel_clean

    min_dim = min(work.shape[0], work.shape[1])
    k = _odd(ksize, min_val=5, max_val=25)
    if k >= min_dim:
        k = _odd(max(3, min_dim - 1), min_val=3, max_val=25)

    # Shadow-lifted (sqrt) fast median background
    bg_small = _shadow_lifted_median(work, k, smooth_sigma=max(0.8, k * 0.14))

    # Backscatter-immune local noise & texture estimator using negative deviations only:
    # For zero-mean Gaussian/symmetric texture, E[max(0, -X)] ~= 0.399 * sigma -> *2.5 ~= sigma
    neg_dev = np.maximum(0.0, bg_small - work)
    local_sigma_small = cv2.GaussianBlur(neg_dev, (0, 0), sigmaX=max(1.5, k * 0.55)) * 2.5

    # Conditional 2-pass dense-snow background recovery
    bright_s = (work - bg_small) > (0.025 + 0.15 * bg_small + 3.0 * local_sigma_small)
    density_s = cv2.GaussianBlur(bright_s.astype(np.float32), (0, 0), sigmaX=max(2.0, k * 0.7))
    if float(density_s.max()) > 0.12:
        clean_w = (~bright_s).astype(np.float32)
        sig_bg = max(2.0, k * 0.45)
        num = cv2.GaussianBlur(work * clean_w, (0, 0), sigmaX=sig_bg)
        den = cv2.GaussianBlur(clean_w, (0, 0), sigmaX=sig_bg)
        bg_clean = np.where(den > 0.20, num / np.maximum(den, 1e-4), bg_small)
        blend = np.clip((density_s - 0.10) / 0.18, 0.0, 1.0)
        bg_small = bg_small * (1.0 - blend) + np.minimum(bg_small, bg_clean) * blend
        neg_dev_clean = np.maximum(0.0, bg_small - work)
        sig_clean = cv2.GaussianBlur(neg_dev_clean, (0, 0), sigmaX=max(1.5, k * 0.55)) * 2.5
        local_sigma_small = local_sigma_small * (1.0 - blend) + np.minimum(local_sigma_small, sig_clean) * blend

    # Macroscopic silhouette edges in the clean background (e.g. wreck outline)
    gx = cv2.Sobel(bg_small, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(bg_small, cv2.CV_32F, 0, 1, ksize=3)
    grad_small = cv2.GaussianBlur(cv2.magnitude(gx, gy) * 0.25, (0, 0), sigmaX=max(1.2, k * 0.28))

    # Hessian ridge penalty on downsampled residual
    res_s = np.maximum(0.0, work - bg_small)
    res_blur = cv2.GaussianBlur(res_s, (0, 0), sigmaX=max(1.0, k * 0.14))
    dxx = cv2.Sobel(res_blur, cv2.CV_32F, 2, 0, ksize=3)
    dyy = cv2.Sobel(res_blur, cv2.CV_32F, 0, 2, ksize=3)
    dxy = cv2.Sobel(res_blur, cv2.CV_32F, 1, 1, ksize=3)
    trace = dxx + dyy
    disc = np.sqrt(np.maximum(0.0, (dxx - dyy) ** 2 + 4.0 * dxy * dxy))
    lam1 = 0.5 * (trace - disc)
    lam2 = 0.5 * (trace + disc)
    nlam1 = np.maximum(0.0, -lam1)
    nlam2 = np.maximum(0.0, -lam2)
    ridge_ratio = np.clip(nlam1 / (nlam1 + nlam2 + 1e-5), 0.0, 1.0)
    ridge_pen = (
        1.0
        - 0.72
        * np.clip((ridge_ratio - 0.78) / 0.18, 0.0, 1.0)
        * np.clip((nlam1 - 0.008) / 0.025, 0.0, 1.0)
    )

    denom_s = c0 + c1 * bg_small + c2 * local_sigma_small + c3 * grad_small
    gain_small = ((weight * ridge_pen) / np.maximum(denom_s, 1e-5)).astype(np.float32)

    return bg_small.astype(np.float32), gain_small, local_sigma_small.astype(np.float32), work


class ClassicalBackscatterDetector(BaseDetector):
    """Multi-scale Shadow-Lifted Median + Red-Residual + Texture/Ridge Z-Score detector.

    Designed for real high-res underwater photography (up to 60 MP):
    - Detects pinpoint silt, medium organic snow, and large soft bokeh orbs.
    - Uses shadow-lifted fast median with conditional 2-pass dense-snow recovery.
    - Fuses red-channel residual SNR weighted by underwater red attenuation.
    - Rejects textured subjects, linear ridges, dark-rim dipoles, vivid/off-tint
      highlights, and large foreground/border-connected subject appendages.
    - Sharp squared Hill-curve probability mapping keeps clean water near 0.0.
    """

    name = "classical_multiscale"

    def __init__(self, include_large_bokeh: bool = True):
        self.include_large_bokeh = include_large_bokeh

    def detect(self, rgb_f32: np.ndarray) -> DetectionResult:
        if rgb_f32.ndim != 3 or rgb_f32.shape[2] != 3:
            raise ValueError(f"Expected (H, W, 3) float32 RGB image, got {rgb_f32.shape}")

        if rgb_f32.dtype != np.float32 or not rgb_f32.flags.c_contiguous:
            rgb_f32 = np.ascontiguousarray(rgb_f32, dtype=np.float32)

        h, w = rgb_f32.shape[:2]
        max_dim = max(h, w)

        # Fast Rec.709 luminance via OpenCV SIMD transform
        luma_weights = np.array([[0.2126, 0.7152, 0.0722]], dtype=np.float32)
        luma = cv2.transform(rgb_f32, luma_weights).reshape(h, w)

        # Mild pre-denoise kills single-pixel Bayer/ISO hot grain before spot comparison
        pre_sigma = float(np.clip(max_dim / 2600.0, 0.65, 1.35))
        luma_clean = cv2.GaussianBlur(luma, (0, 0), sigmaX=pre_sigma)
        del luma

        # Scale 1: Fine silt & sharp specks
        ds1 = max(1, int(round(max_dim / 2200.0)))
        bg1_s, gain1_s, sig1_s, work1_s = _scale_background_and_gain(
            luma_clean, ksize=9, downsample=ds1, c0=0.022, c1=0.22, c2=4.8, c3=3.8, weight=1.0
        )
        bg1 = _resize_if_needed(bg1_s, w, h)
        gain1 = _resize_if_needed(gain1_s, w, h)
        snr1 = np.maximum(0.0, luma_clean - bg1) * gain1
        del bg1, gain1, gain1_s

        # Scale 2: Medium marine snow
        ds2 = max(2, int(round(max_dim / 950.0)))
        bg2_s, gain2_s, sig2_s, work2_s = _scale_background_and_gain(
            luma_clean, ksize=13, downsample=ds2, c0=0.024, c1=0.24, c2=5.2, c3=4.2, weight=0.94
        )
        bg2 = _resize_if_needed(bg2_s, w, h)
        gain2 = _resize_if_needed(gain2_s, w, h)
        snr2 = np.maximum(0.0, luma_clean - bg2) * gain2
        del gain2, gain2_s

        # Scale 3: Large soft out-of-focus bokeh orbs
        snr3: np.ndarray | None = None
        if self.include_large_bokeh:
            ds3 = max(4, int(round(max_dim / 460.0)))
            bg3_s, gain3_s, _, _ = _scale_background_and_gain(
                luma_clean, ksize=15, downsample=ds3, c0=0.026, c1=0.26, c2=6.0, c3=5.0, weight=0.86
            )
            bg3 = _resize_if_needed(bg3_s, w, h)
            gain3 = _resize_if_needed(gain3_s, w, h)
            snr3 = np.maximum(0.0, luma_clean - bg3) * gain3
            del bg3, gain3, bg3_s, gain3_s

        # Wide dark-subject silhouette adjacency suppression:
        # Protects bright gear/markings (e.g. white scuba tanks, camera domes) attached to
        # dark foreground/background subjects while keeping Scale 1 fine silt detectable.
        if max_dim > 96:
            scale_96 = 96.0 / float(max_dim)
            w96 = max(24, int(round(w * scale_96)))
            h96 = max(24, int(round(h * scale_96)))
            work_96 = cv2.resize(luma_clean, (w96, h96), interpolation=cv2.INTER_AREA)
        else:
            work_96 = luma_clean
        bg_96 = _shadow_lifted_median(work_96, ksize=25, smooth_sigma=2.0)

        if max_dim > 320:
            scale_320 = 320.0 / float(max_dim)
            w320 = max(24, int(round(w * scale_320)))
            h320 = max(24, int(round(h * scale_320)))
            work_320 = cv2.resize(luma_clean, (w320, h320), interpolation=cv2.INTER_AREA)
        else:
            work_320 = luma_clean
            h320, w320 = h, w
        bg_wide_320 = _resize_if_needed(bg_96, w320, h320)

        dark_subject_w: np.ndarray | None = None
        below = ((bg_wide_320 - work_320) > np.maximum(0.045, 0.18 * bg_wide_320)).astype(np.uint8)
        n_dk, lbl_dk, st_dk, _ = cv2.connectedComponentsWithStats(below, connectivity=8)
        if n_dk > 1:
            total_area_320 = float(h320 * w320)
            keep_dk = np.zeros(n_dk, dtype=np.uint8)
            for cid in range(1, n_dk):
                if int(st_dk[cid, cv2.CC_STAT_AREA]) > 0.008 * total_area_320:
                    keep_dk[cid] = 1
            if np.any(keep_dk):
                dk_m = keep_dk[lbl_dk].astype(np.float32)
                dk_r = max(5, int(round(max(h320, w320) * 0.048)))
                k_dk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * dk_r + 1, 2 * dk_r + 1))
                dk_m = cv2.dilate(dk_m, k_dk)
                dk_m = cv2.GaussianBlur(dk_m, (0, 0), sigmaX=2.5)
                dark_subject_w = _resize_if_needed(dk_m, w, h).astype(np.float32)
                snr2 *= 1.0 - 0.78 * dark_subject_w
                if snr3 is not None:
                    snr3 *= 1.0 - 0.88 * dark_subject_w

        snr = snr1
        np.maximum(snr, snr2, out=snr)
        del snr2
        if snr3 is not None:
            np.maximum(snr, snr3, out=snr)
            del snr3

        # Red-channel underwater residual SNR fusion (backscatter boosts red strongly in blue water)
        red_clean = cv2.GaussianBlur(cv2.extractChannel(rgb_f32, 0), (0, 0), sigmaX=pre_sigma)
        bg_r1_s, gain_r1_s, _, _ = _scale_background_and_gain(
            red_clean, ksize=9, downsample=ds1, c0=0.022, c1=0.22, c2=4.8, c3=3.8, weight=1.0
        )
        bg_r1 = _resize_if_needed(bg_r1_s, w, h)
        gain_r1 = _resize_if_needed(gain_r1_s, w, h)
        snr_red = np.maximum(0.0, red_clean - bg_r1) * gain_r1
        del bg_r1, gain_r1, bg_r1_s, gain_r1_s

        bg_r2_s, gain_r2_s, _, _ = _scale_background_and_gain(
            red_clean, ksize=13, downsample=ds2, c0=0.024, c1=0.24, c2=5.2, c3=4.2, weight=0.94
        )
        bg_r2 = _resize_if_needed(bg_r2_s, w, h)
        gain_r2 = _resize_if_needed(gain_r2_s, w, h)
        snr_r2 = np.maximum(0.0, red_clean - bg_r2) * gain_r2
        if dark_subject_w is not None:
            snr_r2 *= 1.0 - 0.82 * dark_subject_w
            del dark_subject_w
        np.maximum(snr_red, snr_r2, out=snr_red)
        del snr_r2, bg_r2, gain_r2, gain_r2_s, red_clean

        water_red_s = np.clip((bg2_s - bg_r2_s) / (bg2_s + 0.08), 0.0, 1.0).astype(np.float32)
        water_red_factor = _resize_if_needed(water_red_s, w, h)
        np.maximum(snr, snr_red * (0.35 + 0.65 * water_red_factor), out=snr)
        del snr_red, water_red_factor, water_red_s, bg_r2_s

        # Tight dark-rim dipole dampening on Scale 1 downsampled grid
        dark_dip_s = np.maximum(0.0, bg1_s - work1_s)
        k_dip = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        near_dark_s = cv2.dilate(dark_dip_s, k_dip)
        dip_thr = np.maximum(0.08, 4.5 * sig1_s)
        dipole_pen_s = (1.0 - 0.68 * np.clip((near_dark_s - dip_thr) / 0.14, 0.0, 1.0)).astype(np.float32)
        snr *= _resize_if_needed(dipole_pen_s, w, h)
        del dark_dip_s, near_dark_s, dip_thr, dipole_pen_s, bg1_s, work1_s

        # Fast downsampled auto-calibrated strobe tint + saturation penalty
        ds_col = max(2, ds2)
        sh_col, sw_col = bg2_s.shape if ds_col == ds2 else (max(16, h // ds_col), max(16, w // ds_col))
        rgb_s = np.clip(cv2.resize(rgb_f32, (sw_col, sh_col), interpolation=cv2.INTER_AREA), 0.0, 1.0)
        bg_rgb_s = _shadow_lifted_median(rgb_s, ksize=13, smooth_sigma=max(0.8, 13 * 0.14))
        delta_rgb_s = np.maximum(0.0, rgb_s - bg_rgb_s)

        rs, gs, bs = cv2.split(rgb_s)
        c_max_s = cv2.max(cv2.max(rs, gs), bs)
        c_min_s = cv2.min(cv2.min(rs, gs), bs)
        sat_s = (c_max_s - c_min_s) / (c_max_s + 1e-4)
        bg_sat_s = cv2.GaussianBlur(sat_s, (0, 0), 3.0)

        dr, dg, db = cv2.split(delta_rgb_s)
        norm_s = np.sqrt(dr * dr + dg * dg + db * db)

        # Reuse Scale 2 luma residual and sigma when grids match
        if bg2_s.shape == (sh_col, sw_col):
            luma_res_s = work2_s - bg2_s
            sig_col_s = sig2_s
        else:
            luma_res_s = cv2.resize(work2_s - bg2_s, (sw_col, sh_col), interpolation=cv2.INTER_LINEAR)
            sig_col_s = cv2.resize(sig2_s, (sw_col, sh_col), interpolation=cv2.INTER_LINEAR)

        white = np.array([1.0, 1.0, 1.0], dtype=np.float32) / np.float32(np.sqrt(3.0))
        c_strobe = white
        sig_thr = max(0.025, float(np.percentile(sig_col_s, 65)))
        seed_mask = (
            (luma_res_s > np.maximum(0.06, 4.0 * sig_col_s))
            & (sat_s < 0.45)
            & (sig_col_s <= sig_thr)
            & (norm_s > 0.08)
        )
        n_seeds = int(np.count_nonzero(seed_mask))
        if n_seeds >= 12:
            vecs = delta_rgb_s[seed_mask] / (norm_s[seed_mask, None] + 1e-5)
            est = np.median(vecs, axis=0).astype(np.float32)
            est_norm = float(np.linalg.norm(est))
            if est_norm > 1e-4:
                est /= est_norm
                # Clamp chromatic drift from neutral white prior
                est = 0.4 * white + 0.6 * est
                est /= max(float(np.linalg.norm(est)), 1e-5)
                blend_w = min(0.60, n_seeds / 80.0)
                c_strobe = (1.0 - blend_w) * white + blend_w * est
                c_strobe /= max(float(np.linalg.norm(c_strobe)), 1e-5)

        cos_sim = (dr * c_strobe[0] + dg * c_strobe[1] + db * c_strobe[2]) / (norm_s + 1e-5)
        off_t = np.clip((0.90 - cos_sim) / (0.90 - 0.72), 0.0, 1.0)
        tint_pen_s = np.where(norm_s > 0.05, 1.0 - 0.78 * off_t, 1.0).astype(np.float32)
        sat_pen_s = np.where((sat_s > 0.55) & (sat_s > bg_sat_s + 0.12), 0.35, 1.0).astype(np.float32)
        color_pen_s = np.minimum(tint_pen_s, sat_pen_s)
        snr *= _resize_if_needed(color_pen_s, w, h)
        del rgb_s, bg_rgb_s, delta_rgb_s, sat_s, bg_sat_s, norm_s, tint_pen_s, sat_pen_s, color_pen_s

        # 360° background isolation / subject-appendage suppression (~640 px grid)
        if max_dim > 640:
            scale_m = 640.0 / float(max_dim)
            mw = max(24, int(round(w * scale_m)))
            mh = max(24, int(round(h * scale_m)))
            work_m = cv2.resize(luma_clean, (mw, mh), interpolation=cv2.INTER_AREA)
        else:
            work_m = luma_clean
            mh, mw = h, w

        max_m = max(mh, mw)
        if max_m > 220:
            scale_b = 220.0 / float(max_m)
            bw_m = max(16, int(round(mw * scale_b)))
            bh_m = max(16, int(round(mh * scale_b)))
            work_b = cv2.resize(work_m, (bw_m, bh_m), interpolation=cv2.INTER_AREA)
        else:
            work_b = work_m
        bg_b = _shadow_lifted_median(work_b, ksize=25, smooth_sigma=2.0)
        bg_macro = _resize_if_needed(bg_b, mw, mh)
        sig_m = cv2.GaussianBlur(np.maximum(0.0, bg_macro - work_m), (0, 0), sigmaX=4.0) * 2.5
        above = ((work_m - bg_macro) > np.maximum(0.055, 0.18 * bg_macro + 2.5 * sig_m)).astype(np.uint8)
        num_cc, labels_m, stats_m, _ = cv2.connectedComponentsWithStats(above, connectivity=8)
        if num_cc > 1:
            total_area_m = float(mh * mw)
            keep_lut = np.zeros(num_cc, dtype=np.uint8)
            for cid in range(1, num_cc):
                x = int(stats_m[cid, cv2.CC_STAT_LEFT])
                y = int(stats_m[cid, cv2.CC_STAT_TOP])
                bw = int(stats_m[cid, cv2.CC_STAT_WIDTH])
                bh = int(stats_m[cid, cv2.CC_STAT_HEIGHT])
                area = int(stats_m[cid, cv2.CC_STAT_AREA])
                touches_border = (x == 0) or (y == 0) or (x + bw >= mw) or (y + bh >= mh)
                bbox_fill = area / max(1, bw * bh)
                elongated_border = (
                    touches_border
                    and (area > 0.0004 * total_area_m)
                    and (max(bw, bh) / max(1, min(bw, bh)) >= 1.8)
                )
                near_top_wave = (
                    (y <= max(4, int(mh * 0.06)))
                    and (area > 0.0005 * total_area_m)
                    and (bw / max(1, bh) >= 1.8)
                )
                if (
                    area > 0.012 * total_area_m
                    or (touches_border and area > 0.0018 * total_area_m)
                    or elongated_border
                    or near_top_wave
                    or (area > 0.0018 * total_area_m and bbox_fill < 0.25)
                ):
                    keep_lut[cid] = 1
            if np.any(keep_lut):
                subject_mask_m = keep_lut[labels_m].astype(np.float32)
                k_sub = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
                subject_mask_m = cv2.dilate(subject_mask_m, k_sub)
                subject_mask_m = cv2.GaussianBlur(subject_mask_m, (0, 0), sigmaX=1.2)
                subject_weight = _resize_if_needed(subject_mask_m, w, h)
                snr *= 1.0 - 0.78 * subject_weight

        # Squared Hill curve crushes low-SNR noise/wreck texture near 0 while keeping true spots crisp
        snr = np.maximum(0.0, snr)
        snr2_sq = snr * snr
        prob_map = np.clip(snr2_sq / (snr2_sq + 0.32), 0.0, 1.0).astype(np.float32)

        # Upsample minimum texture floor once
        if sig2_s.shape != sig1_s.shape:
            sig2_at_s1 = cv2.resize(sig2_s, (sig1_s.shape[1], sig1_s.shape[0]), interpolation=cv2.INTER_LINEAR)
        else:
            sig2_at_s1 = sig2_s
        sig_min_s = np.minimum(sig1_s, sig2_at_s1)
        local_sigma = _resize_if_needed(sig_min_s, w, h).astype(np.float32)

        return DetectionResult(
            prob_map=prob_map,
            bg_luma=np.clip(bg2, 0.0, 1.0).astype(np.float32),
            detector_name=self.name,
            local_sigma=local_sigma,
        )


def _hann_window_2d(size: int) -> np.ndarray:
    """2D raised-cosine blending window for seamless overlapping tile stitching."""
    w1d = np.hanning(size).astype(np.float32)
    w1d = np.maximum(w1d, 0.05)
    return np.outer(w1d, w1d)


class OnnxBackscatterDetector(BaseDetector):
    """Drop-in Option B trained ONNX segmentation detector (tiled multi-scale)."""

    def __init__(
        self,
        model_path: Path | str,
        tile_size: int = 512,
        overlap: int = 64,
        multi_scale: bool = True,
        apply_sigmoid: bool = True,
    ):
        from .ort_utils import create_ort_session

        self.model_path = Path(model_path)
        if not self.model_path.exists():
            raise FileNotFoundError(f"ONNX detector model not found: {self.model_path}")

        self.name = f"onnx:{self.model_path.stem}"
        self.tile_size = int(tile_size)
        self.overlap = int(overlap)
        self.multi_scale = multi_scale
        self.apply_sigmoid = apply_sigmoid

        self.session, self.provider, self.device_name = create_ort_session(
            self.model_path,
            cpu_threads_cap=8,
            prefer_gpu=True,
        )
        self.input_name = self.session.get_inputs()[0].name
        self.output_name = self.session.get_outputs()[0].name

    def _run_tiled(self, rgb_f32: np.ndarray) -> np.ndarray:
        h, w = rgb_f32.shape[:2]
        ts = self.tile_size
        stride = max(32, ts - self.overlap)
        win = _hann_window_2d(ts)

        pad_h = max(0, ts - h)
        pad_w = max(0, ts - w)
        if pad_h > 0 or pad_w > 0:
            padded = cv2.copyMakeBorder(rgb_f32, 0, pad_h, 0, pad_w, cv2.BORDER_REFLECT_101)
        else:
            padded = rgb_f32

        ph, pw = padded.shape[:2]
        acc = np.zeros((ph, pw), dtype=np.float32)
        wsum = np.zeros((ph, pw), dtype=np.float32)

        ys = list(range(0, max(1, ph - ts + 1), stride))
        if ys[-1] != ph - ts:
            ys.append(ph - ts)
        xs = list(range(0, max(1, pw - ts + 1), stride))
        if xs[-1] != pw - ts:
            xs.append(pw - ts)

        for y in ys:
            for x in xs:
                tile = padded[y : y + ts, x : x + ts, :]
                inp = np.ascontiguousarray(np.transpose(tile, (2, 0, 1))[None, ...], dtype=np.float32)
                try:
                    out = self.session.run([self.output_name], {self.input_name: inp})[0][0, 0]
                except Exception:
                    if self.provider == "CPUExecutionProvider":
                        raise
                    from .ort_utils import create_cpu_ort_session

                    self.session = create_cpu_ort_session(self.model_path, cpu_threads_cap=8)
                    self.provider = "CPUExecutionProvider"
                    self.device_name = "CPU"
                    out = self.session.run([self.output_name], {self.input_name: inp})[0][0, 0]
                if self.apply_sigmoid and (out.min() < 0.0 or out.max() > 1.0):
                    out = 1.0 / (1.0 + np.exp(-np.clip(out, -30.0, 30.0)))
                acc[y : y + ts, x : x + ts] += out.astype(np.float32) * win
                wsum[y : y + ts, x : x + ts] += win

        prob = acc / np.maximum(wsum, 1e-6)
        return np.clip(prob[:h, :w], 0.0, 1.0)

    def detect(self, rgb_f32: np.ndarray) -> DetectionResult:
        h, w = rgb_f32.shape[:2]
        prob_fine = self._run_tiled(rgb_f32)

        if self.multi_scale and max(h, w) > self.tile_size * 1.4:
            scale = 0.4
            small = cv2.resize(
                rgb_f32,
                (max(64, int(round(w * scale))), max(64, int(round(h * scale)))),
                interpolation=cv2.INTER_AREA,
            )
            prob_coarse_small = self._run_tiled(small)
            prob_coarse = cv2.resize(prob_coarse_small, (w, h), interpolation=cv2.INTER_LINEAR)
            prob = np.maximum(prob_fine, prob_coarse)
        else:
            prob = prob_fine

        luma = (
            0.2126 * rgb_f32[:, :, 0]
            + 0.7152 * rgb_f32[:, :, 1]
            + 0.0722 * rgb_f32[:, :, 2]
        ).astype(np.float32)
        bg_luma = cv2.GaussianBlur(luma, (0, 0), sigmaX=12.0, sigmaY=12.0)

        return DetectionResult(
            prob_map=prob.astype(np.float32),
            bg_luma=np.clip(bg_luma, 0.0, 1.0).astype(np.float32),
            detector_name=self.name,
        )
