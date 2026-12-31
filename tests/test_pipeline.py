"""End-to-end automated tests for Backscatter Cleaner (I/O, detector, healer, API)."""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import cv2
import numpy as np
import pytest
import tifffile
from fastapi.testclient import TestClient
from PIL import Image
from PIL.ExifTags import Base as ExifBase, IFD as ExifIFD

from backscatter_cleaner.detector import ClassicalBackscatterDetector
from backscatter_cleaner.donate import build_donation_bundle, build_external_pair_bundle, extract_owner_only_exif
from backscatter_cleaner.eyedropper import extract_spot_sample, match_similar_spots
from backscatter_cleaner.healer import BackscatterHealer, HealParams, is_lama_available
from backscatter_cleaner.io_utils import ImageData, load_image, save_image
from backscatter_cleaner.mask_ops import MaskParams, build_mask
from backscatter_cleaner.pipeline import clean_photo
from backscatter_cleaner.server import create_app
from backscatter_cleaner.updater import is_newer_version, parse_release_payload


def _make_synthetic_underwater_scene(
    h: int = 512,
    w: int = 640,
    seed: int = 123,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Generate (clean_rgb, dirty_rgb, gt_mask_bool) simulating strobe backscatter in blue water."""
    rng = np.random.default_rng(seed)

    # Deep blue-to-cyan underwater gradient
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    r = 0.04 + 0.05 * (1.0 - yy) + 0.015 * np.sin(xx * np.pi)
    g = 0.16 + 0.18 * (1.0 - yy) + 0.03 * np.cos(xx * np.pi)
    b = 0.28 + 0.26 * (1.0 - yy) + 0.02 * xx
    clean = np.stack([r, g, b], axis=-1).astype(np.float32)

    # Add a textured coral-like rock patch in the bottom-right corner
    cy0 = int(h * 0.66)
    cx0 = int(w * 0.62)
    clean[cy0:, cx0:, 0] += 0.22
    clean[cy0:, cx0:, 1] += 0.10
    clean[cy0:, cx0:, 2] -= 0.08
    coral_tex = rng.normal(0.0, 0.03, size=(h - cy0, w - cx0, 3)).astype(np.float32)
    coral_tex = cv2.GaussianBlur(coral_tex, (5, 5), 1.0)
    clean[cy0:, cx0:] += coral_tex

    # Realistic ISO sensor grain across the whole photo
    grain = rng.normal(0.0, 0.01, size=(h, w, 3)).astype(np.float32)
    clean = np.clip(clean + grain, 0.0, 1.0)

    dirty = clean.copy()
    gt_mask = np.zeros((h, w), dtype=bool)

    # Place distinct multi-scale backscatter spots: fine silt, medium snow, and large soft bokeh
    spots = [
        # (cx, cy, radius, intensity)
        (90, 80, 2, 0.65),
        (140, 110, 3, 0.72),
        (220, 95, 5, 0.60),
        (310, 140, 8, 0.55),
        (450, 100, 12, 0.45),
        (180, 260, 22, 0.34),  # Soft bokeh orb
        (350, 240, 6, 0.68),
        (500, 220, 4, 0.70),
        (120, 380, 9, 0.50),
        (270, 410, 3, 0.65),
    ]
    Y, X = np.ogrid[:h, :w]
    for cx, cy, rad, inten in spots:
        dist2 = ((X - cx) ** 2 + (Y - cy) ** 2).astype(np.float32)
        sigma = max(1.0, rad * 0.58)
        blob = np.exp(-dist2 / (2.0 * sigma * sigma)) * inten
        # Warm-white strobe tint
        tint = np.array([0.96, 0.99, 1.00], dtype=np.float32)[None, None, :]
        dirty = np.clip(dirty + blob[:, :, None] * tint, 0.0, 1.0)
        gt_mask |= blob > 0.06

    return clean, dirty, gt_mask


def test_16bit_tiff_roundtrip_preserves_depth_and_icc(tmp_path: Path):
    clean, _, _ = _make_synthetic_underwater_scene(128, 160)
    fake_icc = b"FAKE_ICC_PROFILE_BYTES_1234567890"
    src_img = ImageData(rgb=clean, bit_depth=16, source_format="TIFF", icc_profile=fake_icc)

    out_path = tmp_path / "test_16bit.tif"
    save_image(src_img, out_path, preserve_exiftool=False)

    reloaded = load_image(out_path)
    assert reloaded.bit_depth == 16
    assert reloaded.source_format == "TIFF"
    assert reloaded.icc_profile == fake_icc
    assert reloaded.rgb.shape == clean.shape
    # 16-bit quantization error must be < 1 / 65535
    assert float(np.max(np.abs(reloaded.rgb - clean))) < 1e-4

    with tifffile.TiffFile(out_path) as tif:
        assert tif.pages[0].dtype == np.uint16


def test_classical_detector_and_mask_brushes():
    _, dirty, gt_mask = _make_synthetic_underwater_scene()
    det = ClassicalBackscatterDetector()
    res = det.detect(dirty)

    assert res.prob_map.shape == dirty.shape[:2]
    assert res.prob_map.dtype == np.float32
    assert 0.0 <= float(res.prob_map.min()) <= float(res.prob_map.max()) <= 1.0

    params = MaskParams(sensitivity=0.55, min_spot_area=3, roundness=0.2, halo_px=3)
    mask, stats = build_mask(res.prob_map, res.bg_luma, params)

    assert stats.spot_count >= 8  # Should catch almost all 10 injected spots
    # Check recall on GT spots
    recall = float(np.count_nonzero((mask > 127) & gt_mask)) / float(np.count_nonzero(gt_mask))
    assert recall >= 0.70, f"Expected >= 0.70 recall on synthetic spots, got {recall:.2f}"
    # Check false positive rate on clean pixels is very small
    clean_fp = float(np.count_nonzero((mask > 127) & (~gt_mask))) / float(np.count_nonzero(~gt_mask))
    assert clean_fp < 0.05, f"False positive area too high: {clean_fp:.3f}"

    # Verify Protect Brush strictly suppresses pixels even after halo dilation
    protect = np.zeros(dirty.shape[:2], dtype=np.uint8)
    protect[120:160, 290:330] = 255  # Covers spot at (310, 140)
    add = np.zeros(dirty.shape[:2], dtype=np.uint8)
    add[20:35, 20:35] = 255  # Manual add patch

    mask_brushed, _ = build_mask(res.prob_map, res.bg_luma, params, protect_mask=protect, add_mask=add)
    assert np.count_nonzero(mask_brushed[120:160, 290:330]) == 0
    assert np.all(mask_brushed[20:35, 20:35] == 255)


def test_healer_reduces_backscatter_and_preserves_clean_pixels():
    clean, dirty, gt_mask = _make_synthetic_underwater_scene()
    det = ClassicalBackscatterDetector()
    res = det.detect(dirty)
    mask, _ = build_mask(res.prob_map, res.bg_luma, MaskParams(sensitivity=0.55, halo_px=3))

    healer = BackscatterHealer()
    method = "hybrid" if is_lama_available() else "telea"
    healed, stats = healer.heal(dirty, mask, params=HealParams(method=method, grain_match=0.6))

    assert stats.method_used == method
    assert stats.patches_processed >= 1
    if method == "hybrid":
        assert stats.telea_patches >= 1
        assert stats.lama_patches >= 1

    # Error inside GT backscatter regions should drop dramatically
    mae_before = float(np.mean(np.abs(dirty[gt_mask] - clean[gt_mask])))
    mae_after = float(np.mean(np.abs(healed[gt_mask] - clean[gt_mask])))
    assert mae_after < mae_before * 0.25, f"Expected >75% error drop: before={mae_before:.4f}, after={mae_after:.4f}"

    # Far-away clean pixels (>15 px from any mask) must be bit-for-bit untouched
    far_clean = cv2.dilate(mask, np.ones((31, 31), np.uint8)) == 0
    assert float(np.max(np.abs(healed[far_clean] - dirty[far_clean]))) == 0.0


def test_cli_clean_photo_end_to_end(tmp_path: Path):
    _, dirty, _ = _make_synthetic_underwater_scene(384, 480)
    in_path = tmp_path / "dive.tif"
    out_path = tmp_path / "dive_clean.tif"
    mask_path = tmp_path / "dive_mask.png"

    save_image(ImageData(rgb=dirty, bit_depth=16, source_format="TIFF"), in_path, preserve_exiftool=False)
    summary = clean_photo(
        in_path,
        out_path,
        heal_params=HealParams(method="lama" if is_lama_available() else "telea"),
        save_mask_path=mask_path,
    )
    assert out_path.exists()
    assert mask_path.exists()
    assert summary["bit_depth"] == 16
    assert summary["spots_detected"] >= 5


def test_web_studio_api_flow():
    _, dirty, _ = _make_synthetic_underwater_scene(384, 480)
    img8 = np.round(dirty * 255.0).astype(np.uint8)
    ok, png_buf = cv2.imencode(".png", cv2.cvtColor(img8, cv2.COLOR_RGB2BGR))
    assert ok

    client = TestClient(create_app())

    r_status = client.get("/api/status")
    assert r_status.status_code == 200
    assert any(d["id"] == "classical" for d in r_status.json()["detectors"])

    r_up = client.post(
        "/api/upload",
        files={"file": ("reef.png", io.BytesIO(png_buf.tobytes()), "image/png")},
        data={"detector": "classical"},
    )
    assert r_up.status_code == 200
    sid = r_up.json()["session_id"]

    r_mask = client.post(f"/api/session/{sid}/mask", json={"sensitivity": 0.55, "halo_px": 3})
    assert r_mask.status_code == 200
    assert r_mask.headers["content-type"] == "image/png"
    assert int(r_mask.headers["x-spot-count"]) >= 5

    r_heal = client.post(
        f"/api/session/{sid}/heal",
        json={"sensitivity": 0.55, "halo_px": 3, "method": "hybrid" if is_lama_available() else "telea"},
    )
    assert r_heal.status_code == 200
    assert r_heal.json()["patches_processed"] >= 1

    r_exp = client.get(f"/api/session/{sid}/export?fmt=tiff16")
    assert r_exp.status_code == 200
    assert r_exp.headers["content-type"] == "image/tiff"

    r_exp_mask = client.post(f"/api/session/{sid}/export-mask", json={"sensitivity": 0.55})
    assert r_exp_mask.status_code == 200
    assert r_exp_mask.headers["content-type"] == "image/png"

    r_redet = client.post(f"/api/session/{sid}/redetect?detector=classical")
    assert r_redet.status_code == 200
    assert r_redet.json()["detector"] == "classical_multiscale"

    r_rev = client.post(f"/api/session/{sid}/revert")
    assert r_rev.status_code == 200
    assert client.get(f"/api/session/{sid}/cleaned").status_code == 404

    # Eyedropper API flow: click near spot (220, 95) -> match similar -> heal -> delete -> clear
    r_samp = client.post(f"/api/session/{sid}/sample", json={"nx": 222 / 480.0, "ny": 97 / 384.0})
    assert r_samp.status_code == 200
    samp_id = r_samp.json()["sample"]["id"]
    assert len(r_samp.json()["samples"]) == 1

    r_eye_mask = client.post(
        f"/api/session/{sid}/mask",
        json={"use_eyedropper": True, "eyedropper_tolerance": 0.45, "halo_px": 3},
    )
    assert r_eye_mask.status_code == 200
    assert int(r_eye_mask.headers["x-spot-count"]) >= 3

    r_del = client.delete(f"/api/session/{sid}/samples/{samp_id}")
    assert r_del.status_code == 200
    assert r_del.json()["samples"] == []

    r_clr = client.post(f"/api/session/{sid}/samples/clear")
    assert r_clr.status_code == 200


def test_eyedropper_snaps_and_matches_similar_spots_only():
    _, dirty, _ = _make_synthetic_underwater_scene(512, 640)
    h, w = dirty.shape[:2]

    # Inject a bright vivid orange coral polyp of similar size — white backscatter eyedropper should ignore it!
    cv2.circle(dirty, (540, 380), 6, (0.95, 0.35, 0.05), -1)

    det = ClassicalBackscatterDetector().detect(dirty)
    # Click 3 px off-center from white backscatter spot at (220, 95)
    samp = extract_spot_sample(
        dirty,
        nx=223.0 / (w - 1),
        ny=98.0 / (h - 1),
        sample_id="s1",
        local_sigma_map=det.local_sigma,
    )

    # Should snap within 3 px of true peak (220, 95)
    snap_x = samp.nx * (w - 1)
    snap_y = samp.ny * (h - 1)
    assert abs(snap_x - 220) <= 3.5 and abs(snap_y - 95) <= 3.5
    assert samp.delta_luma > 0.25

    mask, stats = match_similar_spots(
        dirty,
        [samp],
        tolerance=0.45,
        halo_px=3,
        local_sigma_work=det.local_sigma,
    )
    # Should match multiple similar white backscatter spots across the blue water
    assert stats.spot_count >= 5
    assert mask[95, 220] == 255  # Clicked spot itself
    assert mask[240, 350] == 255  # Similar medium white speck elsewhere
    assert mask[220, 500] == 255  # Another similar speck across the frame
    # Must NOT grab the vivid orange polyp or the crusty coral corner
    assert mask[380, 540] == 0
    assert stats.coverage_pct < 4.0


def test_donation_bundle_strips_exif_and_enforces_consent(monkeypatch):
    clean, dirty, gt_mask = _make_synthetic_underwater_scene(320, 400)
    mask_u8 = (gt_mask.astype(np.uint8)) * 255

    # Build rich source EXIF with sensitive tags (Make, Model, DateTime, BodySerial, GPS)
    # AND photographer ownership tags (Artist, Copyright, CameraOwnerName).
    src_exif = Image.Exif()
    src_exif[ExifBase.Artist] = "Hakki Alp Tekin"
    src_exif[40093] = ("Hakkı Alp Tekin" + "\x00").encode("utf-16le")
    src_exif[ExifBase.Copyright] = "(c) 2026 Hakki Alp Tekin"
    src_exif[ExifBase.Make] = "Sony"
    src_exif[ExifBase.Model] = "ILCE-7M4"
    src_exif[ExifBase.DateTime] = "2026:05:10 11:22:33"
    src_exif.get_ifd(ExifIFD.Exif)[ExifBase.CameraOwnerName] = "Hakki Alp Tekin"
    src_exif.get_ifd(ExifIFD.Exif)[ExifBase.BodySerialNumber] = "SECRET-SN-12345"
    src_exif.get_ifd(ExifIFD.GPSInfo)[1] = "N"
    src_exif_bytes = src_exif.tobytes()

    # A. Credited mode (anonymous=False) -> preserves ONLY owner/copyright EXIF + records contributor name
    bundle = build_donation_bundle(
        before_rgb=dirty,
        full_mask_u8=mask_u8,
        after_rgb=clean,
        include_after=True,
        water_type="wreck",
        rating="brush_refined",
        had_brush_edits=True,
        used_eyedropper=True,
        notes="test dive",
        source_exif_bytes=src_exif_bytes,
        anonymous=False,
    )
    zip_bytes = bundle.to_zip_bytes()
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = set(zf.namelist())
        assert {"before.jpg", "mask.png", "after.jpg", "meta.json"} <= names
        meta = json.loads(zf.read("meta.json").decode("utf-8"))
        assert meta["consent"]["accepted"] is True
        assert meta["contributor"]["anonymous"] is False
        assert meta["contributor"]["display_name"] == "Hakkı Alp Tekin"
        assert meta["image"]["exif_stripped_except_owner"] is True
        assert meta["image"]["owner_exif_preserved"] is True
        assert meta["labels"]["water_type"] == "wreck"
        assert meta["labels"]["had_brush_edits"] is True

        # Verify donated JPEG preserves ONLY owner/copyright EXIF and strips Make/Model/Serial/DateTime/GPS/ICC
        for fname in ("before.jpg", "after.jpg"):
            with Image.open(io.BytesIO(zf.read(fname))) as im:
                assert "icc_profile" not in im.info
                ex = im.getexif()
                assert ExifBase.Artist in ex
                assert ex.get(ExifBase.Copyright) == "(c) 2026 Hakki Alp Tekin"
                # Full Unicode Turkish name preserved in XPAuthor (40093)
                xp_raw = ex.get(40093)
                assert isinstance(xp_raw, bytes)
                assert xp_raw.decode("utf-16le").rstrip("\x00") == "Hakkı Alp Tekin"
                assert ex.get_ifd(ExifIFD.Exif).get(ExifBase.CameraOwnerName) == "Hakki Alp Tekin"
                # Sensitive fields MUST be stripped
                assert ExifBase.Make not in ex
                assert ExifBase.Model not in ex
                assert ExifBase.DateTime not in ex
                assert ExifBase.BodySerialNumber not in ex.get_ifd(ExifIFD.Exif)
                assert len(ex.get_ifd(ExifIFD.GPSInfo)) == 0

    # B. Anonymous mode (anonymous=True) -> strips ALL EXIF including Artist & Copyright!
    anon_bundle = build_donation_bundle(
        before_rgb=dirty,
        full_mask_u8=mask_u8,
        after_rgb=clean,
        include_after=True,
        source_exif_bytes=src_exif_bytes,
        anonymous=True,
        contributor_name="Should Be Ignored",
    )
    assert anon_bundle.meta["contributor"]["anonymous"] is True
    assert anon_bundle.meta["contributor"]["display_name"] == ""
    assert anon_bundle.meta["image"]["exif_stripped_all"] is True
    assert anon_bundle.meta["image"]["owner_exif_preserved"] is False
    for raw_jpg in (anon_bundle.before_jpg, anon_bundle.after_jpg):
        assert raw_jpg is not None
        with Image.open(io.BytesIO(raw_jpg)) as im:
            assert len(im.getexif()) == 0
            assert "icc_profile" not in im.info

    # Photo with NO owner tags (only Make + GPS) -> zero EXIF tags in output
    no_owner_exif = Image.Exif()
    no_owner_exif[ExifBase.Make] = "Nikon"
    no_owner_exif.get_ifd(ExifIFD.GPSInfo)[1] = "N"
    assert extract_owner_only_exif(no_owner_exif.tobytes()) is None

    # Verify API enforces explicit consent and streams valid zip preserving owner while stripping GPS/Make
    im_dirty = Image.fromarray(np.round(dirty * 255.0).astype(np.uint8), mode="RGB")
    jpg_buf = io.BytesIO()
    im_dirty.save(jpg_buf, format="JPEG", quality=95, exif=src_exif_bytes)
    client = TestClient(create_app())
    sid = client.post(
        "/api/upload",
        files={"file": ("wreck.jpg", io.BytesIO(jpg_buf.getvalue()), "image/jpeg")},
        data={"detector": "classical"},
    ).json()["session_id"]

    # Missing consent -> rejected (400)
    r_no = client.post(f"/api/session/{sid}/donate", json={"consent_accepted": False, "mode": "upload"})
    assert r_no.status_code == 400

    # Download/local modes are disabled -> rejected (400)
    r_dl = client.post(f"/api/session/{sid}/donate", json={"consent_accepted": True, "mode": "download"})
    assert r_dl.status_code == 400
    r_loc = client.post(f"/api/session/{sid}/donate", json={"consent_accepted": True, "mode": "local"})
    assert r_loc.status_code == 400

    # Accepted consent with server upload configured -> uploads scrubbed bundle with owner preserved
    import backscatter_cleaner.server as srv_mod

    monkeypatch.setenv("BACKSCATTER_DONATE_URL", "https://collector.example/upload")
    captured = []
    monkeypatch.setattr(
        srv_mod,
        "upload_donation_bundle",
        lambda b, url: (captured.append((b, url)) or {"status": "accepted"}),
    )
    # 1. Anonymous upload -> strips ALL EXIF
    r_anon = client.post(
        f"/api/session/{sid}/donate",
        json={"consent_accepted": True, "water_type": "wreck", "rating": "great", "anonymous": True, "mode": "upload"},
    )
    assert r_anon.status_code == 200
    assert len(captured) == 1
    with Image.open(io.BytesIO(captured[0][0].before_jpg)) as im:
        assert len(im.getexif()) == 0

    # 2. Credited upload -> keeps owner/copyright & strips GPS/Make + records contributor name & structured labels
    r_ok = client.post(
        f"/api/session/{sid}/donate",
        json={
            "consent_accepted": True,
            "scene_type": "wreck_cave",
            "water_type": "green_murky",
            "backscatter_type": "large_bokeh",
            "tricky_elements": ["bubbles", "coral_wreck", "bubbles"],
            "rating": "great",
            "anonymous": False,
            "contributor_name": "Hakkı Alp Tekin",
            "mode": "upload",
        },
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "uploaded"
    assert len(captured) == 2
    up_bundle, up_url = captured[1]
    assert up_url == "https://collector.example/upload"
    assert up_bundle.meta["labels"]["scene_type"] == "wreck_cave"
    assert up_bundle.meta["labels"]["water_type"] == "green_murky"
    assert up_bundle.meta["labels"]["backscatter_type"] == "large_bokeh"
    assert up_bundle.meta["labels"]["tricky_elements"] == ["bubbles", "coral_wreck"]
    assert up_bundle.meta["contributor"]["anonymous"] is False
    assert up_bundle.meta["contributor"]["display_name"] == "Hakkı Alp Tekin"
    with Image.open(io.BytesIO(up_bundle.before_jpg)) as im:
        ex = im.getexif()
        assert ex.get(ExifBase.Copyright) == "(c) 2026 Hakki Alp Tekin"
        assert ExifBase.Make not in ex
        assert len(ex.get_ifd(ExifIFD.GPSInfo)) == 0

    # Verify /api/thanks endpoint responds cleanly offline
    monkeypatch.setenv("BACKSCATTER_DONATE_URL", "")
    r_thanks = client.get("/api/thanks")
    assert r_thanks.status_code == 200
    assert "contributors" in r_thanks.json()


def test_updater_version_comparison_and_endpoint():
    assert is_newer_version("v0.3.0", "0.2.0") is True
    assert is_newer_version("v0.2.1", "0.2.0") is True
    assert is_newer_version("v0.2.0", "0.2.0") is False
    assert is_newer_version("v0.1.9", "0.2.0") is False

    payload = {
        "tag_name": "v0.5.1",
        "html_url": "https://github.com/example/backscatter-cleaner/releases/tag/v0.5.1",
        "body": "Better bokeh detection",
        "assets": [
            {
                "name": "Girgir-Setup.exe",
                "browser_download_url": "https://github.com/example/girgir/releases/download/v0.5.1/Girgir-Setup.exe",
                "size": 52345678,
            },
            {
                "name": "Girgir-Windows-Portable.zip",
                "browser_download_url": "https://github.com/example/girgir/releases/download/v0.5.1/Girgir-Windows-Portable.zip",
                "size": 51345678,
            },
            {
                "name": "Girgir-v0.5.1-macOS-arm64-Beta.dmg",
                "browser_download_url": "https://github.com/example/girgir/releases/download/v0.5.1/Girgir-v0.5.1-macOS-arm64-Beta.dmg",
                "size": 48345678,
            },
            {
                "name": "detector_v2.onnx",
                "browser_download_url": "https://github.com/example/girgir/releases/download/v0.5.1/detector_v2.onnx",
                "size": 25000000,
            },
        ],
    }

    parsed_win = parse_release_payload(payload, current_version="0.2.0", platform="win32")
    assert parsed_win["update_available"] is True
    assert parsed_win["latest_version"] == "0.5.1"
    assert parsed_win["download_url"].endswith("Girgir-Setup.exe")
    assert parsed_win["macos_dmg_url"].endswith("Girgir-v0.5.1-macOS-arm64-Beta.dmg")
    assert len(parsed_win["detector_models"]) == 1

    parsed_mac = parse_release_payload(payload, current_version="0.2.0", platform="darwin")
    assert parsed_mac["download_url"].endswith("Girgir-v0.5.1-macOS-arm64-Beta.dmg")
    assert parsed_mac["macos_dmg_url"].endswith(".dmg")
    assert parsed_mac["can_self_update"] is False

    payload_no_dmg = dict(payload, assets=[a for a in payload["assets"] if not a["name"].endswith(".dmg")])
    parsed_mac_nodmg = parse_release_payload(payload_no_dmg, current_version="0.2.0", platform="darwin")
    assert parsed_mac_nodmg["download_url"] == payload["html_url"]
    assert parsed_mac_nodmg["macos_dmg_url"] == ""

    client = TestClient(create_app())
    r = client.get("/api/update/check")
    assert r.status_code == 200
    assert "current_version" in r.json()

    # Verify default index.html serves Turkish as default with i18n.js included
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert 'lang="tr"' in r_home.text
    assert "/static/i18n.js" in r_home.text


def test_i18n_tr_and_en_keys_complete():
    root = Path(__file__).resolve().parents[1]
    i18n_src = (root / "web" / "i18n.js").read_text(encoding="utf-8")
    html_src = (root / "web" / "index.html").read_text(encoding="utf-8")
    js_src = (root / "web" / "app.js").read_text(encoding="utf-8")

    tr_block = i18n_src.split("tr: {", 1)[1].split("en: {", 1)[0]
    en_block = i18n_src.split("en: {", 1)[1].split("};", 1)[0]
    tr_keys = set(re.findall(r"^\s+([a-z0-9_]+):", tr_block, re.M))
    en_keys = set(re.findall(r"^\s+([a-z0-9_]+):", en_block, re.M))

    used = set(re.findall(r'data-i18n(?:-[a-z]+)?="([a-z0-9_]+)"', html_src))
    used |= set(re.findall(r'\bt\("([a-z0-9_]+)"', js_src))

    assert len(used) >= 80
    assert not (used - tr_keys), f"Missing Turkish translations: {sorted(used - tr_keys)}"
    assert not (used - en_keys), f"Missing English translations: {sorted(used - en_keys)}"
    assert tr_keys == en_keys, f"TR/EN key mismatch: tr-en={tr_keys - en_keys}, en-tr={en_keys - tr_keys}"

    # Verify every DOM element ID referenced by web/app.js exists in web/index.html
    html_ids = set(re.findall(r'id="([^"]+)"', html_src))
    js_ids = set(re.findall(r'\$\("([a-z0-9-]+)"\)', js_src))
    assert not (js_ids - html_ids), f"Missing HTML element IDs referenced in app.js: {sorted(js_ids - html_ids)}"


def test_feedback_endpoint_with_optional_scrubbed_photo(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BACKSCATTER_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("BACKSCATTER_DONATE_URL", "")
    monkeypatch.setenv("BACKSCATTER_FEEDBACK_URL", "")
    client = TestClient(create_app())

    # Too-short message -> rejected (400)
    r_bad = client.post("/api/feedback", json={"category": "bug", "message": "hi"})
    assert r_bad.status_code == 400

    # Upload a photo and submit feedback with optional EXIF-scrubbed photo attached
    _, dirty, _ = _make_synthetic_underwater_scene(256, 320)
    img8 = np.round(dirty * 255.0).astype(np.uint8)
    ok, png_buf = cv2.imencode(".png", cv2.cvtColor(img8, cv2.COLOR_RGB2BGR))
    assert ok
    sid = client.post(
        "/api/upload",
        files={"file": ("dive.png", io.BytesIO(png_buf.tobytes()), "image/png")},
        data={"detector": "classical"},
    ).json()["session_id"]

    r_fb = client.post(
        "/api/feedback",
        json={
            "session_id": sid,
            "category": "quality",
            "message": "Missed a faint bokeh spot in the top left corner.",
            "contact": "@diver_test",
            "include_diagnostics": True,
            "attach_photo": True,
            "lang": "tr",
            "healer": "hybrid",
        },
    )
    assert r_fb.status_code == 200
    body = r_fb.json()
    assert body["status"] == "saved_local"
    assert body["attached_photo"] is True

    saved_dir = Path(body["path"])
    assert (saved_dir / "feedback.json").exists()
    assert (saved_dir / "photo_bundle.zip").exists()
    fb_data = json.loads((saved_dir / "feedback.json").read_text(encoding="utf-8"))
    assert fb_data["category"] == "quality"
    assert fb_data["diagnostics"]["lang"] == "tr"
    assert fb_data["has_photo_attachment"] is True


def test_external_before_after_donation_flow(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BACKSCATTER_DATA_DIR", str(tmp_path))
    clean, dirty, gt_mask = _make_synthetic_underwater_scene(320, 400)

    # 1. Direct packager test: resizing + auto diff-mask + EXIF/ICC stripping + tone-shift resilience
    # Simulate Before at 400x320 and After exported slightly smaller at 300x240 with mild WB/exposure tweak
    after_small = cv2.resize(clean, (300, 240), interpolation=cv2.INTER_AREA)
    after_graded = np.clip(after_small * 1.06 + 0.02, 0.0, 1.0).astype(np.float32)

    bundle = build_external_pair_bundle(
        before_rgb=dirty,
        after_rgb=after_graded,
        water_type="blue_water",
        cleaned_with="lightroom",
        notes="cleaned manually in LR",
        max_dim=260,
    )
    assert max(bundle.width, bundle.height) == 260
    assert bundle.meta["source"] == "external_pair"
    assert bundle.meta["labels"]["cleaned_with"] == "lightroom"
    assert bundle.meta["labels"]["diff_mask_auto_derived"] is True
    assert bundle.meta["labels"]["tone_shift_detected"] is True
    assert bundle.after_jpg is not None

    with zipfile.ZipFile(io.BytesIO(bundle.to_zip_bytes()), "r") as zf:
        assert {"before.jpg", "after.jpg", "mask.png", "meta.json"} <= set(zf.namelist())
        for name in ("before.jpg", "after.jpg"):
            with Image.open(io.BytesIO(zf.read(name))) as im:
                assert im.size == (bundle.width, bundle.height)
                assert len(im.getexif()) == 0
                assert "icc_profile" not in im.info
        mask_arr = cv2.imdecode(np.frombuffer(zf.read("mask.png"), np.uint8), cv2.IMREAD_GRAYSCALE)
        assert mask_arr.shape == (bundle.height, bundle.width)
        gt_s = cv2.resize(gt_mask.astype(np.uint8), (bundle.width, bundle.height), interpolation=cv2.INTER_NEAREST) > 0
        recall = float(np.count_nonzero((mask_arr > 127) & gt_s)) / max(1, int(np.count_nonzero(gt_s)))
        assert recall >= 0.65, f"Expected derived diff mask to capture removed spots, got recall={recall:.2f}"

    # Reject mismatched aspect ratio & identical images
    with pytest.raises(ValueError, match="aspect_mismatch"):
        build_external_pair_bundle(dirty, clean[:200, :400])
    with pytest.raises(ValueError, match="identical_images"):
        build_external_pair_bundle(dirty, dirty.copy())

    # 2. FastAPI endpoint tests (/api/donate/external) with EXIF-tagged JPEGs
    def _jpeg_with_exif(rgb_f32: np.ndarray, include_owner: bool = True) -> bytes:
        im = Image.fromarray(np.round(np.clip(rgb_f32, 0.0, 1.0) * 255.0).astype(np.uint8), mode="RGB")
        exif = Image.Exif()
        exif[ExifBase.Make] = "UnderwaterCameraTest"
        exif.get_ifd(ExifIFD.GPSInfo)[1] = "N"
        if include_owner:
            exif[ExifBase.Artist] = "Diver Photographer"
            exif[ExifBase.Copyright] = "(c) 2026 Diver Photographer"
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=95, exif=exif.tobytes())
        return buf.getvalue()

    before_bytes = _jpeg_with_exif(dirty, include_owner=True)
    after_bytes = _jpeg_with_exif(clean, include_owner=False)  # After missing owner should inherit from Before
    wrong_crop_bytes = _jpeg_with_exif(clean[:180, :400])

    client = TestClient(create_app())

    # Missing consent -> 400
    r_no_consent = client.post(
        "/api/donate/external",
        files={
            "before_file": ("b.jpg", io.BytesIO(before_bytes), "image/jpeg"),
            "after_file": ("a.jpg", io.BytesIO(after_bytes), "image/jpeg"),
        },
        data={"consent_accepted": "false", "mode": "upload"},
    )
    assert r_no_consent.status_code == 400

    # Aspect ratio mismatch -> 400
    r_mismatch = client.post(
        "/api/donate/external",
        files={
            "before_file": ("b.jpg", io.BytesIO(before_bytes), "image/jpeg"),
            "after_file": ("a.jpg", io.BytesIO(wrong_crop_bytes), "image/jpeg"),
        },
        data={"consent_accepted": "true", "mode": "upload"},
    )
    assert r_mismatch.status_code == 400
    assert "aspect_mismatch" in r_mismatch.json()["detail"]

    # Identical files -> 400
    r_same = client.post(
        "/api/donate/external",
        files={
            "before_file": ("b.jpg", io.BytesIO(before_bytes), "image/jpeg"),
            "after_file": ("a.jpg", io.BytesIO(before_bytes), "image/jpeg"),
        },
        data={"consent_accepted": "true", "mode": "upload"},
    )
    assert r_same.status_code == 400
    assert "identical_images" in r_same.json()["detail"]

    # Download / local zip modes are disabled -> 400
    r_zip = client.post(
        "/api/donate/external",
        files={
            "before_file": ("before_dive.jpg", io.BytesIO(before_bytes), "image/jpeg"),
            "after_file": ("after_dive.jpg", io.BytesIO(after_bytes), "image/jpeg"),
        },
        data={"consent_accepted": "true", "mode": "download"},
    )
    assert r_zip.status_code == 400

    r_loc = client.post(
        "/api/donate/external",
        files={
            "before_file": ("before_dive.jpg", io.BytesIO(before_bytes), "image/jpeg"),
            "after_file": ("after_dive.jpg", io.BytesIO(after_bytes), "image/jpeg"),
        },
        data={"consent_accepted": "true", "mode": "local"},
    )
    assert r_loc.status_code == 400

    # Upload mode -> uploads owner-preserving, GPS-stripped bundle to configured server URL
    uploaded_calls = []
    import backscatter_cleaner.server as srv_mod

    monkeypatch.setenv("BACKSCATTER_DONATE_URL", "https://collector.example/upload")
    monkeypatch.setattr(
        srv_mod,
        "upload_donation_bundle",
        lambda b, url: (uploaded_calls.append((b, url)) or {"status": "accepted"}),
    )
    # 1. Anonymous external upload -> ALL EXIF stripped
    r_up_anon = client.post(
        "/api/donate/external",
        files={
            "before_file": ("before_dive.jpg", io.BytesIO(before_bytes), "image/jpeg"),
            "after_file": ("after_dive.jpg", io.BytesIO(after_bytes), "image/jpeg"),
        },
        data={
            "consent_accepted": "true",
            "water_type": "wreck",
            "cleaned_with": "bsxt",
            "anonymous": "true",
            "mode": "upload",
        },
    )
    assert r_up_anon.status_code == 200
    assert len(uploaded_calls) == 1
    assert uploaded_calls[0][0].meta["contributor"]["anonymous"] is True
    for raw_jpg in (uploaded_calls[0][0].before_jpg, uploaded_calls[0][0].after_jpg):
        assert raw_jpg is not None
        with Image.open(io.BytesIO(raw_jpg)) as im:
            assert len(im.getexif()) == 0

    # 2. Credited external upload -> owner/copyright preserved, GPS/Make stripped, name & structured labels recorded
    r_up = client.post(
        "/api/donate/external",
        files={
            "before_file": ("before_dive.jpg", io.BytesIO(before_bytes), "image/jpeg"),
            "after_file": ("after_dive.jpg", io.BytesIO(after_bytes), "image/jpeg"),
        },
        data={
            "consent_accepted": "true",
            "scene_type": "macro",
            "water_type": "dark_night",
            "backscatter_type": "fine_silt",
            "tricky_elements": "spotted_eyes,bubbles",
            "cleaned_with": "bsxt",
            "only_backscatter_removed": "false",
            "anonymous": "false",
            "contributor_name": "",
            "mode": "upload",
        },
    )
    assert r_up.status_code == 200
    assert r_up.json()["status"] == "uploaded"
    assert len(uploaded_calls) == 2
    ext_bundle, ext_url = uploaded_calls[1]
    assert ext_url == "https://collector.example/upload"
    assert ext_bundle.meta["source"] == "external_pair"
    assert ext_bundle.meta["labels"]["scene_type"] == "macro"
    assert ext_bundle.meta["labels"]["water_type"] == "dark_night"
    assert ext_bundle.meta["labels"]["backscatter_type"] == "fine_silt"
    assert ext_bundle.meta["labels"]["tricky_elements"] == ["spotted_eyes", "bubbles"]
    assert ext_bundle.meta["labels"]["only_backscatter_removed"] is False
    assert ext_bundle.meta["labels"]["cleaned_with"] == "bsxt"
    assert ext_bundle.meta["contributor"]["anonymous"] is False
    assert ext_bundle.meta["contributor"]["display_name"] == "Diver Photographer"
    assert ext_bundle.meta["image"]["exif_stripped_except_owner"] is True
    assert ext_bundle.meta["image"]["owner_exif_preserved"] is True
    for raw_jpg in (ext_bundle.before_jpg, ext_bundle.after_jpg):
        assert raw_jpg is not None
        with Image.open(io.BytesIO(raw_jpg)) as im:
            ex = im.getexif()
            assert ex.get(ExifBase.Artist) == "Diver Photographer"
            assert ex.get(ExifBase.Copyright) == "(c) 2026 Diver Photographer"
            assert ExifBase.Make not in ex
            assert len(ex.get_ifd(ExifIFD.GPSInfo)) == 0


def test_mask_rejects_diagonal_streak_and_keeps_circle():
    prob = np.zeros((200, 200), dtype=np.float32)
    bg = np.full((200, 200), 0.2, dtype=np.float32)
    # 45-degree diagonal streak (high axis-aligned bbox aspect, very low rotated aspect)
    cv2.line(prob, (20, 20), (110, 110), 0.95, thickness=4)
    # Circular spot
    cv2.circle(prob, (150, 60), 9, 0.95, -1)

    mask, stats = build_mask(
        prob,
        bg,
        MaskParams(sensitivity=0.55, min_spot_area=3, roundness=0.25, halo_px=2),
    )
    assert stats.spot_count == 1
    assert mask[60, 150] == 255
    assert np.count_nonzero(mask[55:75, 55:75]) == 0


def test_foreground_appendage_suppressed_vs_isolated_speck():
    h, w = 320, 400
    img = np.full((h, w, 3), [0.04, 0.14, 0.24], dtype=np.float32)
    # Large bright foreground body attached to bottom border with a protruding bright appendage
    cv2.rectangle(img, (40, 210), (190, 319), (0.55, 0.60, 0.64), -1)
    cv2.line(img, (140, 210), (165, 130), (0.55, 0.60, 0.64), thickness=12)
    # Isolated bright backscatter speck far out in open water
    cv2.circle(img, (310, 90), 5, (0.75, 0.80, 0.84), -1)

    res = ClassicalBackscatterDetector().detect(img)
    # Isolated speck should stay strongly detected; appendage rim near body should be suppressed
    assert float(res.prob_map[90, 310]) > 0.70
    assert float(res.prob_map[200, 143]) < float(res.prob_map[90, 310]) * 0.65
    assert float(res.prob_map[260, 110]) < 0.25


def test_tight_crop_telea_healing_and_clean_pixels():
    clean, dirty, gt_mask = _make_synthetic_underwater_scene(512, 640)
    det = ClassicalBackscatterDetector()
    res = det.detect(dirty)
    mask, _ = build_mask(res.prob_map, res.bg_luma, MaskParams(sensitivity=0.55, halo_px=3))

    healer = BackscatterHealer()
    healed, stats = healer.heal(
        dirty,
        mask,
        params=HealParams(method="telea", grain_match=0.6),
        local_sigma=res.local_sigma,
    )
    assert stats.method_used == "telea"
    assert stats.telea_patches >= 1
    assert stats.lama_patches == 0

    mae_before = float(np.mean(np.abs(dirty[gt_mask] - clean[gt_mask])))
    mae_after = float(np.mean(np.abs(healed[gt_mask] - clean[gt_mask])))
    assert mae_after < mae_before * 0.30

    far_clean = cv2.dilate(mask, np.ones((31, 31), np.uint8)) == 0
    assert float(np.max(np.abs(healed[far_clean] - dirty[far_clean]))) == 0.0


def test_avif_roundtrip_io(tmp_path: Path):
    clean, _, _ = _make_synthetic_underwater_scene(128, 160)
    src_img = ImageData(rgb=clean, bit_depth=8, source_format="AVIF")

    out_path = tmp_path / "test_roundtrip.avif"
    save_image(src_img, out_path, preserve_exiftool=False)
    assert out_path.exists()

    reloaded = load_image(out_path)
    assert reloaded.source_format == "AVIF"
    assert reloaded.rgb.shape == clean.shape
    assert float(np.mean(np.abs(reloaded.rgb - clean))) < 0.03


def test_mask_spot_count_updates_after_protect_mask():
    prob = np.zeros((200, 200), dtype=np.float32)
    bg = np.full((200, 200), 0.2, dtype=np.float32)
    cv2.circle(prob, (50, 50), 6, 0.95, -1)
    cv2.circle(prob, (150, 50), 6, 0.95, -1)
    cv2.circle(prob, (100, 140), 6, 0.95, -1)

    _, stats_all = build_mask(prob, bg, MaskParams(sensitivity=0.55, halo_px=2))
    assert stats_all.spot_count == 3

    protect = np.zeros((200, 200), dtype=np.uint8)
    protect[30:70, 30:70] = 255  # Completely covers spot at (50, 50)
    mask_prot, stats_prot = build_mask(
        prob, bg, MaskParams(sensitivity=0.55, halo_px=2), protect_mask=protect
    )
    assert stats_prot.spot_count == 2
    assert np.count_nonzero(mask_prot[30:70, 30:70]) == 0


def test_subject_protector_and_auto_protect_api():
    from backscatter_cleaner.subject_protect import SubjectProtector, is_subject_model_available

    assert is_subject_model_available() is True
    protector = SubjectProtector()
    _, subj_provider, _, _ = protector._get_session_entry()
    assert subj_provider == "CPUExecutionProvider"

    # Empty uniform blue water must NOT hallucinate a large subject mask
    flat_water = np.full((256, 320, 3), [0.05, 0.18, 0.34], dtype=np.float32)
    flat_mask, flat_cov = protector.predict_mask(flat_water, threshold=0.5, dilate_px=2)
    assert flat_mask.shape == (256, 320)
    assert flat_cov < 5.0

    # High-contrast centered object should produce a clean mask
    subj_img = flat_water.copy()
    cv2.circle(subj_img, (160, 128), 55, (0.92, 0.62, 0.30), -1)
    subj_mask, subj_cov = protector.predict_mask(subj_img, threshold=0.5, dilate_px=2)
    assert subj_mask.shape == (256, 320)
    assert subj_cov > 2.0

    # Verify API status, detector filtering, and /auto-protect endpoint
    client = TestClient(create_app())
    r_status = client.get("/api/status")
    assert r_status.status_code == 200
    status = r_status.json()
    assert status["subject_protect_available"] is True
    assert all("u2netp" not in d["id"].lower() for d in status["detectors"])

    img8 = np.round(subj_img * 255.0).astype(np.uint8)
    ok, png_buf = cv2.imencode(".png", cv2.cvtColor(img8, cv2.COLOR_RGB2BGR))
    assert ok
    r_up = client.post(
        "/api/upload",
        files={"file": ("subject.png", io.BytesIO(png_buf.tobytes()), "image/png")},
        data={"detector": "classical"},
    )
    assert r_up.status_code == 200
    up = r_up.json()
    sid = up["session_id"]

    r_ap = client.post(
        f"/api/session/{sid}/auto-protect",
        json={"threshold": 0.5, "dilate_px": 2},
    )
    assert r_ap.status_code == 200
    assert r_ap.headers["content-type"] == "image/png"
    assert float(r_ap.headers["x-subject-coverage-pct"]) > 0.0
    assert float(r_ap.headers["x-protect-ms"]) >= 0.0
    with Image.open(io.BytesIO(r_ap.content)) as im:
        assert im.mode == "RGBA"
        assert im.size == (up["preview_width"], up["preview_height"])


def test_bmp_and_jp2_roundtrip_io(tmp_path: Path):
    clean, _, _ = _make_synthetic_underwater_scene(128, 160)

    # BMP roundtrip (lossless 8-bit)
    bmp_path = tmp_path / "test_roundtrip.bmp"
    save_image(ImageData(rgb=clean, bit_depth=8, source_format="BMP"), bmp_path, preserve_exiftool=False)
    reloaded_bmp = load_image(bmp_path)
    assert reloaded_bmp.source_format == "BMP"
    assert reloaded_bmp.rgb.shape == clean.shape
    assert float(np.max(np.abs(reloaded_bmp.rgb - clean))) < 0.01

    # JPEG 2000 roundtrip
    jp2_path = tmp_path / "test_roundtrip.jp2"
    save_image(ImageData(rgb=clean, bit_depth=8, source_format="JPEG2000"), jp2_path, preserve_exiftool=False)
    reloaded_jp2 = load_image(jp2_path)
    assert reloaded_jp2.source_format == "JPEG2000"
    assert reloaded_jp2.rgb.shape == clean.shape
    assert float(np.mean(np.abs(reloaded_jp2.rgb - clean))) < 0.03

    # JFIF roundtrip (maps to JPEG)
    jfif_path = tmp_path / "test_roundtrip.jfif"
    save_image(ImageData(rgb=clean, bit_depth=8, source_format="JFIF"), jfif_path, preserve_exiftool=False)
    reloaded_jfif = load_image(jfif_path)
    assert reloaded_jfif.source_format == "JPEG"
    assert reloaded_jfif.rgb.shape == clean.shape
    assert float(np.mean(np.abs(reloaded_jfif.rgb - clean))) < 0.03


def test_client_lifecycle_heartbeat_and_goodbye_endpoints():
    import time

    from backscatter_cleaner.server import ClientLifecycle

    app = create_app()
    client = TestClient(app)

    # Health probe must NOT mark a browser client as connected
    r_probe = client.get("/api/status?probe=1")
    assert r_probe.status_code == 200
    snap = app.state.lifecycle.snapshot()
    assert snap["ever_connected"] is False
    assert snap["active_clients"] == 0

    # Loading "/" marks ever_connected=True
    r_index = client.get("/")
    assert r_index.status_code == 200
    snap = app.state.lifecycle.snapshot()
    assert snap["ever_connected"] is True
    assert snap["active_clients"] == 0
    assert snap["last_disconnect"] is None

    # Heartbeat registers active client
    r_hb = client.post("/api/client/heartbeat", json={"client_id": "win-1"})
    assert r_hb.status_code == 200
    snap = app.state.lifecycle.snapshot()
    assert snap["active_clients"] == 1
    assert snap["last_disconnect"] is None

    # Goodbye removes client and sets last_disconnect
    r_bye = client.post("/api/client/goodbye?client_id=win-1")
    assert r_bye.status_code == 200
    snap = app.state.lifecycle.snapshot()
    assert snap["active_clients"] == 0
    assert snap["last_disconnect"] is not None

    # Stale client pruning works after stale_s
    lc = ClientLifecycle()
    lc.heartbeat("stale-1")
    future = time.monotonic() + 300.0
    snap_stale = lc.snapshot(stale_s=120.0, now=future)
    assert snap_stale["active_clients"] == 0
    assert snap_stale["last_disconnect"] == future


def test_launcher_survives_edge_early_process_exit_via_heartbeat():
    import threading
    import time

    from backscatter_cleaner.launcher import _wait_for_app_window
    from backscatter_cleaner.server import ClientLifecycle

    class FakeImmediateExitProc:
        def poll(self):
            return 0

    lc = ClientLifecycle()
    active_job = {"running": False}
    result: dict[str, str] = {}

    def _runner():
        result["reason"] = _wait_for_app_window(
            FakeImmediateExitProc(),
            lc,
            has_active_jobs=lambda: active_job["running"],
            connect_grace_s=2.0,
            disconnect_grace_s=0.15,
            stale_client_s=120.0,
            first_heartbeat_grace_s=2.0,
            poll_interval_s=0.02,
        )

    t = threading.Thread(target=_runner, daemon=True)
    t.start()

    # Wait briefly after simulated early Edge exit, then send heartbeat
    time.sleep(0.08)
    assert t.is_alive()
    lc.heartbeat("tab-1")
    time.sleep(0.25)
    assert t.is_alive()

    # Simulate page reload (goodbye followed quickly by heartbeat within disconnect_grace_s)
    lc.goodbye("tab-1")
    time.sleep(0.05)
    lc.heartbeat("tab-1")
    time.sleep(0.25)
    assert t.is_alive()

    # Simulate active heal/download job while no clients are connected
    active_job["running"] = True
    lc.goodbye("tab-1")
    time.sleep(0.25)
    assert t.is_alive()

    # Finish job -> exits cleanly with all_clients_closed
    active_job["running"] = False
    t.join(timeout=1.5)
    assert not t.is_alive()
    assert result["reason"] == "all_clients_closed"


def test_launcher_exits_if_browser_never_connects():
    from backscatter_cleaner.launcher import _wait_for_app_window
    from backscatter_cleaner.server import ClientLifecycle

    class FakeImmediateExitProc:
        def poll(self):
            return 0

    reason = _wait_for_app_window(
        FakeImmediateExitProc(),
        ClientLifecycle(),
        connect_grace_s=0.12,
        disconnect_grace_s=0.1,
        poll_interval_s=0.02,
    )
    assert reason == "never_connected"


def test_launcher_app_mode_cmd_disables_background_mode():
    from backscatter_cleaner.launcher import _build_app_mode_cmd

    cmd = _build_app_mode_cmd(
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "http://127.0.0.1:8765",
        Path(r"C:\Users\test\AppData\Local\Girgir\app_window_profile"),
    )
    assert "--disable-background-mode" in cmd
    assert "--app=http://127.0.0.1:8765" in cmd
    assert r"--user-data-dir=C:\Users\test\AppData\Local\Girgir\app_window_profile" in cmd


def test_launcher_native_window_configures_webview_settings(monkeypatch, tmp_path: Path):
    import sys
    import types

    from backscatter_cleaner import launcher

    captured: dict = {}

    class FakeEvent:
        def __init__(self):
            self.handlers = []

        def __iadd__(self, fn):
            self.handlers.append(fn)
            return self

    class FakeWindow:
        def __init__(self):
            self.events = types.SimpleNamespace(shown=FakeEvent())

    fake_webview = types.ModuleType("webview")
    fake_webview.settings = {}

    def fake_create_window(**kwargs):
        captured["create_kwargs"] = kwargs
        return FakeWindow()

    def fake_start(**kwargs):
        captured["start_kwargs"] = kwargs

    fake_webview.create_window = fake_create_window
    fake_webview.start = fake_start

    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    monkeypatch.setattr(launcher, "get_data_root", lambda: tmp_path)

    ok = launcher._launch_native_window("http://127.0.0.1:9999")
    assert ok is True
    assert fake_webview.settings["ALLOW_DOWNLOADS"] is True
    assert fake_webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] is True
    assert captured["create_kwargs"]["url"] == "http://127.0.0.1:9999"
    assert captured["create_kwargs"]["background_color"] == "#191919"
    assert captured["start_kwargs"]["private_mode"] is False
    assert Path(captured["start_kwargs"]["storage_path"]) == tmp_path / "webview_profile"
    if sys.platform == "win32":
        assert captured["start_kwargs"]["gui"] == "edgechromium"
    else:
        assert captured["start_kwargs"]["gui"] is None


def test_launcher_native_window_falls_back_on_webview_error(monkeypatch, tmp_path: Path):
    import sys
    import types

    from backscatter_cleaner import launcher

    class FakeEvent:
        def __iadd__(self, fn):
            return self

    class FakeWindow:
        def __init__(self):
            self.events = types.SimpleNamespace(shown=FakeEvent())

    fake_webview = types.ModuleType("webview")
    fake_webview.settings = {}
    fake_webview.create_window = lambda **kwargs: FakeWindow()

    def fake_start(**kwargs):
        raise RuntimeError("WebView2 missing")

    fake_webview.start = fake_start

    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    monkeypatch.setattr(launcher, "get_data_root", lambda: tmp_path)

    assert launcher._launch_native_window("http://127.0.0.1:9999") is False


def test_self_updater_asset_selection_validation_and_script(tmp_path: Path):
    from backscatter_cleaner.updater import (
        _is_trusted_github_url,
        build_windows_updater_script,
        select_update_asset,
    )

    parsed = parse_release_payload(
        {
            "tag_name": "v0.4.0",
            "html_url": "https://github.com/example/girgir/releases/tag/v0.4.0",
            "body": "Notes",
            "assets": [
                {
                    "name": "Girgir-Setup.exe",
                    "browser_download_url": "https://github.com/example/girgir/releases/download/v0.4.0/Girgir-Setup.exe",
                    "size": 1000,
                },
                {
                    "name": "Girgir-v0.4.0-Windows-Portable.zip",
                    "browser_download_url": "https://github.com/example/girgir/releases/download/v0.4.0/Girgir-v0.4.0-Windows-Portable.zip",
                    "size": 900,
                },
            ],
        },
        current_version="0.3.2",
    )
    assert parsed["setup_url"].endswith("Girgir-Setup.exe")
    assert parsed["portable_zip_url"].endswith("Girgir-v0.4.0-Windows-Portable.zip")

    inno_dir = tmp_path / "inno"
    inno_dir.mkdir()
    (inno_dir / "unins000.exe").write_bytes(b"MZ")
    assert select_update_asset(parsed, app_dir=inno_dir)[0] == "installer"

    portable_dir = tmp_path / "portable"
    portable_dir.mkdir()
    assert select_update_asset(parsed, app_dir=portable_dir)[0] == "portable_zip"

    assert _is_trusted_github_url("https://github.com/owner/repo/releases/download/v1/a.exe") is True
    assert _is_trusted_github_url("https://objects.githubusercontent.com/some/path") is True
    assert _is_trusted_github_url("http://github.com/owner/repo/releases/download/v1/a.exe") is False
    assert _is_trusted_github_url("https://evil.example.com/Girgir-Setup.exe") is False

    tricky_app_dir = Path(r"C:\Users\Hakkı O'Neil\AppData\Local\Programs\Girgir")
    inst_script = build_windows_updater_script(
        parent_pid=4321,
        app_dir=tricky_app_dir,
        artifact_path=tmp_path / "Girgir-Setup-0.4.0.exe",
        kind="installer",
        log_path=tmp_path / "girgir.log",
    )
    assert "Hakkı O''Neil" in inst_script
    assert "/VERYSILENT" in inst_script
    assert '"/DIR=""$AppDir"""' in inst_script
    assert '"/LOG=""$InnoLog"""' in inst_script

    zip_script = build_windows_updater_script(
        parent_pid=4321,
        app_dir=tricky_app_dir,
        artifact_path=tmp_path / "Girgir-v0.4.0-Portable.zip",
        kind="portable_zip",
        log_path=tmp_path / "girgir.log",
    )
    assert "Expand-Archive" in zip_script
    assert "Copy-Item" in zip_script


def test_update_install_endpoints_unfrozen_guard():
    client = TestClient(create_app())

    r_status = client.get("/api/update/status")
    assert r_status.status_code == 200
    assert r_status.json()["state"] == "idle"

    r_install = client.post("/api/update/install")
    assert r_install.status_code == 400


def test_ort_utils_directml_options_and_cpu_fallback(monkeypatch):
    import sys
    import types

    from backscatter_cleaner import ort_utils

    # Case 1: DmlExecutionProvider present + hardware DXGI GPU -> disables mem_pattern & uses ORT_SEQUENTIAL
    created_calls: list[dict] = []

    class FakeSessionOptions:
        def __init__(self):
            self.graph_optimization_level = None
            self.enable_mem_pattern = True
            self.enable_cpu_mem_arena = True
            self.execution_mode = "PARALLEL"
            self.inter_op_num_threads = 0
            self.intra_op_num_threads = 0

    class FakeSession:
        def __init__(self, model_path, sess_options=None, providers=None):
            created_calls.append({"path": model_path, "opts": sess_options, "providers": providers})
            self._prov = [providers[0][0] if isinstance(providers[0], tuple) else providers[0]]

        def get_providers(self):
            return self._prov

    fake_ort = types.ModuleType("onnxruntime")
    fake_ort.SessionOptions = FakeSessionOptions
    fake_ort.GraphOptimizationLevel = types.SimpleNamespace(ORT_ENABLE_ALL="ALL")
    fake_ort.ExecutionMode = types.SimpleNamespace(ORT_SEQUENTIAL="SEQ")
    fake_ort.get_available_providers = lambda: ["DmlExecutionProvider", "CPUExecutionProvider"]
    fake_ort.InferenceSession = FakeSession

    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)
    monkeypatch.delenv("GIRGIR_FORCE_CPU", raising=False)
    monkeypatch.delenv("BACKSCATTER_FORCE_CPU", raising=False)
    monkeypatch.setattr(ort_utils, "_find_windows_dml_device", lambda: (0, "Test GPU"))

    _, prov, dev = ort_utils.create_ort_session("dummy.onnx")
    assert prov == "DmlExecutionProvider"
    assert dev == "Test GPU"
    assert created_calls[-1]["opts"].enable_mem_pattern is False
    assert created_calls[-1]["opts"].execution_mode == "SEQ"
    assert created_calls[-1]["providers"][0] == ("DmlExecutionProvider", {"device_id": 0})

    # Case 2: No hardware DXGI adapter (e.g. CI VM with Microsoft Basic Render Driver) -> skips DirectML
    monkeypatch.setattr(ort_utils, "_find_windows_dml_device", lambda: None)
    info = ort_utils.get_ort_acceleration_info()
    assert info["provider"] == "CPUExecutionProvider"
    assert info["gpu_active"] is False

    # Case 3: GPU InferenceSession init raises -> falls back cleanly to CPUExecutionProvider
    monkeypatch.setattr(ort_utils, "_find_windows_dml_device", lambda: (0, "Broken GPU"))

    class FailingGpuSession:
        def __init__(self, model_path, sess_options=None, providers=None):
            first = providers[0][0] if isinstance(providers[0], tuple) else providers[0]
            if first == "DmlExecutionProvider":
                raise RuntimeError("DirectML init failed")
            self._prov = ["CPUExecutionProvider"]

        def get_providers(self):
            return self._prov

    fake_ort.InferenceSession = FailingGpuSession
    _, prov_fb, dev_fb = ort_utils.create_ort_session("dummy.onnx")
    assert prov_fb == "CPUExecutionProvider"
    assert dev_fb == "CPU"

    # Case 4: DXGI adapter selection skips software & < 2 GiB integrated GPUs unless opted in
    igpu_only = [
        (0, "Intel(R) Iris(R) Xe Graphics", 128 * 1024 * 1024, 0),
        (1, "Microsoft Basic Render Driver", 0, 2),
    ]
    assert ort_utils._select_dml_adapter(igpu_only, allow_igpu=False) is None
    assert ort_utils._select_dml_adapter(igpu_only, allow_igpu=True) == (0, "Intel(R) Iris(R) Xe Graphics")

    with_discrete = igpu_only + [(2, "NVIDIA GeForce RTX 4060", 8 * 1024 * 1024 * 1024, 0)]
    assert ort_utils._select_dml_adapter(with_discrete, allow_igpu=False) == (2, "NVIDIA GeForce RTX 4060")


def test_negative_eyedropper_api_and_exclusion():
    _, dirty, _ = _make_synthetic_underwater_scene(384, 480)
    h, w = dirty.shape[:2]
    # Add a distinct warm bright false-positive dot on the right side
    cv2.circle(dirty, (400, 180), 6, (0.92, 0.85, 0.55), -1)

    img8 = np.round(dirty * 255.0).astype(np.uint8)
    ok, png_buf = cv2.imencode(".png", cv2.cvtColor(img8, cv2.COLOR_RGB2BGR))
    assert ok

    client = TestClient(create_app())
    sid = client.post(
        "/api/upload",
        files={"file": ("reef_neg.png", io.BytesIO(png_buf.tobytes()), "image/png")},
        data={"detector": "classical"},
    ).json()["session_id"]

    # Sample a positive backscatter spot near (220, 95)
    r_pos = client.post(f"/api/session/{sid}/sample", json={"nx": 220 / (w - 1), "ny": 95 / (h - 1)})
    assert r_pos.status_code == 200
    assert len(r_pos.json()["samples"]) == 1
    assert r_pos.json()["negative_samples"] == []

    # High tolerance grabs the warm dot too unless excluded
    r_mask_before = client.post(
        f"/api/session/{sid}/mask",
        json={"use_eyedropper": True, "eyedropper_tolerance": 0.85, "halo_px": 2},
    )
    assert r_mask_before.status_code == 200
    spots_before = int(r_mask_before.headers["x-spot-count"])

    # Shift+Click negative sample on the unwanted dot at (400, 180)
    r_neg = client.post(
        f"/api/session/{sid}/sample",
        json={"nx": 400 / (w - 1), "ny": 180 / (h - 1), "negative": True, "snap_radius_px": 0},
    )
    assert r_neg.status_code == 200
    neg_data = r_neg.json()
    assert neg_data["sample"]["negative"] is True
    assert len(neg_data["samples"]) == 1
    assert len(neg_data["negative_samples"]) == 1
    neg_id = neg_data["sample"]["id"]

    # Mask after negative exclusion must drop the excluded pixel completely
    r_mask_after = client.post(
        f"/api/session/{sid}/mask",
        json={"use_eyedropper": True, "eyedropper_tolerance": 0.85, "halo_px": 2},
    )
    assert r_mask_after.status_code == 200
    with Image.open(io.BytesIO(r_mask_after.content)) as im:
        alpha = np.asarray(im.convert("RGBA"))[:, :, 3]
        assert int(alpha[180, 400]) == 0
    assert int(r_mask_after.headers["x-spot-count"]) <= spots_before

    # Deleting negative sample by id removes only it
    r_del = client.delete(f"/api/session/{sid}/samples/{neg_id}")
    assert r_del.status_code == 200
    assert len(r_del.json()["samples"]) == 1
    assert r_del.json()["negative_samples"] == []

    # Re-add negative then clear all
    client.post(
        f"/api/session/{sid}/sample",
        json={"nx": 400 / (w - 1), "ny": 180 / (h - 1), "negative": True},
    )
    r_clr = client.post(f"/api/session/{sid}/samples/clear")
    assert r_clr.status_code == 200
    assert r_clr.json()["samples"] == []
    assert r_clr.json()["negative_samples"] == []


def test_post_clean_restore_touchup_and_undo_redo_api():
    _, dirty, _ = _make_synthetic_underwater_scene(384, 480)
    h, w = dirty.shape[:2]
    img8 = np.round(dirty * 255.0).astype(np.uint8)
    ok, png_buf = cv2.imencode(".png", cv2.cvtColor(img8, cv2.COLOR_RGB2BGR))
    assert ok

    client = TestClient(create_app())
    sid = client.post(
        "/api/upload",
        files={"file": ("retouch.png", io.BytesIO(png_buf.tobytes()), "image/png")},
        data={"detector": "classical"},
    ).json()["session_id"]

    # Heal initially using fast Telea
    r_heal = client.post(
        f"/api/session/{sid}/heal",
        json={"sensitivity": 0.55, "halo_px": 3, "method": "telea"},
    )
    assert r_heal.status_code == 200
    assert r_heal.json()["can_undo"] is False
    assert r_heal.json()["can_redo"] is False

    # Export cleaned PNG helper to inspect exact pixel values
    def _export_rgb() -> np.ndarray:
        r = client.get(f"/api/session/{sid}/export?fmt=png")
        assert r.status_code == 200
        with Image.open(io.BytesIO(r.content)) as im:
            return np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0

    healed_initial = _export_rgb()
    orig_rgb = img8.astype(np.float32) / 255.0

    # Confirm spot at (220, 95) was noticeably changed by initial heal
    diff_healed = float(np.mean(np.abs(healed_initial[90:101, 215:226] - orig_rgb[90:101, 215:226])))
    assert diff_healed > 0.05

    # Restore original pixels right over (220, 95)
    r_rest = client.post(
        f"/api/session/{sid}/restore-stroke",
        json={"points": [[220 / (w - 1), 95 / (h - 1)]], "radius_norm": 0.035},
    )
    assert r_rest.status_code == 200
    assert r_rest.json()["can_undo"] is True
    assert r_rest.json()["can_redo"] is False

    after_restore = _export_rgb()
    diff_restored = float(np.mean(np.abs(after_restore[92:99, 217:224] - orig_rgb[92:99, 217:224])))
    assert diff_restored < 0.02

    # Instant Touch-Up heals that restored speck back in place
    r_touch = client.post(
        f"/api/session/{sid}/touchup-stroke",
        json={
            "points": [[220 / (w - 1), 95 / (h - 1)]],
            "radius_norm": 0.03,
            "method": "telea",
            "grain_match": 0.5,
        },
    )
    assert r_touch.status_code == 200
    assert r_touch.json()["can_undo"] is True
    assert r_touch.json()["telea_patches"] >= 1
    after_touchup = _export_rgb()
    diff_touched = float(np.mean(np.abs(after_touchup[92:99, 217:224] - orig_rgb[92:99, 217:224])))
    assert diff_touched > 0.05

    # Post-Undo reverts touch-up back to restored original pixels
    r_undo = client.post(f"/api/session/{sid}/post-undo")
    assert r_undo.status_code == 200
    assert r_undo.json()["changed"] is True
    assert r_undo.json()["can_redo"] is True
    after_undo = _export_rgb()
    assert float(np.mean(np.abs(after_undo[92:99, 217:224] - after_restore[92:99, 217:224]))) < 0.005

    # Post-Redo re-applies touch-up
    r_redo = client.post(f"/api/session/{sid}/post-redo")
    assert r_redo.status_code == 200
    assert r_redo.json()["changed"] is True
    assert r_redo.json()["can_redo"] is False
    after_redo = _export_rgb()
    assert float(np.mean(np.abs(after_redo[92:99, 217:224] - after_touchup[92:99, 217:224]))) < 0.005

    # Revert clears post-clean stacks cleanly
    assert client.post(f"/api/session/{sid}/revert").status_code == 200
    r_undo_after_rev = client.post(f"/api/session/{sid}/post-undo")
    assert r_undo_after_rev.status_code == 200
    assert r_undo_after_rev.json()["changed"] is False


def test_native_open_save_local_and_startup_file_api(tmp_path: Path):
    from backscatter_cleaner.launcher import _extract_startup_image_arg

    _, dirty, _ = _make_synthetic_underwater_scene(256, 320)
    fake_icc = b"TEST_ICC_PROFILE_LOCAL_16BIT"
    in_tif = tmp_path / "dive_src.tif"
    save_image(ImageData(rgb=dirty, bit_depth=16, source_format="TIFF", icc_profile=fake_icc), in_tif, preserve_exiftool=False)

    # CLI Open-With arg extractor skips flags and non-image paths
    assert _extract_startup_image_arg(["Girgir.exe", "--debug", str(tmp_path / "missing.tif"), str(in_tif)]) == in_tif.resolve()
    assert _extract_startup_image_arg(["Girgir.exe", "--debug"]) is None

    client = TestClient(create_app(initial_file=in_tif))

    # One-shot startup file endpoint
    r_start1 = client.get("/api/startup-file")
    assert r_start1.status_code == 200
    assert Path(r_start1.json()["path"]) == in_tif.resolve()
    assert client.get("/api/startup-file").json()["path"] == ""

    # Status exposes acceleration & native flag fields
    r_st = client.get("/api/status")
    assert r_st.status_code == 200
    assert "ort_provider" in r_st.json()
    assert "gpu_active" in r_st.json()
    assert "native_desktop" in r_st.json()

    # Open 16-bit TIFF directly from disk
    r_open = client.post("/api/open-local", json={"path": str(in_tif), "detector": "classical"})
    assert r_open.status_code == 200
    open_data = r_open.json()
    sid = open_data["session_id"]
    assert open_data["bit_depth"] == 16
    assert Path(open_data["source_path"]) == in_tif
    assert Path(open_data["source_dir"]) == tmp_path

    # Heal & save directly to disk preserving 16-bit depth and ICC
    r_heal = client.post(f"/api/session/{sid}/heal", json={"sensitivity": 0.55, "method": "telea"})
    assert r_heal.status_code == 200

    out_tif = tmp_path / "dive_src_cleaned.tif"
    r_save = client.post(f"/api/session/{sid}/save-local", json={"path": str(out_tif), "fmt": "original"})
    assert r_save.status_code == 200
    assert out_tif.exists()
    reloaded = load_image(out_tif)
    assert reloaded.bit_depth == 16
    assert reloaded.icc_profile == fake_icc

    # Save binary mask PNG directly to disk
    out_mask = tmp_path / "dive_src_mask.png"
    r_mask_save = client.post(f"/api/session/{sid}/save-mask-local", json={"path": str(out_mask), "sensitivity": 0.55})
    assert r_mask_save.status_code == 200
    assert out_mask.exists()


def test_native_bridge_dialog_filters_and_return_normalization(monkeypatch):
    import sys
    import types

    from webview.util import parse_file_type

    from backscatter_cleaner import launcher

    # Every file filter string MUST satisfy pywebview WinForms parse_file_type regex
    for f in launcher._OPEN_FILE_TYPES:
        parse_file_type(f)
    for f in launcher._SAVE_MASK_FILE_TYPES:
        parse_file_type(f)
    for filters in launcher._SAVE_FILE_TYPES_BY_FMT.values():
        for f in filters:
            parse_file_type(f)

    assert launcher._normalize_dialog_result(None) is None
    assert launcher._normalize_dialog_result(()) is None
    assert launcher._normalize_dialog_result(("C:\\a.tif",)) == "C:\\a.tif"
    assert launcher._normalize_dialog_result("C:\\b.png") == "C:\\b.png"

    class FakeWin:
        def __init__(self, ret, native=None):
            self.ret = ret
            self.calls = []
            self.native = native

        def create_file_dialog(self, **kwargs):
            self.calls.append(kwargs)
            return self.ret

    bridge = launcher.NativeDesktopBridge()
    fw = FakeWin((r"C:\Photos\DSC01234.tif",))
    bridge.bind_window(fw)
    assert bridge.is_native() is True
    assert bridge.pick_open_photo() == r"C:\Photos\DSC01234.tif"
    assert bridge.pick_save_photo(default_filename="DSC01234_cleaned.tif", fmt="tiff16") == r"C:\Photos\DSC01234.tif"
    assert len(fw.calls) == 2

    # Exercise WinForms STA InvokeRequired=True path: delegate must return None
    # so Func[Type] never attempts to marshal a Python tuple to System.Type.
    delegate_returns = []

    class FakeNative:
        InvokeRequired = True

        def Invoke(self, delegate):
            ret = delegate()
            delegate_returns.append(ret)
            return ret

    class _FakeFunc:
        def __class_getitem__(cls, _item):
            return lambda fn: fn

    fake_system = types.ModuleType("System")
    fake_system.Func = _FakeFunc
    fake_system.Type = object

    monkeypatch.setattr(launcher.sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "System", fake_system)

    fw_sta = FakeWin((r"C:\Photos\STA_TEST.tif",), native=FakeNative())
    bridge.bind_window(fw_sta)
    assert bridge.pick_open_photo() == r"C:\Photos\STA_TEST.tif"
    assert delegate_returns == [None]


def test_windows_updater_launch_flags_and_script_execution(tmp_path: Path, monkeypatch):
    import subprocess
    import sys

    from backscatter_cleaner import updater

    flags = updater._windows_updater_creationflags()
    if sys.platform == "win32":
        assert flags & subprocess.CREATE_NO_WINDOW
        assert flags & subprocess.CREATE_NEW_PROCESS_GROUP
        # CREATE_NO_WINDOW | DETACHED_PROCESS causes powershell.exe to exit 0 silently without running.
        assert not (flags & subprocess.DETACHED_PROCESS)
    else:
        assert flags == 0

    captured: dict = {}

    def _fake_popen(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return None

    monkeypatch.setattr(updater, "get_data_root", lambda: tmp_path)
    monkeypatch.setattr(updater.subprocess, "Popen", _fake_popen)
    updater.launch_windows_self_update(
        artifact_path=tmp_path / "Girgir-Setup-0.4.1.exe",
        kind="installer",
        app_dir=tmp_path / "app",
    )
    assert captured["kwargs"]["stdin"] is subprocess.DEVNULL
    assert captured["kwargs"]["stdout"] is subprocess.DEVNULL
    assert captured["kwargs"]["stderr"] is subprocess.DEVNULL
    assert captured["kwargs"]["close_fds"] is True
    assert captured["kwargs"]["creationflags"] == flags

    if sys.platform == "win32":
        monkeypatch.undo()
        marker = tmp_path / "ps_ran.txt"
        script = tmp_path / "check_ps.ps1"
        script.write_text(f"Set-Content -LiteralPath '{marker}' -Value 'OK' -Encoding UTF8\n", encoding="utf-8-sig")
        proc = subprocess.Popen(
            [
                updater._resolve_windows_powershell(),
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=flags,
        )
        assert proc.wait(timeout=15) == 0
        assert marker.exists()
        assert "OK" in marker.read_text(encoding="utf-8-sig")


def test_static_assets_prevent_stale_webview_cache():
    from backscatter_cleaner import __version__

    client = TestClient(create_app())

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "no-store" in r_home.headers.get("cache-control", "")
    assert f"/static/style.css?v={__version__}" in r_home.text
    assert f"/static/i18n.js?v={__version__}" in r_home.text
    assert f"/static/app.js?v={__version__}" in r_home.text

    for asset in ("/static/app.js", "/static/i18n.js", "/static/style.css"):
        r_asset = client.get(asset)
        assert r_asset.status_code == 200
        assert "no-store" in r_asset.headers.get("cache-control", "")


def test_atomic_save_inplace_and_tiff_metadata_preservation(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BACKSCATTER_DATA_DIR", str(tmp_path / "data"))
    _, dirty, _ = _make_synthetic_underwater_scene(256, 320)
    fake_icc = b"TEST_ICC_PROFILE_ROUNDTRIP"
    fake_xmp = b'<?xpacket begin=""?><x:xmpmeta>GIRGIR_TEST_XMP</x:xmpmeta>'
    fake_iptc = b"\x1c\x02\x50\x00\x06Girgir"
    in_tif = tmp_path / "dive_001-Edit.tif"

    arr16 = np.round(np.clip(dirty, 0.0, 1.0) * 65535.0).astype(np.uint16)
    tifffile.imwrite(
        in_tif,
        arr16,
        photometric="rgb",
        compression="deflate",
        extratags=[
            (34675, "B", len(fake_icc), fake_icc, False),
            (700, "B", len(fake_xmp), fake_xmp, False),
            (33723, "B", len(fake_iptc), fake_iptc, False),
            (315, "s", 0, "Test Photographer", False),
        ],
    )
    client = TestClient(create_app(initial_file=in_tif))

    r_start = client.get("/api/startup-file")
    assert r_start.status_code == 200
    assert r_start.json()["launched_from_arg"] is True
    assert Path(r_start.json()["path"]) == in_tif.resolve()
    r_start2 = client.get("/api/startup-file")
    assert r_start2.json()["launched_from_arg"] is False
    assert r_start2.json()["path"] == ""

    r_open = client.post("/api/open-local", json={"path": str(in_tif), "detector": "classical"})
    assert r_open.status_code == 200
    sid = r_open.json()["session_id"]

    # Heal and overwrite atomically in-place
    assert client.post(f"/api/session/{sid}/heal", json={"sensitivity": 0.55, "method": "telea"}).status_code == 200
    r_inplace = client.post(f"/api/session/{sid}/save-inplace")
    assert r_inplace.status_code == 200
    assert r_inplace.json()["status"] == "saved_inplace"
    assert Path(r_inplace.json()["path"]) == in_tif.resolve()
    # Temp sibling file must be cleaned up
    assert not in_tif.with_name(f".{in_tif.name}.girgir.tmp").exists()

    # Verify 16-bit depth, ICC, XMP, IPTC, Artist tag preserved & pixels modified
    reloaded = load_image(in_tif)
    assert reloaded.bit_depth == 16
    assert reloaded.icc_profile == fake_icc
    assert reloaded.tiff_xmp == fake_xmp
    assert reloaded.tiff_iptc == fake_iptc
    assert reloaded.tiff_tags is not None and reloaded.tiff_tags.get(315) == "Test Photographer"
    assert float(np.max(np.abs(reloaded.rgb - dirty))) > 0.05

    # Uploaded (non-local) sessions must reject save-inplace with 400
    img8 = np.round(dirty * 255.0).astype(np.uint8)
    ok, png_buf = cv2.imencode(".png", cv2.cvtColor(img8, cv2.COLOR_RGB2BGR))
    assert ok
    up_sid = client.post(
        "/api/upload",
        files={"file": ("uploaded.png", io.BytesIO(png_buf.tobytes()), "image/png")},
        data={"detector": "classical"},
    ).json()["session_id"]
    assert client.post(f"/api/session/{up_sid}/heal", json={"method": "telea"}).status_code == 200
    assert client.post(f"/api/session/{up_sid}/save-inplace").status_code == 400


def test_recent_files_persistence_pruning_and_clear(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BACKSCATTER_DATA_DIR", str(tmp_path / "appdata"))
    _, dirty, _ = _make_synthetic_underwater_scene(160, 200)
    p1 = tmp_path / "shot1.png"
    p2 = tmp_path / "shot2.png"
    save_image(ImageData(rgb=dirty, bit_depth=8, source_format="PNG"), p1, preserve_exiftool=False)
    save_image(ImageData(rgb=dirty, bit_depth=8, source_format="PNG"), p2, preserve_exiftool=False)

    client = TestClient(create_app())
    assert client.get("/api/recent-files").json()["items"] == []

    assert client.post("/api/open-local", json={"path": str(p1), "detector": "classical"}).status_code == 200
    assert client.post("/api/open-local", json={"path": str(p2), "detector": "classical"}).status_code == 200

    items = client.get("/api/recent-files").json()["items"]
    assert len(items) == 2
    assert Path(items[0]["path"]) == p2.resolve()
    assert Path(items[1]["path"]) == p1.resolve()
    assert items[0]["thumb_b64"].startswith("data:image/jpeg;base64,")

    # Deleting a file on disk prunes it automatically
    p1.unlink()
    items_after = client.get("/api/recent-files").json()["items"]
    assert len(items_after) == 1
    assert Path(items_after[0]["path"]) == p2.resolve()

    # Clear empties list
    assert client.post("/api/recent-files/clear").json()["items"] == []
    assert client.get("/api/recent-files").json()["items"] == []


def test_restore_and_touchup_brush_hardness_falloff():
    # Create a uniform dark image, paint a bright white square to simulate healed vs orig difference
    h, w = 240, 240
    orig = np.full((h, w, 3), 0.9, dtype=np.float32)
    img8 = np.round(orig * 255.0).astype(np.uint8)
    ok, png_buf = cv2.imencode(".png", cv2.cvtColor(img8, cv2.COLOR_RGB2BGR))
    assert ok

    client = TestClient(create_app())
    def _setup_session():
        sid = client.post(
            "/api/upload",
            files={"file": ("hard.png", io.BytesIO(png_buf.tobytes()), "image/png")},
            data={"detector": "classical"},
        ).json()["session_id"]
        # Heal dummy spot so cleaned_rgb exists, then paint dark canvas via revert-free access
        assert client.post(f"/api/session/{sid}/heal", json={"method": "telea"}).status_code == 200
        return sid

    from backscatter_cleaner.server import _build_restore_alpha
    mask = np.zeros((101, 101), dtype=np.uint8)
    cv2.circle(mask, (50, 50), 30, 255, -1)

    alpha_hard = _build_restore_alpha(mask, 30, hardness=1.0, feather_ratio=0.25)
    alpha_soft = _build_restore_alpha(mask, 30, hardness=0.0, feather_ratio=0.25)
    # Center is 1.0 in both
    assert float(alpha_hard[50, 50]) == pytest.approx(1.0, abs=1e-3)
    assert float(alpha_soft[50, 50]) == pytest.approx(1.0, abs=1e-3)
    # Halfway out (r=15): hard is still 1.0, soft has smoothly feathered below 0.65
    assert float(alpha_hard[50, 65]) > 0.99
    assert 0.25 < float(alpha_soft[50, 65]) < 0.75
    # Strictly zero outside cursor radius (r=32) — zero bleed!
    assert float(alpha_hard[50, 82]) == 0.0
    assert float(alpha_soft[50, 82]) == 0.0

    # End-to-end API accepts hardness on both restore-stroke and touchup-stroke
    sid = _setup_session()
    r1 = client.post(
        f"/api/session/{sid}/restore-stroke",
        json={"points": [[0.5, 0.5]], "radius_norm": 0.1, "hardness": 0.0},
    )
    assert r1.status_code == 200
    r2 = client.post(
        f"/api/session/{sid}/touchup-stroke",
        json={"points": [[0.5, 0.5]], "radius_norm": 0.08, "method": "telea", "hardness": 1.0},
    )
    assert r2.status_code == 200


def test_turtle_scene_dense_silt_preserves_secondary_dark_diver():
    """Regression test for the Turtle Test (dense silt + secondary dark diver + bright tank + waves)."""
    h, w = 480, 640
    rng = np.random.default_rng(77)

    # Teal underwater gradient + sandy bottom
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    r = 0.04 + 0.05 * (1.0 - yy) + 0.0 * xx
    g = 0.24 + 0.14 * (1.0 - yy) + 0.0 * xx
    b = 0.30 + 0.12 * (1.0 - yy) + 0.0 * xx
    clean = np.stack([r, g, b], axis=-1).astype(np.float32)
    clean[310:, :, :] = np.array([0.62, 0.60, 0.52], dtype=np.float32)
    clean[310:, :, :] += rng.normal(0.0, 0.02, size=(h - 310, w, 3)).astype(np.float32)
    clean = np.clip(clean, 0.0, 1.0)

    # Top water-surface bright horizontal wave bands (y < 25)
    for wx0, wx1, wy in ((60, 200, 8), (280, 440, 10), (490, 610, 6)):
        cv2.ellipse(clean, ((wx0 + wx1) // 2, wy), ((wx1 - wx0) // 2, 7), 0, 0, 360, (0.42, 0.62, 0.66), -1)

    # Prominent bright foreground subject (turtle stand-in at bottom-center-left)
    cv2.ellipse(clean, (260, 300), (75, 42), 0, 0, 360, (0.76, 0.72, 0.50), -1)

    # Secondary dark scuba diver silhouette in mid-water + attached bright white tank cylinder
    diver_body_mask = np.zeros((h, w), dtype=bool)
    body_u8 = np.zeros((h, w), dtype=np.uint8)
    cv2.ellipse(body_u8, (445, 165), (56, 26), -10, 0, 360, 255, -1)
    cv2.circle(body_u8, (498, 148), 16, 255, -1)
    diver_body_mask = body_u8 > 0
    clean[diver_body_mask] = np.array([0.03, 0.06, 0.08], dtype=np.float32)

    tank_u8 = np.zeros((h, w), dtype=np.uint8)
    cv2.ellipse(tank_u8, (392, 152), (11, 22), -15, 0, 360, 255, -1)
    tank_mask = tank_u8 > 0
    clean[tank_mask] = np.array([0.52, 0.60, 0.62], dtype=np.float32)

    # Inject dense fine pinpoint silt across water and in front of the diver
    dirty = clean.copy()
    for _ in range(1400):
        px = int(rng.integers(4, w - 4))
        py = int(rng.integers(32, 290))
        rad = int(rng.choice([1, 1, 1, 2]))
        inten = float(rng.uniform(0.06, 0.18))
        cv2.circle(dirty, (px, py), rad, (inten, inten, inten), -1)
    # Two clear silt specks for eyedropper sampling (away from diver & waves)
    s1_x, s1_y = 90, 220
    s2_x, s2_y = 220, 120
    cv2.circle(dirty, (s1_x, s1_y), 2, (0.30, 0.46, 0.49), -1)
    cv2.circle(dirty, (s2_x, s2_y), 1, (0.20, 0.38, 0.42), -1)
    dirty = np.clip(dirty, 0.0, 1.0)

    # 1. Auto detector + mask: tank & top waves suppressed, coverage bounded
    det_res = ClassicalBackscatterDetector().detect(dirty)
    auto_mask, auto_stats = build_mask(det_res.prob_map, det_res.bg_luma, MaskParams(sensitivity=0.55, halo_px=3))
    tank_cov = float(np.mean(auto_mask[tank_mask] > 127))
    wave_cov = float(np.mean(auto_mask[:25, :] > 127))
    assert tank_cov < 0.25, f"Diver tank over-masked by Auto mode: {tank_cov:.2f}"
    assert wave_cov < 0.20, f"Surface waves over-masked by Auto mode: {wave_cov:.2f}"
    assert auto_stats.coverage_pct < 18.0, f"Auto mask bloated: {auto_stats.coverage_pct:.2f}%"

    # 2. Eyedropper mode: sampling two faint silt specks must NOT flood into a solid wall
    s1 = extract_spot_sample(dirty, s1_x / (w - 1), s1_y / (h - 1), "s1", local_sigma_map=det_res.local_sigma)
    s2 = extract_spot_sample(dirty, s2_x / (w - 1), s2_y / (h - 1), "s2", local_sigma_map=det_res.local_sigma)
    eye_mask, eye_stats = match_similar_spots(
        dirty, [s1, s2], tolerance=0.45, halo_px=3, roundness=0.25, local_sigma_work=det_res.local_sigma
    )
    diver_eye_cov = float(np.mean(eye_mask[diver_body_mask] > 127)) * 100.0
    max_inscribed_r = float(cv2.distanceTransform((eye_mask > 127).astype(np.uint8), cv2.DIST_L2, 5).max())
    assert eye_stats.coverage_pct < 22.0, f"Eyedropper flooded scene: {eye_stats.coverage_pct:.2f}%"
    assert diver_eye_cov < 35.0, f"Eyedropper over-covered diver: {diver_eye_cov:.2f}%"
    assert max_inscribed_r < 12.0, f"Eyedropper merged specks into thick blob: r={max_inscribed_r:.1f}"

    # 3. Hybrid healer: thin dense-speck web routes to Telea (NOT LaMa) and preserves diver silhouette
    web_mask = np.zeros((h, w), dtype=np.uint8)
    for y_row in range(80, 210, 12):
        cv2.line(web_mask, (100, y_row), (240, y_row), 255, thickness=3)
    for x_col in range(100, 241, 24):
        cv2.line(web_mask, (x_col, 80), (x_col, 200), 255, thickness=3)

    healer = BackscatterHealer()
    _, web_stats = healer.heal(
        dirty,
        web_mask,
        params=HealParams(method="hybrid" if is_lama_available() else "telea"),
        local_sigma=det_res.local_sigma,
    )
    assert web_stats.telea_patches >= 1
    assert web_stats.lama_patches == 0, "Thin large-bbox speck web must route to Telea, not LaMa"

    healed_diver, _ = healer.heal(
        dirty,
        eye_mask,
        params=HealParams(method="hybrid" if is_lama_available() else "telea"),
        local_sigma=det_res.local_sigma,
    )
    clean_diver_px = diver_body_mask & (eye_mask == 0)
    diver_mae = float(np.mean(np.abs(healed_diver[clean_diver_px] - dirty[clean_diver_px])))
    assert diver_mae < 0.04, f"Diver silhouette damaged by healing: mae={diver_mae:.4f}"


def test_subject_protector_multi_subject_catches_secondary_object():
    """Verify guarded 2-pass SubjectProtector catches a secondary subject without flooding water."""
    from backscatter_cleaner.subject_protect import SubjectProtector

    sp = SubjectProtector()
    h, w = 320, 448
    water = np.full((h, w, 3), [0.05, 0.24, 0.30], dtype=np.float32)

    # Single-subject baseline must NOT hallucinate secondary regions
    single = water.copy()
    cv2.ellipse(single, (140, 235), (65, 38), 0, 0, 360, (0.90, 0.78, 0.52), -1)
    single_mask, single_cov = sp.predict_mask(single, threshold=0.5, dilate_px=2)
    assert single_mask[90, 330] == 0
    assert single_cov < 25.0

    # Two-subject scene: bright foreground object (bottom-left) + darker secondary object (upper-right)
    two_subj = single.copy()
    cv2.ellipse(two_subj, (330, 105), (48, 28), -8, 0, 360, (0.04, 0.07, 0.09), -1)
    cv2.ellipse(two_subj, (282, 92), (10, 18), -12, 0, 360, (0.58, 0.65, 0.68), -1)
    two_mask, two_cov = sp.predict_mask(two_subj, threshold=0.5, dilate_px=2)

    prim_cov = float(np.mean(two_mask[215:255, 110:170] > 127))
    sec_cov = float(np.mean(two_mask[88:124, 305:355] > 127))
    water_cov = float(np.mean(two_mask[20:140, 20:180] > 127))
    assert prim_cov > 0.50, f"Primary subject missed: {prim_cov:.2f}"
    assert sec_cov > 0.40, f"Secondary subject missed: {sec_cov:.2f}"
    assert water_cov < 0.05, f"Open water falsely protected: {water_cov:.2f}"
    assert two_cov < 35.0


def test_commit_second_pass_preserves_original_and_redetects():
    """Verify 2nd-pass iterative clean re-detects on cleaned output while preserving original."""
    _, dirty, _ = _make_synthetic_underwater_scene(384, 480)
    img8 = np.round(dirty * 255.0).astype(np.uint8)
    ok, png_buf = cv2.imencode(".png", cv2.cvtColor(img8, cv2.COLOR_RGB2BGR))
    assert ok

    client = TestClient(create_app())
    sid = client.post(
        "/api/upload",
        files={"file": ("pass_test.png", io.BytesIO(png_buf.tobytes()), "image/png")},
        data={"detector": "classical"},
    ).json()["session_id"]

    # Cannot commit 2nd pass before initial heal
    assert client.post(f"/api/session/{sid}/commit-pass?detector=classical").status_code == 400

    orig_bytes = client.get(f"/api/session/{sid}/original").content
    assert client.post(
        f"/api/session/{sid}/heal",
        json={"sensitivity": 0.55, "halo_px": 3, "method": "telea"},
    ).status_code == 200

    r_pass = client.post(f"/api/session/{sid}/commit-pass?detector=classical")
    assert r_pass.status_code == 200
    body = r_pass.json()
    assert body["pass_count"] == 2
    assert "/working" in body["working_url"]

    # Original image must remain byte-for-byte identical, working returns JPEG, cleaned is cleared
    assert client.get(f"/api/session/{sid}/original").content == orig_bytes
    r_work = client.get(f"/api/session/{sid}/working")
    assert r_work.status_code == 200
    assert r_work.headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/session/{sid}/cleaned").status_code == 404

    # 2nd heal succeeds cleanly on top of Pass 1
    r_heal2 = client.post(
        f"/api/session/{sid}/heal",
        json={"sensitivity": 0.65, "halo_px": 2, "method": "telea"},
    )
    assert r_heal2.status_code == 200


def test_protect_mask_invert_targets_subject_only():
    """Verify toggling/inverting protect_mask enables 2-pass water-then-subject cleaning."""
    h, w = 240, 320
    img = np.full((h, w, 3), [0.05, 0.22, 0.32], dtype=np.float32)
    # One backscatter spot inside the subject region and one out in open water
    cv2.circle(img, (80, 120), 6, (0.90, 0.92, 0.94), -1)   # water spot
    cv2.circle(img, (220, 120), 6, (0.90, 0.92, 0.94), -1)  # subject spot

    det = ClassicalBackscatterDetector().detect(img)
    subj_protect = np.zeros((h, w), dtype=np.uint8)
    subj_protect[60:180, 160:280] = 255  # covers the subject spot at (220, 120)
    inverted_protect = 255 - subj_protect

    healer = BackscatterHealer()
    params = MaskParams(sensitivity=0.55, halo_px=2)

    # 1. Normal protect: heals water spot only; subject stays bit-for-bit untouched
    mask_water, _ = build_mask(det.prob_map, det.bg_luma, params, protect_mask=subj_protect)
    healed_water, _ = healer.heal(img, mask_water, params=HealParams(method="telea"), protect_mask=subj_protect)
    assert float(np.max(np.abs(healed_water[subj_protect > 127] - img[subj_protect > 127]))) == 0.0
    assert float(np.mean(np.abs(healed_water[115:126, 75:86] - img[115:126, 75:86]))) > 0.20

    # 2. Inverted protect: locks open water bit-for-bit and cleans ONLY the subject spot
    mask_subj, _ = build_mask(det.prob_map, det.bg_luma, params, protect_mask=inverted_protect)
    healed_subj, _ = healer.heal(img, mask_subj, params=HealParams(method="telea"), protect_mask=inverted_protect)
    assert float(np.max(np.abs(healed_subj[inverted_protect > 127] - img[inverted_protect > 127]))) == 0.0
    assert float(np.mean(np.abs(healed_subj[115:126, 215:226] - img[115:126, 215:226]))) > 0.20

    # 3. Protect paused (None): cleans both water and subject spots
    mask_all, _ = build_mask(det.prob_map, det.bg_luma, params, protect_mask=None)
    healed_all, _ = healer.heal(img, mask_all, params=HealParams(method="telea"), protect_mask=None)
    assert float(np.mean(np.abs(healed_all[115:126, 75:86] - img[115:126, 75:86]))) > 0.20
    assert float(np.mean(np.abs(healed_all[115:126, 215:226] - img[115:126, 215:226]))) > 0.20


def test_auto_protect_async_job_endpoints():
    """Verify non-blocking /auto-protect/start, /status, and /result endpoints."""
    import time

    h, w = 320, 448
    scene = np.full((h, w, 3), [0.05, 0.24, 0.30], dtype=np.float32)
    cv2.ellipse(scene, (224, 165), (78, 48), 0, 0, 360, (0.90, 0.78, 0.52), -1)
    img8 = np.round(scene * 255.0).astype(np.uint8)
    ok, png_buf = cv2.imencode(".png", cv2.cvtColor(img8, cv2.COLOR_RGB2BGR))
    assert ok

    client = TestClient(create_app())
    sid = client.post(
        "/api/upload",
        files={"file": ("async_prot.png", io.BytesIO(png_buf.tobytes()), "image/png")},
        data={"detector": "classical"},
    ).json()["session_id"]

    # Result must return 404 before any job completes
    assert client.get(f"/api/session/{sid}/auto-protect/result").status_code == 404

    r_start = client.post(
        f"/api/session/{sid}/auto-protect/start",
        json={"threshold": 0.5, "dilate_px": 2},
    )
    assert r_start.status_code == 200
    assert r_start.json()["status"] in ("started", "running")

    # Poll until finished
    status_body = None
    for _ in range(150):
        r_st = client.get(f"/api/session/{sid}/auto-protect/status")
        assert r_st.status_code == 200
        status_body = r_st.json()
        if status_body["state"] in ("done", "error"):
            break
        time.sleep(0.1)

    assert status_body is not None and status_body["state"] == "done", f"Unexpected job state: {status_body}"
    assert status_body["result_url"] and "/auto-protect/result" in status_body["result_url"]
    assert status_body["coverage_pct"] > 5.0

    r_res = client.get(status_body["result_url"])
    assert r_res.status_code == 200
    assert r_res.headers["content-type"] == "image/png"
    assert float(r_res.headers["x-subject-coverage-pct"]) > 5.0
    assert float(r_res.headers["x-protect-ms"]) >= 0.0
    with Image.open(io.BytesIO(r_res.content)) as im:
        assert im.mode == "RGBA"
        assert im.size == (w, h)


def test_multipass_donation_buffers_iterations_and_clears_on_new_photo(monkeypatch):
    """Verify multi-pass cleaning buffers every pass mask + result and clears on new photo/revert."""
    import base64
    import backscatter_cleaner.server as srv_mod
    from backscatter_cleaner.donate import _encode_multipart

    h, w = 240, 320
    scene = np.full((h, w, 3), [0.05, 0.22, 0.32], dtype=np.float32)
    cv2.circle(scene, (80, 120), 6, (0.92, 0.94, 0.96), -1)   # spot 1 (left)
    cv2.circle(scene, (220, 120), 6, (0.92, 0.94, 0.96), -1)  # spot 2 (right)
    img8 = np.round(scene * 255.0).astype(np.uint8)
    ok, png_buf = cv2.imencode(".png", cv2.cvtColor(img8, cv2.COLOR_RGB2BGR))
    assert ok

    # Build owner EXIF to verify anonymous stripping on intermediate pass_01_after.jpg
    src_exif = Image.Exif()
    src_exif[ExifBase.Artist] = "Test Diver"
    src_exif[ExifBase.Make] = "Sony"
    jpg_buf = io.BytesIO()
    Image.fromarray(img8, mode="RGB").save(jpg_buf, format="JPEG", quality=95, exif=src_exif.tobytes())

    def _b64_mask(mask_arr: np.ndarray) -> str:
        ok_m, m_png = cv2.imencode(".png", mask_arr)
        assert ok_m
        return "data:image/png;base64," + base64.b64encode(m_png.tobytes()).decode("ascii")

    protect_right = np.zeros((h, w), dtype=np.uint8)
    protect_right[:, 160:] = 255
    protect_left = 255 - protect_right

    app = create_app()
    client = TestClient(app)
    sid1 = client.post(
        "/api/upload",
        files={"file": ("multi.jpg", io.BytesIO(jpg_buf.getvalue()), "image/jpeg")},
        data={"detector": "classical"},
    ).json()["session_id"]

    # Pass 1: protect right side, heal left spot only
    r_h1 = client.post(
        f"/api/session/{sid1}/heal",
        json={
            "sensitivity": 0.55,
            "halo_px": 2,
            "method": "telea",
            "protect_mask_b64": _b64_mask(protect_right),
        },
    )
    assert r_h1.status_code == 200

    # Commit Pass 1 -> enters Pass 2
    r_cp = client.post(f"/api/session/{sid1}/commit-pass?detector=classical")
    assert r_cp.status_code == 200
    assert r_cp.json()["pass_count"] == 2

    # Heal then revert Pass 2 to verify revert drops current_pass_iteration cleanly
    assert client.post(
        f"/api/session/{sid1}/heal",
        json={"sensitivity": 0.55, "halo_px": 2, "method": "telea", "protect_mask_b64": _b64_mask(protect_left)},
    ).status_code == 200
    assert client.post(f"/api/session/{sid1}/revert").status_code == 200

    # Heal Pass 2 for real: protect left side (clean water), heal right spot only
    r_h2 = client.post(
        f"/api/session/{sid1}/heal",
        json={
            "sensitivity": 0.55,
            "halo_px": 2,
            "method": "telea",
            "protect_mask_b64": _b64_mask(protect_left),
        },
    )
    assert r_h2.status_code == 200

    # Capture uploaded DonationBundle
    monkeypatch.setenv("BACKSCATTER_DONATE_URL", "https://collector.example/upload")
    captured = []
    monkeypatch.setattr(
        srv_mod,
        "upload_donation_bundle",
        lambda b, url: (captured.append(b) or {"status": "accepted"}),
    )

    r_don = client.post(
        f"/api/session/{sid1}/donate",
        json={
            "consent_accepted": True,
            "include_after": True,
            "anonymous": True,
            "mode": "upload",
        },
    )
    assert r_don.status_code == 200
    assert r_don.json()["pass_count"] == 2
    assert len(captured) == 1
    bundle = captured[0]

    assert bundle.meta["labels"]["pass_count"] == 2
    assert bundle.meta["labels"]["cumulative_mask"] is True
    assert len(bundle.meta["iterations"]) == 2
    assert set(bundle.extra_files.keys()) == {"pass_01_mask.png", "pass_01_after.jpg", "pass_02_mask.png"}

    # Verify per-pass masks isolate each side and cumulative mask.png is their union
    cum_m = cv2.imdecode(np.frombuffer(bundle.mask_png, np.uint8), cv2.IMREAD_GRAYSCALE)
    p1_m = cv2.imdecode(np.frombuffer(bundle.extra_files["pass_01_mask.png"][1], np.uint8), cv2.IMREAD_GRAYSCALE)
    p2_m = cv2.imdecode(np.frombuffer(bundle.extra_files["pass_02_mask.png"][1], np.uint8), cv2.IMREAD_GRAYSCALE)
    assert p1_m[120, 80] == 255 and p1_m[120, 220] == 0
    assert p2_m[120, 220] == 255 and p2_m[120, 80] == 0
    assert np.array_equal(cum_m, cv2.bitwise_or(p1_m, p2_m))

    # Anonymous mode MUST strip all EXIF from intermediate pass_01_after.jpg as well
    with Image.open(io.BytesIO(bundle.extra_files["pass_01_after.jpg"][1])) as im_p1:
        assert len(im_p1.getexif()) == 0
        assert "icc_profile" not in im_p1.info

    # Verify zip packaging and multipart encoder include extra per-pass files
    with zipfile.ZipFile(io.BytesIO(bundle.to_zip_bytes()), "r") as zf:
        znames = set(zf.namelist())
        assert {"before.jpg", "mask.png", "after.jpg", "meta.json", "pass_01_mask.png", "pass_01_after.jpg", "pass_02_mask.png"} <= znames

    mp_files = [
        ("before", "before.jpg", "image/jpeg", bundle.before_jpg),
        ("mask", "mask.png", "image/png", bundle.mask_png),
        ("after", "after.jpg", "image/jpeg", bundle.after_jpg),
    ] + [(Path(fn).stem, fn, ct, raw) for fn, (ct, raw) in bundle.extra_files.items()]
    payload, _ = _encode_multipart({"meta": json.dumps(bundle.meta)}, mp_files)
    for fn in (b"pass_01_mask.png", b"pass_01_after.jpg", b"pass_02_mask.png"):
        assert fn in payload

    # Opening a new photo MUST clear the previous photo's session and iteration buffer
    sid2 = client.post(
        "/api/upload",
        files={"file": ("next.png", io.BytesIO(png_buf.tobytes()), "image/png")},
        data={"detector": "classical"},
    ).json()["session_id"]
    assert sid2 != sid1
    assert client.get(f"/api/session/{sid1}/original").status_code == 404

    r_don2 = client.post(
        f"/api/session/{sid2}/donate",
        json={"consent_accepted": True, "anonymous": True, "mode": "upload"},
    )
    assert r_don2.status_code == 200
    assert r_don2.json()["pass_count"] == 1
    assert captured[1].meta["labels"]["pass_count"] == 1
    assert captured[1].extra_files == {}





