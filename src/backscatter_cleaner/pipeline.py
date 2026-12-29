"""High-level Backscatter Cleaner pipeline and CLI."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from .detector import BaseDetector, ClassicalBackscatterDetector, OnnxBackscatterDetector
from .healer import (
    DEFAULT_LAMA_PATH,
    BackscatterHealer,
    HealParams,
    download_lama_model,
    is_lama_available,
)
from .io_utils import SUPPORTED_EXTS, load_image, save_image
from .mask_ops import MaskParams, build_mask
from .subject_protect import SubjectProtector


def load_detector(detector_spec: str = "classical") -> BaseDetector:
    """Instantiate either the built-in classical detector or a trained Option B ONNX model."""
    if detector_spec.lower() in ("classical", "default", "auto"):
        return ClassicalBackscatterDetector()
    model_path = Path(detector_spec)
    return OnnxBackscatterDetector(model_path)


def clean_photo(
    input_path: Path | str,
    output_path: Path | str,
    detector: Optional[BaseDetector] = None,
    healer: Optional[BackscatterHealer] = None,
    mask_params: Optional[MaskParams] = None,
    heal_params: Optional[HealParams] = None,
    save_mask_path: Optional[Path | str] = None,
    auto_protect: bool = False,
) -> dict:
    """End-to-end clean a single 8-bit or 16-bit underwater photo."""
    t0 = time.perf_counter()
    img = load_image(input_path)
    det = detector or ClassicalBackscatterDetector()
    hlr = healer or BackscatterHealer()
    m_params = mask_params or MaskParams()
    h_params = heal_params or HealParams()

    det_res = det.detect(img.rgb)
    t_det = time.perf_counter()

    prot_mask: Optional[np.ndarray] = None
    if auto_protect:
        protector = SubjectProtector()
        if protector.available:
            prot_mask, _ = protector.predict_mask(img.rgb, threshold=0.5, dilate_px=2)

    mask, m_stats = build_mask(det_res.prob_map, det_res.bg_luma, m_params, protect_mask=prot_mask)
    if save_mask_path is not None:
        mp = Path(save_mask_path)
        mp.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(mp), mask)

    cleaned_rgb, h_stats = hlr.heal(
        img.rgb,
        mask,
        params=h_params,
        protect_mask=prot_mask,
        local_sigma=det_res.local_sigma,
    )
    t_heal = time.perf_counter()

    saved = save_image(img, output_path, rgb_override=cleaned_rgb)
    t_end = time.perf_counter()

    return {
        "input": str(input_path),
        "output": str(saved),
        "resolution": f"{img.width}x{img.height}",
        "bit_depth": img.bit_depth,
        "detector": det_res.detector_name,
        "healer": h_stats.method_used,
        "spots_detected": m_stats.spot_count,
        "coverage_pct": m_stats.coverage_pct,
        "patches_processed": h_stats.patches_processed,
        "detect_s": round(t_det - t0, 2),
        "heal_s": round(t_heal - t_det, 2),
        "total_s": round(t_end - t0, 2),
    }


def _add_shared_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--sensitivity", type=float, default=0.55, help="Detection sensitivity 0.05..0.95 (default 0.55)")
    parser.add_argument("--min-area", type=int, default=3, help="Min spot area in pixels (default 3)")
    parser.add_argument("--max-area", type=int, default=18000, help="Max spot area in pixels (default 18000)")
    parser.add_argument("--roundness", type=float, default=0.25, help="Shape compactness filter 0..0.95 (default 0.25)")
    parser.add_argument("--max-bg", type=float, default=0.88, help="Ignore spots over background brighter than this (default 0.88)")
    parser.add_argument("--halo", type=int, default=3, help="Halo dilation radius in px (default 3)")
    parser.add_argument("--grain", type=float, default=0.7, help="Local ISO grain matching 0..1 (default 0.7)")
    parser.add_argument(
        "--healer",
        choices=["hybrid", "lama", "telea"],
        default="hybrid",
        help="Healing engine: hybrid (fast Telea + LaMa for big spots), lama, or telea (default hybrid)",
    )
    parser.add_argument(
        "--detector",
        default="classical",
        help="Detector: 'classical' or path to a trained Option B .onnx model",
    )
    parser.add_argument(
        "--auto-protect",
        action="store_true",
        help="Automatically protect the main foreground subject using bundled u2netp.onnx",
    )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="backscatter-cleaner",
        description="DIY Backscatter Cleaner — underwater backscatter detection & LaMa healing.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # clean single image
    p_clean = sub.add_parser("clean", help="Clean a single underwater photo")
    p_clean.add_argument("input", type=Path, help="Input photo (TIFF/PNG/JPEG/WEBP)")
    p_clean.add_argument("-o", "--output", type=Path, required=True, help="Output photo path")
    p_clean.add_argument("--save-mask", type=Path, default=None, help="Optional path to save binary mask PNG")
    _add_shared_args(p_clean)

    # batch folder
    p_batch = sub.add_parser("batch", help="Clean an entire folder of underwater photos")
    p_batch.add_argument("input_dir", type=Path, help="Folder of input photos")
    p_batch.add_argument("output_dir", type=Path, help="Folder for cleaned photos")
    p_batch.add_argument("--suffix", default="_clean", help="Filename suffix (default _clean)")
    _add_shared_args(p_batch)

    # download LaMa model
    p_dl = sub.add_parser("download-model", help="Download pre-trained lama_fp32.onnx (~200 MB)")
    p_dl.add_argument("--dest", type=Path, default=DEFAULT_LAMA_PATH, help="Destination path")

    # launch interactive web studio
    p_serve = sub.add_parser("serve", help="Launch the interactive local Web Studio UI")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8765, help="Bind port (default 8765)")
    p_serve.add_argument("--open", action="store_true", help="Open Web Studio in default browser once started")

    args = parser.parse_args(argv)

    if args.command == "download-model":
        if is_lama_available(args.dest):
            print(f"LaMa model already present at {args.dest}")
            return 0
        print(f"Downloading lama_fp32.onnx to {args.dest} ...")

        def _prog(done: int, total: int) -> None:
            if total > 0:
                pct = 100.0 * done / total
                print(f"\r  {done / 1e6:.1f} / {total / 1e6:.1f} MB ({pct:.1f}%)", end="", flush=True)

        download_lama_model(args.dest, progress_cb=_prog)
        print("\nDone!")
        return 0

    if args.command == "serve":
        import threading
        import webbrowser
        import uvicorn
        from .server import create_app

        app = create_app()
        url = f"http://{args.host}:{args.port}"
        print(f"Opening Backscatter Cleaner Studio at {url}")
        if args.open:
            threading.Timer(1.2, lambda: webbrowser.open(url)).start()
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
        return 0

    mask_params = MaskParams(
        sensitivity=args.sensitivity,
        min_spot_area=args.min_area,
        max_spot_area=args.max_area,
        roundness=args.roundness,
        max_bg_brightness=args.max_bg,
        halo_px=args.halo,
    )
    heal_params = HealParams(method=args.healer, grain_match=args.grain)
    detector = load_detector(args.detector)
    healer = BackscatterHealer()

    if args.healer in ("hybrid", "lama") and not healer.lama_available:
        print("Notice: lama_fp32.onnx not downloaded yet — falling back to fast OpenCV Telea.")
        print("        Run 'python -m backscatter_cleaner.pipeline download-model' to enable LaMa AI healing.")

    if args.command == "clean":
        summary = clean_photo(
            args.input,
            args.output,
            detector=detector,
            healer=healer,
            mask_params=mask_params,
            heal_params=heal_params,
            save_mask_path=args.save_mask,
            auto_protect=args.auto_protect,
        )
        print(
            f"Cleaned {summary['input']} -> {summary['output']} "
            f"({summary['resolution']} {summary['bit_depth']}-bit | "
            f"{summary['spots_detected']} spots, {summary['coverage_pct']}% | "
            f"{summary['healer']} {summary['patches_processed']} patches in {summary['total_s']}s)"
        )
        return 0

    if args.command == "batch":
        args.output_dir.mkdir(parents=True, exist_ok=True)
        files = sorted(
            p for p in args.input_dir.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS
        )
        if not files:
            print(f"No supported images found in {args.input_dir}")
            return 1
        for i, fp in enumerate(files, 1):
            out_path = args.output_dir / f"{fp.stem}{args.suffix}{fp.suffix}"
            summary = clean_photo(
                fp,
                out_path,
                detector=detector,
                healer=healer,
                mask_params=mask_params,
                heal_params=heal_params,
                auto_protect=args.auto_protect,
            )
            print(
                f"[{i}/{len(files)}] {fp.name} -> {out_path.name} "
                f"({summary['spots_detected']} spots | {summary['healer']} {summary['total_s']}s)"
            )
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
