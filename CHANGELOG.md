# Changelog

All notable changes to **Gırgır** are documented here. Past source snapshots, installers (`Girgir-Setup.exe`), and versioned portable archives (`Girgir-v<ver>-Windows-Portable.zip`) are preserved on GitHub Releases.

## [0.3.3] - 2026-12-30

### Added
- **In-App Silent In-Place Self-Updater (Windows):** Added a 1-click **Update Now / Şimdi Güncelle** flow (`updater.py`, `server.py`, `launcher.py`, `web/index.html`, `web/app.js`, `web/i18n.js`) with `POST /api/update/install` and `GET /api/update/status`. Downloads trusted GitHub HTTPS release assets inside Gırgır with a live progress bar, validates file size and `MZ`/ZIP integrity, silently installs in-place over the existing install (`/VERYSILENT /DIR=...`) or overlays portable ZIP builds via a detached UTF-8 PowerShell helper, cleans up the temporary artifact, and automatically relaunches Gırgır while preserving AI models and user settings.

### Changed
- **Installer & Release Formatting:** Added `RestartApplications=no` to `packaging/GirgirInstaller.iss` to prevent Windows Restart Manager relaunch races during silent updates, and updated `.github/workflows/release.yml` to automatically set release title `Gırgır v<ver>` and render the bilingual Windows download header with change notes in every GitHub Release body.

### Tests
- Added 2 self-updater unit/API tests in `tests/test_pipeline.py` covering asset selection, URL allowlist validation, PowerShell Unicode/quote escaping, and unfrozen endpoint guards (26 tests total).

---

## [0.3.2] - 2026-12-30

### Changed & Fixed
- **In-App Modal Dialogs (No More `127.0.0.1:8765 says`):** Replaced all 5 native browser `alert()` / `confirm()` popups in `web/app.js` with a styled, darkroom-themed in-app modal (`#app-dialog-modal` in `web/index.html`, `web/style.css`, `web/i18n.js`) with localized TR/EN titles and buttons (`Tamam`/`OK`, `İptal`/`Cancel`, `Yine de Devam Et`/`Continue Anyway`), safe default focus, backdrop click, and `Escape` handling.
- **Per-Version Release Notes Text Files:** Added plain-text release notes under `release_notes/` (`Girgir-v<ver>-Changes.txt`) and updated `.github/workflows/release.yml` to attach the version's `.txt` notes file to every GitHub Release (and include `CHANGES.txt` in the portable ZIP).

---

## [0.3.1] - 2026-12-30

### Changed & Added
- **Native Desktop Window (`pywebview` + Windows WebView2):** Gırgır now opens in its own native desktop window instead of spawning an external Microsoft Edge process (`launcher.py`, `requirements.txt`, `pyproject.toml`, `packaging/Girgir.spec`), with Windows dark title bar, native window/taskbar icon, persistent `webview_profile` storage (`private_mode=False`), enabled downloads (`ALLOW_DOWNLOADS`), external links opened in the system browser (`OPEN_EXTERNAL_LINKS_IN_BROWSER`), and automatic fallback to browser mode (`--edge-app`, `--browser`, `--debug`).
- **Release Smoke-Test Verification:** Frozen Windows builds now verify `import webview` inside `--smoke-test` alongside HTTP server checks, and `Girgir.spec` bundles `webview`, `pythonnet`, and `clr_loader` via `collect_all`.

### Fixed
- **Windows Installed `.exe` `ERR_CONNECTION_REFUSED` (`127.0.0.1 refused to connect`):** Fixed premature local server shutdown caused by Microsoft Edge exiting its initial launcher process early on Windows. Added 1:1 native window lifecycle via `pywebview`, plus fallback client heartbeat/goodbye signaling (`POST /api/client/heartbeat`, `POST /api/client/goodbye`, `web/app.js`), `--disable-background-mode` on Chromium fallback, single-instance reuse (`server_instance.json`) in fallback mode, `SO_EXCLUSIVEADDRUSE` port selection on Windows, timestamped launcher diagnostics in `girgir.log`, and a native Windows startup error dialog if the backend fails to boot.
- **WebView2 Mask Export Race:** Deferred `URL.revokeObjectURL` on mask PNG downloads in `web/app.js` so WebView2 completes reading the blob before revocation.

### Tests
- Added 6 unit/API tests in `tests/test_pipeline.py` covering client lifecycle heartbeats/goodbyes, early Edge exit survival, reload/active-job protection, `--disable-background-mode`, and `pywebview` native window configuration & fallback (24 tests total).

---

## [0.3.0] - 2026-12-30

### Added
- **Bundled One-Click Auto-Protect Subject (`S`):** Ships `bundled_models/u2netp.onnx` (~4.4 MiB, Apache-2.0) to pre-fill an editable green Protect mask over marine animals and divers (`subject_protect.py`, `POST /api/session/{sid}/auto-protect`, CLI `--auto-protect`). Includes 2%–98% white-balance pre-stretch and an empty-water guard (`rmax > 0.35`).
- **Anonymous vs. Credited Donations, Structured Labels & Thanks Tab (`Teşekkürler`):** Photographers sharing training data can stay 100% anonymous (all EXIF stripped) or keep owner/copyright EXIF (`Artist`, `Copyright`, `XPAuthor`, `CameraOwnerName`) and appear on the in-app **Thanks** tab (`GET /api/thanks`, `contributors.json`, and Cloudflare Worker `GET /thanks`). Upgraded both donation modals to 3-axis classification (`scene_type`, `water_type`, `backscatter_type`), 1-click `tricky_elements` chips, and `only_backscatter_removed` for external pairs.
- **Typed Brush Size & Polished Turkish Localization:** Added an inline numeric brush-size input (`4–300 px`) alongside the slider, rewrote `README.md` with exact TR/EN parity, and localized live cleaning progress stages, error messages, and UI strings in Turkish.
- **Broad Raster Format Support:** Added native Pillow support for **AVIF** (pinning `Pillow>=11.3.0`), **BMP**, **JPEG 2000** (`.jp2`/`.j2k`), and JPEG aliases (`.jpe`/`.jfif`).
- **Third-Party Compliance:** Added [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md) with Apache-2.0 attributions and full license text for `u2netp.onnx` and `lama_fp32.onnx`; bundled both `LICENSE` and `THIRD_PARTY_LICENSES.md` into `Girgir.spec` and release builds.
- **Release Comparison Tooling:** Added `scripts/eval_release.py` (stores local snapshots under gitignored `eval_runs/<tag>/`) and versioned portable ZIP filenames (`Girgir-v<ver>-Windows-Portable.zip`) in `.github/workflows/release.yml`.

### Changed & Improved
- **Upgraded Classical Detector (`detector.py`):** Shadow-lifted (`sqrt`) median, conditional 2-pass dense-snow recovery, Red-channel underwater residual SNR fusion, auto-calibrated strobe tint, Hessian ridge penalty, tight dark-rim dipole dampening, 360° foreground-appendage suppression, fast `cv2.transform` luma, low-res fused gain/denominator, and downsampled `cv2.split` saturation.
- **Mask Geometry & Telemetry (`mask_ops.py`):** Rotation-invariant central-moment eccentricity + convex-hull solidity filtering (`area >= 18`), radius-proportional 3-tier hysteresis skirts/halos, half-res large-tier `growth_cap` dilation, non-zero `bincount`, and accurate `spot_count` recounting after `protect_mask` subtraction.
- **Accelerated Healing (`healer.py`, `server.py`, `pipeline.py`):** Tight bounding-box Telea pass (`MAX_TELEA_SPAN = 192`), tight-bbox `_match_local_grain` and `_feather_blend`, cached structuring elements, greedy spatial clustering for LaMa `512×512` tiles, resolution-scaled & texture-aware hybrid routing (`smooth_water_fast_telea`), ORT CPU thread tuning, and asynchronous background LaMa warmup on upload.
- **Eyedropper (`eyedropper.py`):** Sparse candidate evaluation with squared color/cosine checks, gradient-invariant matching bounds, optional `negative_samples` exclusion, and rotation-invariant shape checks.
- **Updater (`updater.py`):** Excluded `u2netp` ONNX files from backscatter detector model discovery.

### Synthetic 24 MP Benchmark (`6000×4000`, `scripts/eval_release.py --bench-24mp`)

| Stage | Baseline (prior, contended) | v0.3.0 (uncontended) | Notes |
| :--- | :---: | :---: | :--- |
| `detect_s` | `7.596 s` | **`2.191 s`** | Classical multi-scale + new filters |
| `mask_s` | `1.013 s` | **`0.428 s`** | Rotation-invariant geometry + 3-tier halos |
| `eyedropper_24mp_s` | `4.155 s` | **`1.174 s`** | Full 24 MP, 1 sample |
| `telea_heal_s` | `14.309 s` | **`0.924 s`** | Tight-crop Telea (`301` spots, `194` patches) |
| `autoprotect_s` | — | **`2.064 s`** | Full 24 MP (`~215–509 ms` at ~1 MP preview) |

*(Baseline timing above was captured while a background CFD run was active; run `eval_release.py` on uncontended releases going forward for exact apples-to-apples deltas.)*

---

## [0.2.0]
- Initial packaged Windows release (`Girgir-Setup.exe` & portable ZIP) with console-free desktop launcher, Turkish default + English toggle (`TR | EN`), built-in auto-update checker, classical 3-scale local-median detector, Pick Spot Eyedropper (`I`), Hybrid Fast AI healing (`lama_fp32.onnx` + Telea), 16-bit TIFF + ICC preservation, and opt-in EXIF-scrubbed training donations + feedback.
