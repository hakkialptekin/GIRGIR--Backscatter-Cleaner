"""Fast local QA reviewer for quarantined community training bundles.

Usage:
    $env:PYTHONPATH = "src"
    .\.venv\Scripts\python.exe training/review_quarantine.py --src submissions --dst training/verified

Controls (when reviewing interactively):
    y / Enter  -> Approve bundle into training/verified/<id>/ (before.jpg, mask.png, meta.json)
    n / d      -> Reject and move/delete from quarantine
    s          -> Skip for now
    q          -> Quit
"""

from __future__ import annotations

import argparse
import json
import shutil
import zipfile
from pathlib import Path

import cv2
import numpy as np


def _load_bundle_zip(zip_path: Path) -> tuple[np.ndarray, np.ndarray, dict, bytes | None]:
    with zipfile.ZipFile(zip_path, "r") as zf:
        before_raw = zf.read("before.jpg")
        mask_raw = zf.read("mask.png")
        meta = json.loads(zf.read("meta.json").decode("utf-8"))
        after_raw = zf.read("after.jpg") if "after.jpg" in zf.namelist() else None

    before = cv2.imdecode(np.frombuffer(before_raw, np.uint8), cv2.IMREAD_COLOR)
    mask = cv2.imdecode(np.frombuffer(mask_raw, np.uint8), cv2.IMREAD_GRAYSCALE)
    return before, mask, meta, after_raw


def _render_review_preview(
    before_bgr: np.ndarray,
    mask_u8: np.ndarray,
    meta: dict,
    after_raw: bytes | None = None,
) -> np.ndarray:
    """Create side-by-side Original vs Red-Mask Overlay (and After if present) preview image."""
    h, w = before_bgr.shape[:2]
    max_side = 700
    scale = min(1.0, max_side / float(max(h, w)))
    nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
    img_s = cv2.resize(before_bgr, (nw, nh), interpolation=cv2.INTER_AREA)
    mask_s = cv2.resize(mask_u8, (nw, nh), interpolation=cv2.INTER_NEAREST)

    overlay = img_s.copy()
    red = np.zeros_like(img_s)
    red[:, :, 2] = 255
    active = mask_s > 127
    overlay[active] = cv2.addWeighted(img_s, 0.45, red, 0.55, 0)[active]

    panels = [img_s, overlay]
    if after_raw:
        after_bgr = cv2.imdecode(np.frombuffer(after_raw, np.uint8), cv2.IMREAD_COLOR)
        if after_bgr is not None:
            panels.append(cv2.resize(after_bgr, (nw, nh), interpolation=cv2.INTER_AREA))

    combo = np.concatenate(panels, axis=1)
    labels = meta.get("labels", {})
    src = meta.get("source", "in_app")
    tricky = ",".join(labels.get("tricky_elements") or []) or "-"
    info = (
        f"src={src} | scene={labels.get('scene_type', '?')} | water={labels.get('water_type', '?')} | "
        f"bs={labels.get('backscatter_type', '?')} | tricky={tricky} | "
        f"rating={labels.get('rating', '?')} | cov={labels.get('mask_coverage_pct', '?')}%"
    )
    cv2.putText(combo, info, (12, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (255, 255, 255), 2, cv2.LINE_AA)
    return combo


def approve_zip(zip_path: Path, verified_dir: Path) -> Path:
    with zipfile.ZipFile(zip_path, "r") as zf:
        meta = json.loads(zf.read("meta.json").decode("utf-8"))
        sub_id = meta.get("submission_id", zip_path.stem)
        out_dir = verified_dir / sub_id[:16]
        out_dir.mkdir(parents=True, exist_ok=True)
        for name in zf.namelist():
            if name in ("before.jpg", "mask.png", "after.jpg", "meta.json") or (
                name.startswith("pass_") and name.endswith((".png", ".jpg"))
            ):
                (out_dir / name).write_bytes(zf.read(name))
    return out_dir


def main() -> int:
    parser = argparse.ArgumentParser(description="Review quarantined training bundles (.zip)")
    parser.add_argument("--src", type=Path, default=Path("submissions"), help="Folder of quarantine .zip bundles")
    parser.add_argument("--dst", type=Path, default=Path("training/verified"), help="Destination for approved data")
    parser.add_argument("--preview-out", type=Path, default=Path("training/review_sheets"), help="Save contact sheets here if headless")
    parser.add_argument("--headless", action="store_true", help="Write side-by-side preview JPEGs without GUI window")
    args = parser.parse_args()

    zips = sorted(args.src.glob("*.zip")) if args.src.exists() else []
    if not zips:
        print(f"No .zip bundles found in {args.src}")
        return 0

    args.dst.mkdir(parents=True, exist_ok=True)
    if args.headless:
        args.preview_out.mkdir(parents=True, exist_ok=True)
        for zp in zips:
            before, mask, meta, after_raw = _load_bundle_zip(zp)
            sheet = _render_review_preview(before, mask, meta, after_raw=after_raw)
            out_img = args.preview_out / f"{zp.stem}_review.jpg"
            cv2.imwrite(str(out_img), sheet, [cv2.IMWRITE_JPEG_QUALITY, 90])
            print(f"Saved preview: {out_img}")
        return 0

    print(f"Reviewing {len(zips)} bundle(s) from {args.src}. Press Y=approve, N=reject, S=skip, Q=quit.")
    for idx, zp in enumerate(zips, 1):
        before, mask, meta, after_raw = _load_bundle_zip(zp)
        preview = _render_review_preview(before, mask, meta, after_raw=after_raw)
        print(f"[{idx}/{len(zips)}] {zp.name} -> {meta.get('labels', {})}")
        sheet_path = args.preview_out / f"{zp.stem}_review.jpg"
        args.preview_out.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(sheet_path), preview, [cv2.IMWRITE_JPEG_QUALITY, 90])
        ans = input(f"  Preview written to {sheet_path}. Approve [y/n/s/q]? ").strip().lower()
        if ans == "q":
            break
        if ans in ("y", ""):
            out = approve_zip(zp, args.dst)
            zp.unlink(missing_ok=True)
            print(f"  Approved -> {out}")
        elif ans in ("n", "d"):
            zp.unlink(missing_ok=True)
            print("  Rejected & deleted.")
        else:
            print("  Skipped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
