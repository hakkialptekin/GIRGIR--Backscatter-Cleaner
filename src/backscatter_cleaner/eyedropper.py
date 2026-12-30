"""Interactive Backscatter Eyedropper: sample one spot and match all similar spots."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import Optional

import cv2
import numpy as np

from .mask_ops import MaskStats

_LUMA_WEIGHTS = np.array([[0.2126, 0.7152, 0.0722]], dtype=np.float32)


def _rgb_to_luma(rgb_f32: np.ndarray) -> np.ndarray:
    """Fast Rec.709 luminance conversion using OpenCV SIMD ``cv2.transform``."""
    return cv2.transform(rgb_f32, _LUMA_WEIGHTS).reshape(rgb_f32.shape[:2])


@lru_cache(maxsize=32)
def _ellipse_kernel(radius: int) -> np.ndarray:
    k = 2 * radius + 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))


@dataclass
class EyedropperSample:
    """Extracted optical & geometric signature of a user-clicked backscatter spot."""

    id: str
    nx: float  # Snapped normalized X in [0, 1]
    ny: float  # Snapped normalized Y in [0, 1]
    peak_rgb: list[float]  # [R, G, B] at spot peak
    bg_rgb: list[float]  # [R, G, B] of local water/background immediately around spot
    delta_rgb: list[float]  # peak_rgb - bg_rgb (positive strobe reflection vector)
    delta_luma: float  # Luminance jump above local background
    bg_luma: float  # Local background luminance
    est_area_px: int  # Estimated spot area at full image resolution
    est_radius_px: float  # Estimated spot radius in full-res pixels
    local_sigma: float  # Local texture/noise level where user clicked
    negative: bool = False  # True for Shift+Click exclusion samples

    def to_dict(self) -> dict:
        return asdict(self)


def _odd(n: float, lo: int = 5, hi: int = 25) -> int:
    v = int(round(n))
    v = max(lo, min(hi, v))
    return v if v % 2 == 1 else v + 1


def _median_rgb_background(rgb_f32: np.ndarray, radius_px: float) -> np.ndarray:
    """Fast 3-channel local median background sized to cleanly remove spots of ``radius_px``."""
    h, w = rgb_f32.shape[:2]
    # Kernel diameter should be ~3x spot diameter so spot occupies < 25% of median window
    target_k = max(9.0, radius_px * 5.0)
    ds = max(1, int(round(target_k / 13.0)))
    # Also cap internal resolution for speed on huge images
    max_dim = max(h, w)
    if max_dim / ds > 1600:
        ds = max(ds, int(np.ceil(max_dim / 1600.0)))

    if ds > 1:
        sw = max(24, w // ds)
        sh = max(24, h // ds)
        work = cv2.resize(rgb_f32, (sw, sh), interpolation=cv2.INTER_AREA)
    else:
        work = rgb_f32

    k = _odd(target_k / ds, lo=5, hi=21)
    # Shadow-lifted sqrt domain gives better median precision in dark underwater regions
    work_lifted = np.sqrt(np.clip(work, 0.0, 1.0))
    work_u8 = np.clip(np.round(work_lifted * 255.0), 0, 255).astype(np.uint8)
    med_u8 = cv2.medianBlur(work_u8, k)
    bg_lifted = med_u8.astype(np.float32) * (1.0 / 255.0)
    bg_small = bg_lifted * bg_lifted
    bg_small = cv2.GaussianBlur(bg_small, (0, 0), sigmaX=max(0.7, k * 0.12))

    if ds > 1:
        return cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    return bg_small.astype(np.float32)


def extract_spot_sample(
    rgb_full: np.ndarray,
    nx: float,
    ny: float,
    sample_id: str,
    local_sigma_map: Optional[np.ndarray] = None,
    snap_radius_px: Optional[int] = None,
    negative: bool = False,
) -> EyedropperSample:
    """Snap tightly to the backscatter peak right under (nx, ny) and extract its signature."""
    h, w = rgb_full.shape[:2]
    cx = int(np.clip(round(nx * (w - 1)), 0, w - 1))
    cy = int(np.clip(round(ny * (h - 1)), 0, h - 1))

    # Scale context patch with image resolution, but keep peak snapping TIGHT so the pin
    # never jumps away from the exact speck the user clicked onto a nearby brighter spot.
    res_scale = float(np.clip(max(h, w) / 1800.0, 0.6, 3.0))
    patch_rad = int(round(96 * res_scale))
    if snap_radius_px is not None:
        snap_rad = int(np.clip(snap_radius_px, 0, max(6, int(round(14 * res_scale)))))
    else:
        snap_rad = max(3, int(round(5 * res_scale)))

    x0 = max(0, cx - patch_rad)
    y0 = max(0, cy - patch_rad)
    x1 = min(w, cx + patch_rad)
    y1 = min(h, cy + patch_rad)

    patch = rgb_full[y0:y1, x0:x1]
    ph, pw = patch.shape[:2]
    lx = cx - x0
    ly = cy - y0

    # Compute local median background across two patch scales to cover both tiny specs and large bokeh
    bg_small = _median_rgb_background(patch, radius_px=max(4.0, 5.0 * res_scale))
    bg_large = _median_rgb_background(patch, radius_px=max(14.0, 18.0 * res_scale))

    luma_p = _rgb_to_luma(patch)
    luma_smooth = cv2.GaussianBlur(luma_p, (0, 0), sigmaX=max(0.5, 0.6 * res_scale))
    bg_luma_s = _rgb_to_luma(bg_small)
    bg_luma_l = _rgb_to_luma(bg_large)

    dl_s = np.maximum(0.0, luma_smooth - bg_luma_s)
    dl_l = np.maximum(0.0, luma_smooth - bg_luma_l)
    dl_best = np.maximum(dl_s, dl_l)

    if snap_rad == 0:
        px, py = lx, ly
    else:
        # Tight, strongly center-weighted snap: nudges a few pixels to the peak of THIS spot only
        sy0 = max(0, ly - snap_rad)
        sy1 = min(ph, ly + snap_rad + 1)
        sx0 = max(0, lx - snap_rad)
        sx1 = min(pw, lx + snap_rad + 1)
        win = dl_best[sy0:sy1, sx0:sx1]
        yy, xx = np.ogrid[sy0:sy1, sx0:sx1]
        dist = np.sqrt((xx - lx) ** 2 + (yy - ly) ** 2).astype(np.float32)
        in_circle = dist <= float(snap_rad) + 0.5
        prox_weight = np.exp(-0.5 * (dist / max(1.8, snap_rad * 0.48)) ** 2)
        weighted = np.where(in_circle, win * (0.18 + 0.82 * prox_weight), -1.0)

        best_flat = int(np.argmax(weighted))
        by_rel, bx_rel = np.unravel_index(best_flat, win.shape)
        cand_y = sy0 + int(by_rel)
        cand_x = sx0 + int(bx_rel)
        # Only move away from exact click if candidate is genuinely brighter than clicked point
        if float(dl_best[cand_y, cand_x]) > float(dl_best[ly, lx]) * 1.12:
            px, py = cand_x, cand_y
        else:
            px, py = lx, ly

    # Pick whichever scale gave stronger contrast at the snapped peak
    use_large = float(dl_l[py, px]) > float(dl_s[py, px]) * 1.15
    bg_rgb_patch = bg_large if use_large else bg_small
    dl_patch = dl_l if use_large else dl_s
    bg_luma_patch = bg_luma_l if use_large else bg_luma_s

    peak_dl = float(dl_patch[py, px])
    # Fallback if user clicked a very flat/faint point: still use local difference vs outer ring
    if peak_dl < 0.012:
        peak_dl = max(0.015, float(luma_smooth[py, px] - np.median(luma_smooth)))

    peak_rgb = patch[py, px].astype(np.float32)
    bg_rgb = bg_rgb_patch[py, px].astype(np.float32)
    delta_rgb = np.maximum(0.0, peak_rgb - bg_rgb)
    bg_luma = float(bg_luma_patch[py, px])

    # Estimate spot area & radius by finding the connected component at 42% of peak contrast
    half_bin = (dl_patch >= max(0.01, peak_dl * 0.42)).astype(np.uint8)
    n_cc, cc_labels, cc_stats, _ = cv2.connectedComponentsWithStats(half_bin, connectivity=8)
    lbl = int(cc_labels[py, px])
    if lbl > 0:
        est_area = int(cc_stats[lbl, cv2.CC_STAT_AREA])
    else:
        est_area = max(4, int(round(12 * res_scale * res_scale)))
    est_area = max(3, min(est_area, 60000))
    est_radius = float(np.sqrt(est_area / np.pi))

    # Measure backscatter-immune local noise/texture at clicked neighborhood
    full_x = x0 + px
    full_y = y0 + py
    if local_sigma_map is not None:
        loc_sig = float(local_sigma_map[full_y, full_x])
    else:
        neg = np.maximum(0.0, bg_luma_patch - luma_smooth)
        loc_sig = float(np.mean(neg) * 2.5)

    return EyedropperSample(
        id=sample_id,
        nx=float(full_x) / max(1.0, float(w - 1)),
        ny=float(full_y) / max(1.0, float(h - 1)),
        peak_rgb=[round(float(v), 4) for v in peak_rgb],
        bg_rgb=[round(float(v), 4) for v in bg_rgb],
        delta_rgb=[round(float(v), 4) for v in delta_rgb],
        delta_luma=round(peak_dl, 4),
        bg_luma=round(bg_luma, 4),
        est_area_px=est_area,
        est_radius_px=round(est_radius, 2),
        local_sigma=round(loc_sig, 4),
        negative=bool(negative),
    )


def match_similar_spots(
    rgb_work: np.ndarray,
    samples: list[EyedropperSample],
    tolerance: float = 0.45,
    halo_px: int = 3,
    roundness: float = 0.22,
    scale_to_full: float = 1.0,
    local_sigma_work: Optional[np.ndarray] = None,
    protect_mask: Optional[np.ndarray] = None,
    add_mask: Optional[np.ndarray] = None,
    negative_samples: Optional[list[EyedropperSample]] = None,
) -> tuple[np.ndarray, MaskStats]:
    """Find and mask all backscatter points similar to the user's eyedropper sample(s).

    Matches each sample by:
    1. Positive brightness jump (``delta_luma``) at the sample's spatial scale
    2. Color/strobe reflection tint (cosine + L2 distance on ``delta_rgb`` & ``peak_rgb``)
    3. Local water/background brightness proximity (gradient-invariant relative bounds)
    4. Backscatter-immune texture rejection (protects crusty wrecks/coral unless sampled there)
    5. Connected-component area and rotation-invariant shape filtering around ``est_area_px``
    """
    h, w = rgb_work.shape[:2]
    if not samples:
        empty = np.zeros((h, w), dtype=np.uint8)
        return empty, MaskStats(spot_count=0, mask_pixels=0, coverage_pct=0.0)

    tol = float(np.clip(tolerance, 0.05, 0.95))
    area_scale = scale_to_full * scale_to_full
    luma_work = _rgb_to_luma(rgb_work)

    # Mild denoise proportional to working image size
    pre_sig = float(np.clip(max(h, w) / 2600.0, 0.55, 1.2))
    rgb_smooth = cv2.GaussianBlur(rgb_work, (0, 0), sigmaX=pre_sig)
    luma_smooth = cv2.GaussianBlur(luma_work, (0, 0), sigmaX=pre_sig)

    # Precompute negative sample vectors once (if any)
    neg_vecs: list[tuple[np.ndarray, np.ndarray, float]] = []
    if negative_samples:
        for neg in negative_samples:
            neg_vecs.append(
                (
                    np.array(neg.delta_rgb, dtype=np.float32),
                    np.array(neg.peak_rgb, dtype=np.float32),
                    float(neg.bg_luma),
                )
            )

    # Cache median RGB backgrounds by rounded radius bucket so multiple similar clicks are free
    bg_cache: dict[int, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}

    def get_bg(rad_work: float):
        bucket = max(3, int(round(rad_work / 3.0)) * 3)
        if bucket not in bg_cache:
            bg_rgb = _median_rgb_background(rgb_smooth, radius_px=float(bucket))
            bg_l = _rgb_to_luma(bg_rgb)
            # Compute backscatter-immune local texture floor if not provided
            if local_sigma_work is not None:
                sig = local_sigma_work
            else:
                neg = np.maximum(0.0, bg_l - luma_smooth)
                sig = cv2.GaussianBlur(neg, (0, 0), sigmaX=max(3.0, bucket * 1.4)) * 2.5
            bg_cache[bucket] = (bg_rgb, bg_l, sig)
        return bg_cache[bucket]

    combined_tiers = {
        1: np.zeros((h, w), dtype=np.uint8),
        2: np.zeros((h, w), dtype=np.uint8),
        3: np.zeros((h, w), dtype=np.uint8),
    }
    total_spots = 0

    max_bg_diff = 0.14 + 0.40 * tol
    max_color_dist = 0.14 + 0.38 * tol
    max_color_dist_sq = max_color_dist * max_color_dist
    min_cos = max(0.72, 0.96 - 0.22 * tol)
    min_cos_sq = min_cos * min_cos
    snr_floor = max(1.3, 2.3 - 1.1 * tol)
    res_halo_scale = float(np.clip(max(h, w) / 1800.0, 0.5, 1.0))
    eff_round = roundness * (1.0 - 0.35 * tol)

    for samp in samples:
        rad_work = max(2.0, samp.est_radius_px * scale_to_full)
        area_work = max(2.0, samp.est_area_px * area_scale)
        bg_rgb, bg_luma, loc_sig = get_bg(rad_work)

        # 1. Cheap scalar gates across full working image first (with local noise SNR floor)
        delta_luma = np.maximum(0.0, luma_smooth - bg_luma)
        base_min_dl = max(0.022, samp.delta_luma * (0.76 - 0.48 * tol))
        if samp.delta_luma < 0.03:
            # User explicitly clicked a faint speck: match its contrast while still beating local noise
            base_min_dl = max(0.016, samp.delta_luma * (0.85 - 0.30 * tol))
        min_dl_map = np.maximum(base_min_dl, snr_floor * loc_sig)
        max_dl = samp.delta_luma * (1.8 + 4.0 * tol) + 0.15
        cond_dl = (delta_luma >= min_dl_map) & (delta_luma <= max_dl)

        # Gradient-invariant local background proximity
        cond_bg = np.abs(bg_luma - samp.bg_luma) <= max_bg_diff

        # Backscatter-immune texture rejection (protects wrecks/coral unless user sampled ON texture)
        allowed_sig = max(samp.local_sigma * (1.35 + 1.1 * tol), 0.012 + 0.020 * tol)
        cond_tex = (loc_sig <= allowed_sig) | (delta_luma >= 4.2 * loc_sig + 0.06)

        pre_cand = cond_dl & cond_bg & cond_tex

        # 2. Sparse color & strobe-tint evaluation only on surviving candidates
        cand = np.zeros((h, w), dtype=np.uint8)
        if np.any(pre_cand):
            rgb_c = rgb_smooth[pre_cand]
            bg_c = bg_rgb[pre_cand]
            drgb_c = np.maximum(0.0, rgb_c - bg_c)

            s_drgb = np.array(samp.delta_rgb, dtype=np.float32)
            s_dnorm = float(np.linalg.norm(s_drgb))
            if s_dnorm > 0.015:
                s_unit = s_drgb / s_dnorm
                dot = (
                    drgb_c[:, 0] * s_unit[0]
                    + drgb_c[:, 1] * s_unit[1]
                    + drgb_c[:, 2] * s_unit[2]
                )
                norm_sq = np.sum(drgb_c * drgb_c, axis=1) + 1e-10
                ok_tint = (dot >= 0.0) & ((dot * dot) >= min_cos_sq * norm_sq)
            else:
                ok_tint = np.ones(rgb_c.shape[0], dtype=bool)

            s_prgb = np.array(samp.peak_rgb, dtype=np.float32)
            diff_p = rgb_c - s_prgb[None, :]
            dist_sq = np.sum(diff_p * diff_p, axis=1)
            ok_color = dist_sq <= max_color_dist_sq

            ok = ok_tint & ok_color

            if neg_vecs and np.any(ok):
                bg_c_luma = (0.2126 * bg_c[:, 0] + 0.7152 * bg_c[:, 1] + 0.0722 * bg_c[:, 2]).astype(np.float32)
                diff_d = drgb_c - s_drgb[None, :]
                pos_bg_diff = bg_c_luma - float(samp.bg_luma)
                d_pos_sq = np.sum(diff_d * diff_d, axis=1) + 0.5 * dist_sq + 0.35 * (pos_bg_diff * pos_bg_diff)
                for neg_drgb, neg_prgb, neg_bg_luma in neg_vecs:
                    nd = drgb_c - neg_drgb[None, :]
                    np_diff = rgb_c - neg_prgb[None, :]
                    neg_bg_diff = bg_c_luma - neg_bg_luma
                    d_neg_sq = (
                        np.sum(nd * nd, axis=1)
                        + 0.5 * np.sum(np_diff * np_diff, axis=1)
                        + 0.35 * (neg_bg_diff * neg_bg_diff)
                    )
                    ok &= ~(d_neg_sq < d_pos_sq)

            cand[pre_cand] = ok.astype(np.uint8)

        # Guarantee the exact clicked spot itself is marked as a seed
        sx = int(np.clip(round(samp.nx * (w - 1)), 0, w - 1))
        sy = int(np.clip(round(samp.ny * (h - 1)), 0, h - 1))
        cv2.circle(cand, (sx, sy), max(1, int(round(rad_work * 0.65))), 1, -1)

        # 3. Connected-component area & rotation-invariant shape filtering
        num_cc, labels, stats, _ = cv2.connectedComponentsWithStats(cand, connectivity=8)
        if num_cc > 1:
            areas = stats[1:, cv2.CC_STAT_AREA].astype(np.float32)

            size_factor = 2.6 + 16.0 * (tol * tol)
            min_a = max(1.0, area_work / size_factor)
            max_a = max(min_a + 12.0, area_work * size_factor)
            keep = (areas >= min_a) & (areas <= max_a)

            clicked_lbl = int(labels[sy, sx])
            if roundness > 0.0:
                surviving = np.flatnonzero(keep & (areas >= 18.0))
                for idx in surviving:
                    cid = int(idx) + 1
                    if cid == clicked_lbl:
                        continue
                    area = float(areas[idx])
                    x = int(stats[cid, cv2.CC_STAT_LEFT])
                    y = int(stats[cid, cv2.CC_STAT_TOP])
                    bw = int(stats[cid, cv2.CC_STAT_WIDTH])
                    bh = int(stats[cid, cv2.CC_STAT_HEIGHT])
                    comp_u8 = (labels[y : y + bh, x : x + bw] == cid).astype(np.uint8)

                    m = cv2.moments(comp_u8, binaryImage=True)
                    m00 = float(m["m00"])
                    if m00 > 0.0:
                        mu20 = float(m["mu20"]) / m00
                        mu02 = float(m["mu02"]) / m00
                        mu11 = float(m["mu11"]) / m00
                        half_sum = 0.5 * (mu20 + mu02)
                        half_diff = float(np.sqrt(max(0.0, 0.25 * (mu20 - mu02) ** 2 + mu11 * mu11)))
                        eig_max = half_sum + half_diff
                        eig_min = max(0.0, half_sum - half_diff)
                        rot_aspect = float(np.sqrt(eig_min / max(eig_max, 1e-6)))
                    else:
                        rot_aspect = 1.0

                    contours, _ = cv2.findContours(comp_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    if contours:
                        pts = contours[0] if len(contours) == 1 else np.vstack(contours)
                        hull = cv2.convexHull(pts)
                        solidity = area / max(area, float(cv2.contourArea(hull)))
                    else:
                        solidity = 1.0

                    compactness = min(1.0, 0.55 * rot_aspect + 0.45 * solidity)
                    if (
                        compactness < eff_round
                        or (eff_round >= 0.15 and solidity < 0.50)
                        or (rot_aspect < eff_round * 0.65)
                    ):
                        keep[idx] = False

            # Always keep the clicked spot's own component
            if clicked_lbl > 0:
                keep[clicked_lbl - 1] = True

            total_spots += int(np.count_nonzero(keep))

            # Partition kept spots into 3 size tiers so pinpoint specks never receive
            # large bokeh hysteresis skirts or oversized halo dilation.
            is_small = keep & (areas <= 16.0)
            is_med = keep & (areas > 16.0) & (areas <= 180.0)
            is_large = keep & (areas > 180.0)

            for tid, mask_sel in ((1, is_small), (2, is_med), (3, is_large)):
                if not np.any(mask_sel):
                    continue
                lut = np.zeros(num_cc, dtype=np.uint8)
                lut[1:][mask_sel] = 255
                seed_t = lut[labels]
                # Only grow hysteresis skirt for medium/large spots (skip tiny pinpoint specks)
                if tid >= 2:
                    skirt_dl = np.maximum(max(0.016, samp.delta_luma * 0.35), 1.5 * loc_sig)
                    skirt_bin = ((delta_luma >= skirt_dl) & cond_bg & cond_tex).astype(np.uint8)
                    if tid == 2:
                        cap_r = max(2, min(8, int(round(rad_work * 0.55 + 2))))
                    else:
                        cap_r = max(4, min(16, int(round(rad_work * 0.65 + 3))))
                    cap = cv2.dilate(seed_t, _ellipse_kernel(cap_r))
                    skirt_bounded = cv2.bitwise_and(skirt_bin, (cap > 0).astype(np.uint8))
                    n_sk, sk_lbls = cv2.connectedComponents(skirt_bounded, connectivity=8)
                    if n_sk > 1:
                        touching = np.unique(sk_lbls[seed_t > 0])
                        touching = touching[touching > 0]
                        if touching.size > 0:
                            lut_sk = np.zeros(n_sk, dtype=np.uint8)
                            lut_sk[touching] = 255
                            seed_t = cv2.bitwise_or(seed_t, lut_sk[sk_lbls])
                combined_tiers[tid] = cv2.bitwise_or(combined_tiers[tid], seed_t)

    # Size-stratified, resolution-aware safety halo dilation
    halo = max(0, int(halo_px))
    h1 = min(1, halo) if halo > 0 else 0
    h2 = max(1, int(round(halo * res_halo_scale))) if halo > 0 else 0
    h3 = halo
    final_mask = np.zeros((h, w), dtype=np.uint8)
    for tid, hr in ((1, h1), (2, h2), (3, h3)):
        tm = combined_tiers[tid]
        if not np.any(tm):
            continue
        if hr > 0:
            tm = cv2.dilate(tm, _ellipse_kernel(hr))
        final_mask = cv2.bitwise_or(final_mask, tm)

    # Merge manual Add brush (red)
    if add_mask is not None:
        add_r = cv2.resize(add_mask, (w, h), interpolation=cv2.INTER_NEAREST) if add_mask.shape[:2] != (h, w) else add_mask
        add_bin = (add_r > 127).astype(np.uint8) * 255
        if np.any(add_bin):
            final_mask = cv2.bitwise_or(final_mask, add_bin)

    # Subtract manual Protect brush (green) LAST
    if protect_mask is not None:
        prot_r = (
            cv2.resize(protect_mask, (w, h), interpolation=cv2.INTER_NEAREST)
            if protect_mask.shape[:2] != (h, w)
            else protect_mask
        )
        final_mask[prot_r > 127] = 0

    # Suppress the exact clicked connected component of each negative sample
    # (unless a positive sample was explicitly clicked inside the same component)
    if negative_samples and np.any(final_mask):
        n_neg_cc, neg_labels = cv2.connectedComponents(final_mask, connectivity=8)
        if n_neg_cc > 1:
            pos_protected_labels = set()
            for ps in samples:
                px = int(np.clip(round(ps.nx * (w - 1)), 0, w - 1))
                py = int(np.clip(round(ps.ny * (h - 1)), 0, h - 1))
                lbl = int(neg_labels[py, px])
                if lbl > 0:
                    pos_protected_labels.add(lbl)
            drop_labels = []
            for ns in negative_samples:
                nx_i = int(np.clip(round(ns.nx * (w - 1)), 0, w - 1))
                ny_i = int(np.clip(round(ns.ny * (h - 1)), 0, h - 1))
                lbl = int(neg_labels[ny_i, nx_i])
                if lbl > 0 and lbl not in pos_protected_labels:
                    drop_labels.append(lbl)
            if drop_labels:
                keep_lut = np.full(n_neg_cc, 255, dtype=np.uint8)
                keep_lut[0] = 0
                for lbl in drop_labels:
                    keep_lut[lbl] = 0
                final_mask = keep_lut[neg_labels]

    # Recount final spots cleanly
    n_final, _ = cv2.connectedComponents(final_mask, connectivity=8)
    mask_pixels = int(np.count_nonzero(final_mask))
    coverage_pct = round(100.0 * mask_pixels / max(1, h * w), 3)

    return final_mask, MaskStats(
        spot_count=max(0, n_final - 1),
        mask_pixels=mask_pixels,
        coverage_pct=coverage_pct,
    )
