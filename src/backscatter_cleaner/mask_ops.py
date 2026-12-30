"""Fast mask post-processing driven by live UI sliders and user brush strokes."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from functools import lru_cache
import math
from typing import Optional

import cv2
import numpy as np


@dataclass
class MaskParams:
    """User-adjustable controls applied instantaneously on top of the probability map."""

    sensitivity: float = 0.55  # 0.05..0.95 (higher = detects fainter backscatter; threshold = 1 - sensitivity)
    min_spot_area: int = 3  # Minimum connected-component area in pixels
    max_spot_area: int = 18000  # Maximum connected-component area in pixels
    roundness: float = 0.25  # 0.0..0.95 (higher = rejects elongated streaks/coral edges)
    max_bg_brightness: float = 0.88  # Ignore spots on super-bright sand/sunballs (0.2..1.0)
    halo_px: int = 3  # Mask dilation radius in px to eliminate faint outer backscatter halos
    adaptive_halo: bool = True  # Add 1-3 extra px for larger soft bokeh orbs

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class MaskStats:
    spot_count: int
    mask_pixels: int
    coverage_pct: float


@lru_cache(maxsize=64)
def _ellipse_kernel(radius: int) -> np.ndarray:
    r = max(1, int(radius))
    k = 2 * r + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    kernel.setflags(write=False)
    return kernel


def _expand_tier(
    tier_mask: np.ndarray,
    low_bin: Optional[np.ndarray],
    cap_radius: int,
    final_halo: int,
    half_res_cap: bool = False,
) -> np.ndarray:
    """Apply optional bounded hysteresis skirt recovery and final halo dilation to one size tier."""
    if low_bin is not None:
        th, tw = tier_mask.shape[:2]
        if half_res_cap:
            hs = max(1, th // 2)
            ws = max(1, tw // 2)
            seed_half = (cv2.resize(tier_mask, (ws, hs), interpolation=cv2.INTER_AREA) > 0).astype(
                np.uint8
            )
            cap_half = cv2.dilate(seed_half, _ellipse_kernel(max(1, cap_radius // 2)))
            growth_cap = cv2.resize(cap_half, (tw, th), interpolation=cv2.INTER_NEAREST)
        else:
            growth_cap = cv2.dilate(tier_mask, _ellipse_kernel(cap_radius))

        low_bounded = cv2.bitwise_and(low_bin, (growth_cap > 0).astype(np.uint8))
        n_low, low_labels = cv2.connectedComponents(low_bounded, connectivity=8)
        if n_low > 1:
            touching = np.unique(low_labels[tier_mask > 0])
            touching = touching[touching > 0]
            if touching.size > 0:
                lut_low = np.zeros(n_low, dtype=np.uint8)
                lut_low[touching] = 255
                expanded = cv2.bitwise_or(tier_mask, lut_low[low_labels])
            else:
                expanded = tier_mask
        else:
            expanded = tier_mask
    else:
        expanded = tier_mask

    if final_halo > 0:
        return cv2.dilate(expanded, _ellipse_kernel(final_halo))
    return expanded


def build_mask(
    prob_map: np.ndarray,
    bg_luma: Optional[np.ndarray],
    params: MaskParams,
    protect_mask: Optional[np.ndarray] = None,
    add_mask: Optional[np.ndarray] = None,
) -> tuple[np.ndarray, MaskStats]:
    """Convert continuous probability map into a clean dilated uint8 binary mask (0 or 255).

    Order of operations:
    1. Threshold probability map via ``1.0 - sensitivity``.
    2. Filter connected components by area, background brightness, and rotation-invariant
       eccentricity + solidity.
    3. Apply spot-radius-proportional hysteresis skirt recovery (when ``adaptive_halo=True``)
       and halo dilation across pinpoint, medium, and large bokeh tiers.
    4. Merge user ``add_mask`` (red brush).
    5. Subtract user ``protect_mask`` (green brush) LAST so protected regions
       (fish eyes, whale shark spots) are strictly untouched.
    """
    h, w = prob_map.shape[:2]
    threshold = float(np.clip(1.0 - params.sensitivity, 0.04, 0.96))
    raw_bin = (prob_map >= threshold).astype(np.uint8)

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(raw_bin, connectivity=8)

    if num_labels <= 1:
        final_mask = np.zeros((h, w), dtype=np.uint8)
        kept_spots = 0
    else:
        min_area = max(1, int(params.min_spot_area))
        max_area = max(min_area, int(params.max_spot_area))
        roundness_thresh = float(np.clip(params.roundness, 0.0, 0.95))
        max_bg = float(np.clip(params.max_bg_brightness, 0.1, 1.0))

        areas = stats[1:, cv2.CC_STAT_AREA].astype(np.int64)
        keep = (areas >= min_area) & (areas <= max_area)

        if bg_luma is not None and max_bg < 0.999 and np.any(keep):
            nz = labels > 0
            bg_sums = np.bincount(labels[nz], weights=bg_luma[nz], minlength=num_labels)
            mean_bg = bg_sums[1:] / np.maximum(1, areas)
            keep &= mean_bg <= max_bg

        if roundness_thresh > 0.0:
            # Skip shape rejection on tiny spots (<18 px) where discrete grids quantize shape
            check_indices = np.flatnonzero(keep & (areas >= 18))
            min_rot_aspect = roundness_thresh * 0.65
            check_solidity_floor = roundness_thresh >= 0.15
            for i in check_indices:
                cid = int(i) + 1
                x = int(stats[cid, cv2.CC_STAT_LEFT])
                y = int(stats[cid, cv2.CC_STAT_TOP])
                bw = int(stats[cid, cv2.CC_STAT_WIDTH])
                bh = int(stats[cid, cv2.CC_STAT_HEIGHT])
                area = int(stats[cid, cv2.CC_STAT_AREA])

                comp_u8 = (labels[y : y + bh, x : x + bw] == cid).astype(np.uint8)
                m = cv2.moments(comp_u8, binaryImage=True)
                mu20, mu02, mu11 = m["mu20"], m["mu02"], m["mu11"]
                trace = mu20 + mu02
                disc = math.sqrt(max(0.0, (mu20 - mu02) ** 2 + 4.0 * mu11 * mu11))
                eig_max = 0.5 * (trace + disc)
                eig_min = max(0.0, 0.5 * (trace - disc))
                rot_aspect = math.sqrt(eig_min / max(eig_max, 1e-6))

                cnts, _ = cv2.findContours(comp_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                if cnts:
                    pts = np.vstack(cnts) if len(cnts) > 1 else cnts[0]
                    hull = cv2.convexHull(pts)
                    hull_area = float(cv2.contourArea(hull))
                    solidity = float(area) / max(float(area), hull_area)
                else:
                    solidity = 1.0

                compactness = min(1.0, 0.55 * rot_aspect + 0.45 * solidity)
                if (
                    compactness < roundness_thresh
                    or (check_solidity_floor and solidity < 0.50)
                    or rot_aspect < min_rot_aspect
                ):
                    keep[i] = False

        kept_spots = int(np.count_nonzero(keep))
        if kept_spots == 0:
            final_mask = np.zeros((h, w), dtype=np.uint8)
        else:
            # Partition kept seeds into 3 size tiers via a single LUT pass
            is_small = keep & (areas <= 16)
            is_med = keep & (areas > 16) & (areas <= 180)
            is_large = keep & (areas > 180)

            tier_lut = np.zeros(num_labels, dtype=np.uint8)
            tier_lut[1:][is_small] = 1
            tier_lut[1:][is_med] = 2
            tier_lut[1:][is_large] = 3
            tier_map = tier_lut[labels]

            halo = max(0, int(params.halo_px))
            low_bin: Optional[np.ndarray] = None
            if params.adaptive_halo:
                low_thresh = min(threshold * 0.35, 0.14)
                low_bin = (prob_map >= low_thresh).astype(np.uint8)

            tier_specs = (
                (
                    1,
                    bool(np.any(is_small)),
                    min(2, max(1, halo // 2)),
                    min(halo, max(1, halo // 2)) if halo > 0 else 0,
                    False,
                ),
                (
                    2,
                    bool(np.any(is_med)),
                    min(7, max(3, halo + 2)),
                    halo,
                    False,
                ),
                (
                    3,
                    bool(np.any(is_large)),
                    max(14, min(32, halo + 16)),
                    halo + 1 if (params.adaptive_halo and halo > 0) else halo,
                    max(h, w) >= 1600,
                ),
            )

            merged: Optional[np.ndarray] = None
            for tid, has_pixels, cap_radius, final_halo, half_res_cap in tier_specs:
                if not has_pixels:
                    continue
                tier_mask = cv2.compare(tier_map, tid, cv2.CMP_EQ)
                expanded_tier = _expand_tier(
                    tier_mask,
                    low_bin,
                    cap_radius=cap_radius,
                    final_halo=final_halo,
                    half_res_cap=half_res_cap,
                )
                if merged is None:
                    merged = expanded_tier
                else:
                    cv2.bitwise_or(merged, expanded_tier, dst=merged)

            final_mask = merged if merged is not None else np.zeros((h, w), dtype=np.uint8)

    # Apply manual user ADD brush (red)
    if add_mask is not None:
        if add_mask.shape[:2] != (h, w):
            add_resized = cv2.resize(add_mask, (w, h), interpolation=cv2.INTER_NEAREST)
        else:
            add_resized = add_mask
        add_bin = (add_resized > 127).astype(np.uint8) * 255
        if np.any(add_bin):
            final_mask = cv2.bitwise_or(final_mask, add_bin)
            # Count any extra spots added by brush
            extra_cc, _ = cv2.connectedComponents(add_bin, connectivity=8)
            kept_spots += max(0, extra_cc - 1)

    # Apply manual user PROTECT brush (green) LAST so protected pixels are never healed
    if protect_mask is not None:
        if protect_mask.shape[:2] != (h, w):
            prot_resized = cv2.resize(protect_mask, (w, h), interpolation=cv2.INTER_NEAREST)
        else:
            prot_resized = protect_mask
        prot_bool = prot_resized > 127
        had_removed = bool(np.any(final_mask[prot_bool] > 0))
        final_mask[prot_bool] = 0
        if had_removed:
            n_cc, _ = cv2.connectedComponents(final_mask, connectivity=8)
            kept_spots = max(0, n_cc - 1)

    mask_pixels = int(np.count_nonzero(final_mask))
    coverage_pct = round(100.0 * mask_pixels / max(1, h * w), 3)

    return final_mask, MaskStats(
        spot_count=kept_spots,
        mask_pixels=mask_pixels,
        coverage_pct=coverage_pct,
    )
