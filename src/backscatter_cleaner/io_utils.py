"""8-bit and 16-bit image I/O preserving ICC color profiles and EXIF metadata."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import tifffile
from PIL import Image, ImageOps


TIFF_EXTS = {".tif", ".tiff"}
PNG_EXTS = {".png"}
JPEG_EXTS = {".jpg", ".jpeg", ".jpe", ".jfif"}
WEBP_EXTS = {".webp"}
AVIF_EXTS = {".avif"}
BMP_EXTS = {".bmp"}
JP2_EXTS = {".jp2", ".j2k"}
SUPPORTED_EXTS = TIFF_EXTS | PNG_EXTS | JPEG_EXTS | WEBP_EXTS | AVIF_EXTS | BMP_EXTS | JP2_EXTS


@dataclass
class ImageData:
    """In-memory normalized float32 RGB image plus original photo metadata."""

    rgb: np.ndarray  # float32, shape (H, W, 3), range [0.0, 1.0]
    bit_depth: int = 8  # 8 or 16
    source_format: str = "PNG"
    icc_profile: Optional[bytes] = None
    exif_bytes: Optional[bytes] = None
    alpha: Optional[np.ndarray] = None  # float32, shape (H, W), range [0.0, 1.0]
    source_path: Optional[Path] = None
    tiff_xmp: Optional[bytes] = None
    tiff_iptc: Optional[bytes] = None
    tiff_tags: Optional[dict[int, str]] = None

    @property
    def height(self) -> int:
        return int(self.rgb.shape[0])

    @property
    def width(self) -> int:
        return int(self.rgb.shape[1])


def _apply_exif_orientation_array(arr: np.ndarray, orientation: int) -> np.ndarray:
    """Apply TIFF/EXIF orientation tag (1-8) to an HxWxC numpy array."""
    if orientation == 2:
        return np.fliplr(arr)
    if orientation == 3:
        return np.rot90(arr, 2)
    if orientation == 4:
        return np.flipud(arr)
    if orientation == 5:
        return np.transpose(arr, (1, 0, 2)) if arr.ndim == 3 else arr.T
    if orientation == 6:
        return np.rot90(arr, 3)
    if orientation == 7:
        return np.rot90(np.fliplr(arr), 3)
    if orientation == 8:
        return np.rot90(arr, 1)
    return arr


def _split_rgb_alpha(arr: np.ndarray) -> tuple[np.ndarray, Optional[np.ndarray]]:
    """Ensure float32 (H, W, 3) RGB and optional (H, W) alpha."""
    if arr.ndim == 2:
        rgb = np.stack([arr, arr, arr], axis=-1)
        return rgb, None
    channels = arr.shape[2]
    if channels == 1:
        rgb = np.repeat(arr, 3, axis=2)
        return rgb, None
    if channels == 3:
        return arr, None
    if channels >= 4:
        return arr[:, :, :3], arr[:, :, 3]
    raise ValueError(f"Unsupported channel count: {channels}")


def _extract_pillow_meta(raw_bytes: bytes) -> tuple[Optional[bytes], Optional[bytes]]:
    """Best-effort ICC profile and EXIF extraction using Pillow."""
    icc = None
    exif = None
    try:
        with Image.open(io.BytesIO(raw_bytes)) as im:
            icc = im.info.get("icc_profile")
            exif = im.info.get("exif")
            if exif is None:
                exif_obj = im.getexif()
                if exif_obj:
                    exif = exif_obj.tobytes()
    except Exception:
        pass
    return icc, exif


def _extract_pillow_meta_path(path: Path) -> tuple[Optional[bytes], Optional[bytes]]:
    """Lazily extract ICC profile and EXIF from disk without reading the whole file into memory."""
    icc = None
    exif = None
    try:
        with Image.open(path) as im:
            icc = im.info.get("icc_profile")
            exif = im.info.get("exif")
            if exif is None:
                exif_obj = im.getexif()
                if exif_obj:
                    exif = exif_obj.tobytes()
    except Exception:
        pass
    return icc, exif


def _load_tiff_from_source(
    tif_source,
    *,
    icc: Optional[bytes],
    exif: Optional[bytes],
    source_path: Optional[Path] = None,
) -> ImageData:
    """Load 8-bit or 16-bit TIFF from a file path or BytesIO preserving bit depth and ICC profile."""
    orientation = 1

    with tifffile.TiffFile(tif_source) as tif:
        page = tif.pages[0]
        if icc is None and 34675 in page.tags:
            val = page.tags[34675].value
            if isinstance(val, (bytes, bytearray)):
                icc = bytes(val)
            elif isinstance(val, np.ndarray):
                icc = val.tobytes()
        if 274 in page.tags:
            try:
                orientation = int(page.tags[274].value)
            except Exception:
                orientation = 1
        # Preserve XMP (700), IPTC (33723), and common ASCII TIFF metadata tags
        def _tag_to_bytes(tag_id: int) -> Optional[bytes]:
            if tag_id not in page.tags:
                return None
            val = page.tags[tag_id].value
            if isinstance(val, (bytes, bytearray)):
                return bytes(val) if val else None
            if isinstance(val, np.ndarray):
                raw = val.tobytes()
                return raw if raw else None
            if isinstance(val, str):
                raw = val.encode("utf-8")
                return raw if raw else None
            return None

        tiff_xmp = _tag_to_bytes(700)
        tiff_iptc = _tag_to_bytes(33723)
        tiff_tags: dict[int, str] = {}
        for str_tag_id in (306, 315, 33432):
            if str_tag_id in page.tags:
                val = page.tags[str_tag_id].value
                if isinstance(val, str) and val.strip():
                    tiff_tags[str_tag_id] = val
                elif isinstance(val, (bytes, bytearray)):
                    try:
                        decoded = bytes(val).rstrip(b"\x00").decode("ascii")
                        if decoded.strip():
                            tiff_tags[str_tag_id] = decoded
                    except Exception:
                        pass

        # Ensure Artist (315) and Copyright (33432) TIFF tags are captured even if Pillow missed them
        tiff_owner_tags: dict[int, object] = {}
        for tag_id in (315, 33432, 40093):
            if tag_id in page.tags:
                val = page.tags[tag_id].value
                if val:
                    tiff_owner_tags[tag_id] = val
        if tiff_owner_tags:
            try:
                ex = Image.Exif()
                if exif:
                    ex.load(exif)
                for tag_id, val in tiff_owner_tags.items():
                    if tag_id not in ex:
                        ex[tag_id] = bytes(val) if isinstance(val, (bytes, bytearray)) else str(val)
                exif = ex.tobytes()
            except Exception:
                pass
        arr = page.asarray()

    # Handle planar (C, H, W) rare TIFF layouts
    if arr.ndim == 3 and arr.shape[0] in (3, 4) and arr.shape[2] > 4:
        arr = np.transpose(arr, (1, 2, 0))

    if arr.dtype == np.uint16:
        bit_depth = 16
        arr_f32 = arr.astype(np.float32) / 65535.0
    elif arr.dtype == np.uint8:
        bit_depth = 8
        arr_f32 = arr.astype(np.float32) / 255.0
    elif np.issubdtype(arr.dtype, np.floating):
        bit_depth = 16
        arr_f32 = np.clip(arr.astype(np.float32), 0.0, 1.0)
    else:
        bit_depth = 8
        arr_f32 = np.clip(arr.astype(np.float32) / float(np.iinfo(arr.dtype).max), 0.0, 1.0)

    if orientation != 1:
        arr_f32 = np.ascontiguousarray(_apply_exif_orientation_array(arr_f32, orientation))

    rgb, alpha = _split_rgb_alpha(arr_f32)
    return ImageData(
        rgb=np.ascontiguousarray(rgb, dtype=np.float32),
        bit_depth=bit_depth,
        source_format="TIFF",
        icc_profile=icc,
        exif_bytes=exif,
        alpha=np.ascontiguousarray(alpha, dtype=np.float32) if alpha is not None else None,
        source_path=source_path,
        tiff_xmp=tiff_xmp,
        tiff_iptc=tiff_iptc,
        tiff_tags=tiff_tags or None,
    )


def _load_tiff_bytes(raw_bytes: bytes, source_path: Optional[Path] = None) -> ImageData:
    """Load 8-bit or 16-bit TIFF from raw bytes preserving bit depth and ICC profile."""
    icc, exif = _extract_pillow_meta(raw_bytes)
    return _load_tiff_from_source(io.BytesIO(raw_bytes), icc=icc, exif=exif, source_path=source_path)


def load_image_bytes(raw_bytes: bytes, filename: str = "image.png", source_path: Optional[Path] = None) -> ImageData:
    """Load an image from raw bytes (TIFF, PNG, JPEG, WEBP)."""
    ext = Path(filename).suffix.lower()

    if ext in TIFF_EXTS or raw_bytes[:4] in (b"II*\x00", b"MM\x00*"):
        return _load_tiff_bytes(raw_bytes, source_path=source_path)

    icc, exif = _extract_pillow_meta(raw_bytes)

    # Check for 16-bit PNG via OpenCV (Pillow drops 16-bit RGB PNGs to 8-bit)
    if ext in PNG_EXTS or raw_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        buf = np.frombuffer(raw_bytes, dtype=np.uint8)
        decoded = cv2.imdecode(buf, cv2.IMREAD_UNCHANGED)
        if decoded is not None and decoded.dtype == np.uint16:
            if decoded.ndim == 3 and decoded.shape[2] == 3:
                decoded = cv2.cvtColor(decoded, cv2.COLOR_BGR2RGB)
            elif decoded.ndim == 3 and decoded.shape[2] == 4:
                decoded = cv2.cvtColor(decoded, cv2.COLOR_BGRA2RGBA)
            arr_f32 = decoded.astype(np.float32) / 65535.0
            rgb, alpha = _split_rgb_alpha(arr_f32)
            return ImageData(
                rgb=np.ascontiguousarray(rgb, dtype=np.float32),
                bit_depth=16,
                source_format="PNG",
                icc_profile=icc,
                exif_bytes=exif,
                alpha=np.ascontiguousarray(alpha, dtype=np.float32) if alpha is not None else None,
                source_path=source_path,
            )

    # Standard 8-bit path with automatic EXIF orientation handling
    with Image.open(io.BytesIO(raw_bytes)) as im:
        src_fmt = (im.format or ext.lstrip(".").upper() or "PNG").upper()
        im = ImageOps.exif_transpose(im)
        has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
        im_conv = im.convert("RGBA" if has_alpha else "RGB")
        arr = np.asarray(im_conv, dtype=np.float32) / 255.0

    rgb, alpha = _split_rgb_alpha(arr)
    return ImageData(
        rgb=np.ascontiguousarray(rgb, dtype=np.float32),
        bit_depth=8,
        source_format=src_fmt,
        icc_profile=icc,
        exif_bytes=exif,
        alpha=np.ascontiguousarray(alpha, dtype=np.float32) if alpha is not None else None,
        source_path=source_path,
    )


def load_image(path: Path | str) -> ImageData:
    """Load an image file from disk (TIFFs stream directly without buffering raw bytes)."""
    p = Path(path)
    if p.suffix.lower() in TIFF_EXTS:
        icc, exif = _extract_pillow_meta_path(p)
        return _load_tiff_from_source(str(p), icc=icc, exif=exif, source_path=p)
    return load_image_bytes(p.read_bytes(), filename=p.name, source_path=p)


def _merge_alpha(rgb: np.ndarray, alpha: Optional[np.ndarray]) -> np.ndarray:
    if alpha is None:
        return rgb
    return np.concatenate([rgb, alpha[:, :, None]], axis=2)


def _copy_exiftool_metadata(src_path: Path, dst_path: Path) -> None:
    """If exiftool is installed, copy full EXIF/XMP/IPTC tags from source to output."""
    exiftool = shutil.which("exiftool")
    if not exiftool or not src_path.exists():
        return
    try:
        subprocess.run(
            [
                exiftool,
                "-q",
                "-q",
                "-overwrite_original",
                "-TagsFromFile",
                str(src_path),
                "-all:all",
                "-Orientation=1",
                str(dst_path),
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
    except Exception:
        pass


def save_image_bytes(
    image_data: ImageData,
    rgb_override: Optional[np.ndarray] = None,
    fmt: Optional[str] = None,
    bit_depth: Optional[int] = None,
    jpeg_quality: int = 95,
) -> tuple[bytes, str, str]:
    """Encode image to bytes. Returns (bytes, mime_type, extension)."""
    rgb = np.clip(rgb_override if rgb_override is not None else image_data.rgb, 0.0, 1.0)
    target_fmt = (fmt or image_data.source_format or "PNG").upper()
    if target_fmt in ("JPG", "JPE", "JFIF"):
        target_fmt = "JPEG"
    if target_fmt == "TIF":
        target_fmt = "TIFF"
    if target_fmt in ("JP2", "J2K"):
        target_fmt = "JPEG2000"
    target_bits = bit_depth if bit_depth is not None else image_data.bit_depth

    if target_fmt == "TIFF":
        merged = _merge_alpha(rgb, image_data.alpha)
        if target_bits == 16:
            arr_out = np.round(merged * 65535.0).astype(np.uint16)
        else:
            arr_out = np.round(merged * 255.0).astype(np.uint8)
        extratags = []
        if image_data.icc_profile:
            extratags.append((34675, "B", len(image_data.icc_profile), image_data.icc_profile, False))
        if image_data.tiff_xmp:
            try:
                extratags.append((700, "B", len(image_data.tiff_xmp), image_data.tiff_xmp, False))
            except Exception:
                pass
        if image_data.tiff_iptc:
            try:
                extratags.append((33723, "B", len(image_data.tiff_iptc), image_data.tiff_iptc, False))
            except Exception:
                pass
        if image_data.tiff_tags:
            for tag_id, tag_val in image_data.tiff_tags.items():
                try:
                    if isinstance(tag_val, str) and tag_val:
                        tag_val.encode("ascii")
                        extratags.append((int(tag_id), "s", 0, tag_val, False))
                except Exception:
                    pass
        buf = io.BytesIO()
        tifffile.imwrite(
            buf,
            arr_out,
            photometric="rgb",
            compression="deflate",
            extratags=extratags or None,
        )
        return buf.getvalue(), "image/tiff", ".tif"

    if target_fmt == "PNG" and target_bits == 16:
        merged = _merge_alpha(rgb, image_data.alpha)
        arr16 = np.round(merged * 65535.0).astype(np.uint16)
        if arr16.shape[2] == 4:
            bgr16 = cv2.cvtColor(arr16, cv2.COLOR_RGBA2BGRA)
        else:
            bgr16 = cv2.cvtColor(arr16, cv2.COLOR_RGB2BGR)
        ok, encoded = cv2.imencode(".png", bgr16)
        if not ok:
            raise RuntimeError("Failed to encode 16-bit PNG")
        return encoded.tobytes(), "image/png", ".png"

    # 8-bit BMP / JPEG2000 / PNG / JPEG / WEBP / AVIF via Pillow
    merged = _merge_alpha(rgb, image_data.alpha if target_fmt not in ("JPEG", "BMP") else None)
    arr8 = np.round(merged * 255.0).astype(np.uint8)
    mode = "RGBA" if arr8.shape[2] == 4 else "RGB"
    im = Image.fromarray(arr8, mode=mode)
    buf = io.BytesIO()
    if target_fmt == "BMP":
        im.save(buf, format="BMP")
        return buf.getvalue(), "image/bmp", ".bmp"
    if target_fmt == "JPEG2000":
        im.save(buf, format="JPEG2000", quality_mode="dB", quality_layers=[45])
        return buf.getvalue(), "image/jp2", ".jp2"

    save_kwargs: dict = {}
    if image_data.icc_profile:
        save_kwargs["icc_profile"] = image_data.icc_profile
    if image_data.exif_bytes and target_fmt in ("JPEG", "PNG", "WEBP", "AVIF"):
        # Clear orientation tag since pixels are already transposed upright
        try:
            exif_obj = Image.Exif()
            exif_obj.load(image_data.exif_bytes)
            exif_obj[274] = 1
            save_kwargs["exif"] = exif_obj.tobytes()
        except Exception:
            pass

    if target_fmt == "JPEG":
        im.save(buf, format="JPEG", quality=jpeg_quality, subsampling=0, **save_kwargs)
        return buf.getvalue(), "image/jpeg", ".jpg"
    if target_fmt == "WEBP":
        im.save(buf, format="WEBP", quality=jpeg_quality, **save_kwargs)
        return buf.getvalue(), "image/webp", ".webp"
    if target_fmt == "AVIF":
        im.save(buf, format="AVIF", quality=jpeg_quality, **save_kwargs)
        return buf.getvalue(), "image/avif", ".avif"

    im.save(buf, format="PNG", compress_level=6, **save_kwargs)
    return buf.getvalue(), "image/png", ".png"


def save_image(
    image_data: ImageData,
    output_path: Path | str,
    rgb_override: Optional[np.ndarray] = None,
    bit_depth: Optional[int] = None,
    jpeg_quality: int = 95,
    preserve_exiftool: bool = True,
) -> Path:
    """Save image to disk, preserving 16-bit depth, ICC profile, and EXIF."""
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    ext = out_p.suffix.lower()
    fmt = None
    if ext in TIFF_EXTS:
        fmt = "TIFF"
    elif ext in PNG_EXTS:
        fmt = "PNG"
    elif ext in JPEG_EXTS:
        fmt = "JPEG"
    elif ext in WEBP_EXTS:
        fmt = "WEBP"
    elif ext in AVIF_EXTS:
        fmt = "AVIF"
    elif ext in BMP_EXTS:
        fmt = "BMP"
    elif ext in JP2_EXTS:
        fmt = "JPEG2000"

    data, _, _ = save_image_bytes(
        image_data,
        rgb_override=rgb_override,
        fmt=fmt,
        bit_depth=bit_depth,
        jpeg_quality=jpeg_quality,
    )
    tmp_path = out_p.with_name(f".{out_p.name}.girgir.tmp")
    try:
        tmp_path.write_bytes(data)
        if preserve_exiftool and image_data.source_path is not None and fmt == "TIFF":
            # Copy EXIF/XMP/IPTC from intact source_path into temp file BEFORE atomic replace
            _copy_exiftool_metadata(image_data.source_path, tmp_path)
        os.replace(tmp_path, out_p)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    return out_p


def encode_preview_image(
    rgb_f32: np.ndarray,
    max_dim: Optional[int] = None,
    fmt: str = "JPEG",
    quality: int = 92,
) -> bytes:
    """Encode an 8-bit preview image for fast browser display."""
    arr = np.clip(rgb_f32, 0.0, 1.0)
    h, w = arr.shape[:2]
    if max_dim and max(h, w) > max_dim:
        scale = max_dim / float(max(h, w))
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        arr = cv2.resize(arr, (new_w, new_h), interpolation=cv2.INTER_AREA)

    arr8 = np.round(arr * 255.0).astype(np.uint8)
    im = Image.fromarray(arr8, mode="RGB")
    buf = io.BytesIO()
    if fmt.upper() == "PNG":
        im.save(buf, format="PNG", compress_level=4)
    else:
        im.save(buf, format="JPEG", quality=quality, subsampling=0)
    return buf.getvalue()
