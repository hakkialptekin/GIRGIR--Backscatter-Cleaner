# Contributing to Backscatter Cleaner

Contributions from underwater photographers and developers are welcome!

## 1. Donate Underwater Training Samples (No Coding Needed)
You can help train the upcoming open-source Option B AI backscatter detector right inside the Studio:
1. Clean a photo using Auto Detection, **Auto-Protect (`S`)**, **Pick Spot (`I`)**, and **Protect (`P`) / Add (`A`)** brushes so the red mask accurately marks real backscatter (and protects fish eyes, wrecks, and coral).
2. Click **Donate Edit to Train AI** in the Export panel.
3. Choose **Anonymous** (strips *all* EXIF, GPS, camera serials, and author tags locally) or **Keep owner/copyright + credit me on the Thanks page** (strips GPS/camera EXIF while preserving `Artist`/`Copyright`/`CameraOwnerName`), downscales to an 8-bit sRGB JPEG (`<= 2400 px`), and sends `before.jpg + mask.png + meta.json` (plus optional `after.jpg`) directly to the private training collector.

## 2. Development Setup
```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\pip.exe install -r requirements.txt
$env:PYTHONPATH = "src"
.\.venv\Scripts\pytest.exe -v

# macOS / Linux:
.venv/bin/pip install -r requirements.txt
PYTHONPATH=src .venv/bin/pytest -v
```

## 3. Architecture Overview
- `src/backscatter_cleaner/detector.py` — `BaseDetector` interface (`ClassicalBackscatterDetector` + tiled multi-scale `OnnxBackscatterDetector`)
- `src/backscatter_cleaner/eyedropper.py` — Spot peak snapping & multi-feature similarity matcher
- `src/backscatter_cleaner/mask_ops.py` — Vectorized connected-component filtering, rotation-invariant shape checks, proportional hysteresis halo skirts, and brush merging
- `src/backscatter_cleaner/subject_protect.py` — Bundled `u2netp.onnx` salient subject protector powering one-click **Auto-Protect (`S`)**
- `src/backscatter_cleaner/healer.py` — Tight-crop Telea + spatially clustered Hybrid Fast AI (`lama_fp32.onnx`) with texture-aware routing and local ISO grain matching
- `src/backscatter_cleaner/donate.py` — Client-side EXIF/GPS scrubber (anonymous or owner-only attribution) and Cloudflare Worker uploader
- `collector-worker/` — Write-only Cloudflare Worker + R2 upload broker for community training donations
- `training/` — Quarantine QA reviewer & future Google Colab training pipeline

## 4. Comparing Releases Locally (Without Duplicating Folders)
Keep `src/` single-version and let Git + GitHub Releases preserve past code and installers (`Girgir-v<ver>-Windows-Portable.zip`). For local side-by-side speed and visual comparisons:
- Save benchmark snapshots in the gitignored `eval_runs/` folder:
  ```powershell
  .\.venv\Scripts\python.exe scripts/eval_release.py --tag v0.3.0 --bench-24mp
  .\.venv\Scripts\python.exe scripts/eval_release.py --tag v0.3.0 --bench-24mp --compare v0.2.0
  ```
- Re-run an older release on new photos using `git worktree`:
  ```powershell
  git worktree add "..\Girgir-v0.2.0" v0.2.0
  ```
- Keep old unzipped portable builds in a separate folder outside the repo — `launcher.py` auto-selects free ports (`8765`, `8766`, …) so two versions can run side by side.
