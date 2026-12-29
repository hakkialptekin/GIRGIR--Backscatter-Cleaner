"""Local release benchmarking and visual regression comparison tool for Gırgır.

Stores snapshots under a gitignored directory (default: ``eval_runs/<tag>/``) so
you can compare speed and detection quality across releases without duplicating
source folders.

Examples:
    python scripts/eval_release.py --tag v0.3.0 --bench-24mp
    python scripts/eval_release.py --tag v0.3.0 --bench-24mp --photos-dir "Test pictures"
    python scripts/eval_release.py --tag v0.3.0 --bench-24mp --compare v0.2.0
    python scripts/eval_release.py --tag v0.3.0 --bench-24mp --include-lama
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import cv2
import numpy as np

from backscatter_cleaner import __version__
from backscatter_cleaner.detector import ClassicalBackscatterDetector
from backscatter_cleaner.eyedropper import extract_spot_sample, match_similar_spots
from backscatter_cleaner.healer import BackscatterHealer, HealParams, LaMaOnnxEngine, is_lama_available
from backscatter_cleaner.io_utils import SUPPORTED_EXTS, load_image
from backscatter_cleaner.mask_ops import MaskParams, build_mask
from backscatter_cleaner.subject_protect import SubjectProtector


def _make_synthetic_24mp(h: int = 4000, w: int = 6000, n_small: int = 300, n_big: int = 4, seed: int = 42) -> np.ndarray:
    """Deterministic 24 MP synthetic underwater scene for reproducible timing comparisons."""
    rng = np.random.default_rng(seed)
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    r = 0.05 + 0.05 * (1.0 - yy) + 0.0 * xx
    g = 0.18 + 0.16 * (1.0 - yy) + 0.0 * xx
    b = 0.30 + 0.24 * (1.0 - yy) + 0.02 * xx
    img = np.stack([r, g, b], axis=-1)
    img = np.clip(img + rng.normal(0.0, 0.01, img.shape).astype(np.float32), 0.0, 1.0)
    for _ in range(n_small):
        cx = int(rng.integers(50, w - 50))
        cy = int(rng.integers(50, h - 50))
        rad = int(rng.integers(2, 8))
        cv2.circle(img, (cx, cy), rad, (0.85, 0.88, 0.90), -1)
    for _ in range(n_big):
        cx = int(rng.integers(120, w - 120))
        cy = int(rng.integers(120, h - 120))
        rad = int(rng.integers(24, 42))
        patch = img[cy - rad * 2 : cy + rad * 2, cx - rad * 2 : cx + rad * 2]
        py_grid, px_grid = np.ogrid[: patch.shape[0], : patch.shape[1]]
        cy0, cx0 = patch.shape[0] // 2, patch.shape[1] // 2
        blob = (
            np.exp(-((px_grid - cx0) ** 2 + (py_grid - cy0) ** 2) / (2.0 * (rad * 0.55) ** 2)).astype(np.float32)
            * 0.45
        )
        img[cy - rad * 2 : cy + rad * 2, cx - rad * 2 : cx + rad * 2] = np.clip(patch + blob[:, :, None], 0.0, 1.0)
    return np.ascontiguousarray(img, dtype=np.float32)


def run_24mp_benchmark(include_lama: bool = False) -> dict:
    """Measure end-to-end stage timings on the standard deterministic 24 MP scene."""
    print("Building deterministic 24 MP (6000x4000) synthetic scene...", flush=True)
    img = _make_synthetic_24mp()
    det = ClassicalBackscatterDetector()
    healer = BackscatterHealer()
    protector = SubjectProtector()

    t0 = time.perf_counter()
    det_res = det.detect(img)
    detect_s = time.perf_counter() - t0

    t0 = time.perf_counter()
    mask, m_stats = build_mask(det_res.prob_map, det_res.bg_luma, MaskParams())
    mask_s = time.perf_counter() - t0

    samp = extract_spot_sample(img, 0.5, 0.5, "bench_s1", det_res.local_sigma)
    t0 = time.perf_counter()
    match_similar_spots(img, [samp], scale_to_full=1.0, local_sigma_work=det_res.local_sigma)
    eyedropper_24mp_s = time.perf_counter() - t0

    t0 = time.perf_counter()
    _, t_stats = healer.heal(img, mask, params=HealParams(method="telea"), local_sigma=det_res.local_sigma)
    telea_heal_s = time.perf_counter() - t0

    autoprotect_s: Optional[float] = None
    if protector.available:
        # Warm-up session once before timing
        protector.predict_mask(img[:320, :320])
        t0 = time.perf_counter()
        protector.predict_mask(img)
        autoprotect_s = round(time.perf_counter() - t0, 4)

    metrics: dict = {
        "resolution": "6000x4000",
        "detect_s": round(detect_s, 4),
        "mask_s": round(mask_s, 4),
        "eyedropper_24mp_s": round(eyedropper_24mp_s, 4),
        "telea_heal_s": round(telea_heal_s, 4),
        "telea_patches": t_stats.telea_patches,
        "spots_detected": m_stats.spot_count,
        "coverage_pct": m_stats.coverage_pct,
        "autoprotect_s": autoprotect_s,
    }

    if include_lama and is_lama_available():
        lama = LaMaOnnxEngine()
        crop = img[:512, :512].copy()
        m512 = np.zeros((512, 512), dtype=bool)
        m512[200:260, 200:260] = True
        lama.inpaint_512(crop, m512)  # warm-up
        t0 = time.perf_counter()
        lama.inpaint_512(crop, m512)
        metrics["lama_tile_512_s"] = round(time.perf_counter() - t0, 4)
        metrics["lama_provider"] = lama.provider

        healer._lama_engine = lama
        t0 = time.perf_counter()
        _, h_stats = healer.heal(img, mask, params=HealParams(method="hybrid"), local_sigma=det_res.local_sigma)
        metrics["hybrid_heal_s"] = round(time.perf_counter() - t0, 4)
        metrics["hybrid_lama_patches"] = h_stats.lama_patches
        metrics["hybrid_telea_patches"] = h_stats.telea_patches

    print(json.dumps(metrics, indent=2), flush=True)
    return metrics


def _overlay_mask(orig_bgr: np.ndarray, mask_u8: Optional[np.ndarray], prot_u8: Optional[np.ndarray] = None) -> np.ndarray:
    out = orig_bgr.copy()
    if prot_u8 is not None:
        pm = prot_u8 > 127
        if np.any(pm):
            out[pm] = (0.50 * out[pm] + 0.50 * np.array([65, 220, 80])).astype(np.uint8)
            cnts, _ = cv2.findContours(pm.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cv2.drawContours(out, cnts, -1, (80, 255, 110), 2)
    if mask_u8 is not None:
        mm = mask_u8 > 127
        if np.any(mm):
            out[mm] = (0.28 * out[mm] + 0.72 * np.array([60, 50, 255])).astype(np.uint8)
    return out


def run_photos_eval(photos_dir: Path, run_dir: Path) -> list[dict]:
    """Run classical detector + optional Auto-Protect on a local folder and save contact sheets."""
    if not photos_dir.exists():
        raise FileNotFoundError(f"Photos directory not found: {photos_dir}")

    files = sorted(
        p
        for p in photos_dir.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS and "_after" not in p.stem.lower()
    )
    if not files:
        print(f"No supported non-_after photos found in {photos_dir}")
        return []

    det = ClassicalBackscatterDetector()
    protector = SubjectProtector()
    has_ap = protector.available
    if has_ap:
        protector.predict_mask(np.zeros((320, 320, 3), dtype=np.float32))  # warm-up

    results: list[dict] = []
    rows: list[np.ndarray] = []

    target_h = 400
    pad_w = 600
    bar_h = 30
    sep = np.full((target_h + bar_h, 4, 3), (12, 14, 18), dtype=np.uint8)

    def prep_panel(bgr: np.ndarray, title: str) -> np.ndarray:
        h, w = bgr.shape[:2]
        tw = max(1, int(round(w * (target_h / float(h)))))
        if tw > pad_w:
            scale = pad_w / float(w)
            nh = max(1, int(round(h * scale)))
            im_s = cv2.resize(bgr, (pad_w, nh), interpolation=cv2.INTER_AREA)
        else:
            im_s = cv2.resize(bgr, (tw, target_h), interpolation=cv2.INTER_AREA)
        canvas = np.full((target_h + bar_h, pad_w, 3), (24, 26, 30), dtype=np.uint8)
        cv2.putText(canvas, title, (8, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (235, 240, 245), 1, cv2.LINE_AA)
        y_off = bar_h + (target_h - im_s.shape[0]) // 2
        x_off = (pad_w - im_s.shape[1]) // 2
        canvas[y_off : y_off + im_s.shape[0], x_off : x_off + im_s.shape[1]] = im_s
        return canvas

    for idx, fp in enumerate(files, 1):
        img = load_image(fp)
        orig_bgr = cv2.cvtColor(np.round(np.clip(img.rgb, 0.0, 1.0) * 255.0).astype(np.uint8), cv2.COLOR_RGB2BGR)

        t0 = time.perf_counter()
        det_res = det.detect(img.rgb)
        det_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        t0 = time.perf_counter()
        mask_cls, st_cls = build_mask(det_res.prob_map, det_res.bg_luma, MaskParams(sensitivity=0.55))
        mask_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        prot_mask = None
        ap_ms: Optional[float] = None
        ap_cov: Optional[float] = None
        mask_comb = mask_cls
        st_comb = st_cls

        if has_ap:
            t0 = time.perf_counter()
            prot_mask, ap_cov = protector.predict_mask(img.rgb, threshold=0.5, dilate_px=2)
            ap_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            mask_comb, st_comb = build_mask(
                det_res.prob_map,
                det_res.bg_luma,
                MaskParams(sensitivity=0.55),
                protect_mask=prot_mask,
            )

        rec = {
            "file": fp.name,
            "width": img.width,
            "height": img.height,
            "det_ms": det_ms,
            "mask_ms": mask_ms,
            "spots_classical": st_cls.spot_count,
            "cov_classical_pct": st_cls.coverage_pct,
            "autoprotect_ms": ap_ms,
            "autoprotect_cov_pct": ap_cov,
            "spots_after_autoprotect": st_comb.spot_count,
            "cov_after_autoprotect_pct": st_comb.coverage_pct,
        }
        results.append(rec)
        print(
            f"[{idx}/{len(files)}] {fp.name} ({img.width}x{img.height}) | "
            f"det={det_ms:.0f}ms mask={mask_ms:.0f}ms | "
            f"spots={st_cls.spot_count} ({st_cls.coverage_pct:.2f}%)"
            + (
                f" -> ap={ap_ms:.0f}ms ({ap_cov:.1f}%) spots={st_comb.spot_count} ({st_comb.coverage_pct:.2f}%)"
                if has_ap and ap_ms is not None and ap_cov is not None
                else ""
            ),
            flush=True,
        )

        short = fp.stem[:26]
        row = np.hstack([
            prep_panel(orig_bgr, f"{idx}. {short}"),
            sep,
            prep_panel(_overlay_mask(orig_bgr, mask_cls), f"Classical ({det_ms:.0f}ms | {st_cls.spot_count}, {st_cls.coverage_pct:.1f}%)"),
            sep,
            prep_panel(
                _overlay_mask(orig_bgr, mask_comb, prot_mask),
                f"Auto-Protect+Mask ({st_comb.spot_count}, {st_comb.coverage_pct:.1f}%)" if has_ap else "Auto-Protect N/A",
            ),
        ])
        rows.append(row)

    # Write 3 rows per sheet
    for sheet_idx in range(0, len(rows), 3):
        chunk = rows[sheet_idx : sheet_idx + 3]
        hsep = np.full((6, chunk[0].shape[1], 3), (12, 14, 18), dtype=np.uint8)
        sheet = chunk[0]
        for r in chunk[1:]:
            sheet = np.vstack([sheet, hsep, r])
        out_path = run_dir / f"sheet_{sheet_idx // 3 + 1}.png"
        cv2.imwrite(str(out_path), sheet)
        print(f"Saved contact sheet: {out_path}", flush=True)

    return results


def print_comparison(curr: dict, prev: dict, curr_tag: str, prev_tag: str) -> None:
    print(f"\n=== Comparison: {prev_tag} -> {curr_tag} ===")
    cb = curr.get("synthetic_24mp") or {}
    pb = prev.get("synthetic_24mp") or {}
    time_keys = ("detect_s", "mask_s", "eyedropper_24mp_s", "telea_heal_s", "autoprotect_s", "lama_tile_512_s", "hybrid_heal_s")
    for k in time_keys:
        if cb.get(k) is not None and pb.get(k) is not None and pb[k] > 0:
            ratio = pb[k] / max(cb[k], 1e-6)
            print(f"  {k:20s}: {pb[k]:.4f}s -> {cb[k]:.4f}s ({ratio:.2f}x)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Local release benchmark & visual regression tool for Gırgır.")
    parser.add_argument("--tag", default=f"v{__version__}", help="Snapshot folder name under --out-dir")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "eval_runs", help="Output root (gitignored)")
    parser.add_argument("--photos-dir", type=Path, default=None, help="Optional local folder of underwater photos")
    parser.add_argument("--bench-24mp", action="store_true", help="Run deterministic 24 MP synthetic benchmark")
    parser.add_argument("--include-lama", action="store_true", help="Include LaMa 512x512 & hybrid timing")
    parser.add_argument("--compare", default=None, help="Compare against a previous snapshot tag in --out-dir")
    args = parser.parse_args()

    if not args.bench_24mp and args.photos_dir is None:
        parser.error("Pass at least one of --bench-24mp or --photos-dir.")

    run_dir = args.out_dir / args.tag
    run_dir.mkdir(parents=True, exist_ok=True)

    payload: dict = {
        "tag": args.tag,
        "app_version": __version__,
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "synthetic_24mp": None,
        "photos": [],
    }

    if args.bench_24mp:
        payload["synthetic_24mp"] = run_24mp_benchmark(include_lama=args.include_lama)

    if args.photos_dir is not None:
        payload["photos"] = run_photos_eval(args.photos_dir, run_dir)

    metrics_path = run_dir / "metrics.json"
    metrics_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved metrics: {metrics_path}")

    if args.compare:
        prev_path = args.out_dir / args.compare / "metrics.json"
        if not prev_path.exists():
            print(f"Warning: previous snapshot not found at {prev_path}")
        else:
            prev = json.loads(prev_path.read_text(encoding="utf-8"))
            print_comparison(payload, prev, args.tag, args.compare)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
