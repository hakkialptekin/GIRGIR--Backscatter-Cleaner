# Changelog

All notable changes to **Gırgır** are documented here. Past source snapshots, installers (`Girgir-Setup.exe`), and versioned portable archives (`Girgir-v<ver>-Windows-Portable.zip`) are preserved on GitHub Releases.

## [0.5.5] - 2026-12-31

### Added
- **Non-Blocking Auto-Protect Subject & Grayed-Out Photo Overlay (`server.py`, `subject_protect.py`, `ort_utils.py`, `web/*`):**
  - Added async **`POST /api/session/{sid}/auto-protect/start`**, **`GET /api/session/{sid}/auto-protect/status`**, and **`GET /api/session/{sid}/auto-protect/result`** endpoints plus background `u2netp.onnx` warmup on photo load.
  - Grays out and locks the photo area behind a live **"Detecting subject… / Özne tespit ediliyor…"** status overlay with elapsed time while keeping the window responsive.
  - Optimized preprocessing (resizing to `320×320` before `wb_stretch` and reusing the resized frame across both passes) and disabled ORT CPU busy-wait spinning (`session.intra_op.allow_spinning=0`, leaving 1 core free on `<=4`-core CPUs) — **~2.35× faster** (`4.4s → 1.88s` warm, `max_gil_stall=19.7 ms`).
- **Multi-Pass Training Mask & Iteration Buffering (`donate.py`, `server.py`, `launcher.py`, `collector-worker/src/index.js`, `training/review_quarantine.py`, `web/*`):**
  - Buffers every cleaning pass's mask and intermediate healed image (`<=2400 px` `uint8`) in memory per session, bundling the cumulative union `mask.png` plus per-pass `pass_XX_mask.png` and `pass_XX_after.jpg` (respecting anonymous vs credited EXIF stripping on every intermediate JPEG and capping total upload size under `9.2 MB`).
  - Clears all buffered iterations automatically when opening another photo or closing Gırgır.
  - Updated Cloudflare Worker collector (`collector-worker/src/index.js`) and `training/review_quarantine.py` to validate, store, and extract optional `pass_XX_*` files.
- **Scorpionfish Before / After Showcase (`README.md`, `docs/`):** Added side-by-side `1200×675` EXIF-free JPEGs (`docs/demo_scorpion_before.jpg`, `docs/demo_scorpion_after.jpg`) and a compact shared-palette animated wipe GIF (`docs/demo_scorpion_wipe.gif`, `256 KB`).

### Changed
- **Donate Modal Auto-Close & Duplicate-Submit Protection (`web/app.js`, `web/i18n.js`):** Closing the Donate modal immediately on submit, moving progress and confirmation to the status bar, and blocking duplicate submissions of the same finished result (resets automatically on new photo, heal, revert, 2nd Pass, or post-clean retouch).
- **Updated Help Modal & Bilingual README (`web/index.html`, `web/i18n.js`, `README.md`):** Documented non-blocking Auto-Protect with grayed-out status overlay and multi-pass training mask buffering.

### Tests
- Added `test_auto_protect_async_job_endpoints` and `test_multipass_donation_buffers_iterations_and_clears_on_new_photo` (`42` passing tests total).

---

## [0.5.4] - 2026-12-31

### Added
- **Protect Mask Toggle (`Shift + P`) & Invert (`Shift + I`):** Added compact toggle and invert controls inside *Mask Controls* (`web/index.html`, `web/style.css`, `web/app.js`, `web/i18n.js`). Pause/resume your green protect mask without deleting it, or invert it after a 2nd Pass to lock the clean water and target remaining specks on the subject only.

### Changed
- **Cleaner Start Screen (Removed In-App Welcome Wipe):** Removed the small in-app welcome wipe splash and dropzone preview (`web/assets/` removed) so the dropzone stays focused; the full-size Before/After GIF & side-by-side showcase remains at the top of `README.md`.
- **Updated Help Modal & Bilingual README (`web/index.html`, `web/i18n.js`, `README.md`):** Documented Protect Mask Toggle (`Shift + P`) & Invert (`Shift + I`), 1-Click Scene Presets (`İnce Silt / Fine Silt`, `Dengeli / Balanced`, `Büyük Bokeh / Large Bokeh`), 2nd-Pass Iterative Cleaning (`2. Tur Temizle / 2nd Pass`), multi-subject Auto-Protect, and the two-pass water + subject workflow in both Turkish and English.

### Tests
- Added `test_protect_mask_invert_targets_subject_only` (`40` passing tests total).

---

## [0.5.3] - 2026-12-30

### Added
- **README Before / After Showcase (`README.md`, `docs/`):** Added an animated curtain-wipe demo (`docs/demo_wipe.gif`, `560×560`, `0.32 MB`) and clickable high-resolution side-by-side comparison (`docs/demo_before.jpg`, `docs/demo_after.jpg`, `1200×1200`) right beneath the top language switcher.
- **First-Open Welcome Wipe Animation & Interactive Dropzone Preview (`web/assets/`, `web/index.html`, `web/style.css`, `web/i18n.js`, `web/app.js`):**
  - Plays a smooth darkroom curtain-wipe transition (`ÖNCESİ` → `SONRASI`) on first launch before the onboarding modal (skippable via **Geç / Skip**, backdrop click, `Esc`/`Enter`/`Space`, or bypassed automatically when opening a file directly; respects `prefers-reduced-motion`).
  - Upgrades the empty-state dropzone card with a compact looping Before/After preview that you can hover to scrub manually; automatically pauses when a photo is loaded.

### Tests
- Extended `test_static_assets_prevent_stale_webview_cache` to verify `/static/assets/welcome_before.jpg` and `/static/assets/welcome_after.jpg` serve HTTP `200` `image/jpeg`.

---

## [0.5.2] - 2026-12-30

### Added
- **1-Click Scene Presets (`web/index.html`, `web/style.css`, `web/app.js`, `web/i18n.js`):** Added compact **Fine Silt / İnce Silt** (`halo 1 px`, `sens 0.68`, tighter max area), **Balanced / Dengeli** (default), and **Large Bokeh / Büyük Bokeh** (`halo 4 px`, `sens 0.48`, larger spots) preset buttons at the top of *Mask Controls*.
- **2nd-Pass Iterative Cleaning (`server.py`, `web/index.html`, `web/app.js`):** Added **`POST /api/session/{sid}/commit-pass`** and **`GET /api/session/{sid}/working`** plus a **`2nd Pass / 2. Tur Temizle`** action in the post-clean footer dock. Promotes the Pass-1 healed image as the input for a fresh detection pass while preserving the user's green Protect mask and keeping the true original untouched for Split Compare, Restore Brush, and before/after training donations.
- **Multi-Subject AI Auto-Protect (`subject_protect.py`):** Added a guarded 2nd `u2netp` pass (seamlessly Telea-inpainting the primary foreground subject on a 320×320 copy) so secondary subjects such as a background scuba diver behind a turtle are automatically protected alongside the foreground subject without hallucinating on empty water or single-subject scenes.

### Changed
- **Top-Bar Redesign (`web/index.html`, `web/i18n.js`, `web/app.js`, `web/style.css`):** Upgraded the header bar to clearly labeled **`Fotoğraf Paylaş`**, **`Geri Bildirim`**, and **`Yardım`** buttons alongside a clickable **`v0.5.2`** version pill.
- **Updated Auto-Protect Copy (`web/i18n.js`):** Clarified Turkish and English tooltips, Help modal description, and status messages to reflect multi-subject detection (foreground + background subjects).

### Fixed
- **Turtle Test Dense-Silt & Secondary-Subject Fixes:**
  - **`eyedropper.py`:** Added a local-noise SNR floor (`snr_floor * loc_sig`), tightened background/color distance bounds, and switched from uniform halo/skirt dilation to 3-tier size-stratified, resolution-aware expansion so clicking faint pinpoint silt no longer floods 61% of the image into a solid red wall.
  - **`healer.py`:** Added `distanceTransform` inscribed-radius routing so sprawling thin dense-speck webs heal via full-resolution local Telea instead of squishing to 512×512 LaMa, and made LaMa hole dilation density-aware (skipped when crop coverage `>18%`, expanding only `commit_local` bokeh outer boundaries, and always subtracting `protect_mask`).
  - **`detector.py`:** Added wide-scale dark-subject silhouette adjacency suppression (protecting bright gear such as white scuba tanks & camera housings attached to a dark diver while leaving Scale 1 fine silt detectable), tightened top-border/elongated water-surface wave suppression, and recomputed `local_sigma_small` after 2-pass dense-snow background recovery.
  - **`mask_ops.py`:** Raised adaptive hysteresis `low_thresh` (`0.06` → `0.14`) and tightened Tier 1/2 skirt `cap_radius` so specks stay crisp instead of bloating into large merged blobs.

### Tests
- Added 3 automated regression tests covering the Turtle Test dense-silt/secondary-diver scenario, multi-subject Auto-Protect, and 2nd-pass iterative cleaning (`39` total passing tests).

---

## [0.5.1] - 2026-12-30

### Added
- **macOS Apple Silicon (`.dmg`) Build — Beta (Unsigned):** Added `packaging/Girgir-macOS.spec` (arm64 `Girgir.app`, `u2netp.onnx` bundled, image UTIs registered), `packaging/girgir.icns` generation, and a `macos-15` GitHub Actions job in `.github/workflows/release.yml` that runs tests, builds, ad-hoc signs, smoke-tests, and packages **`Girgir-v0.5.1-macOS-arm64-Beta.dmg`** alongside Windows assets. *Currently labeled **Beta** and unsigned — run `xattr -cr /Applications/Girgir.app` once if Gatekeeper blocks first launch.*
- **macOS-Aware Updater & Smoke Test (`updater.py`, `launcher.py`):** `parse_release_payload()` now selects `.dmg` assets (never `.exe`) on macOS (`darwin`) with `can_self_update=False`, and `--smoke-test` now verifies `import webview` on both Windows and macOS frozen bundles.

### Changed
- **Grouped Protect Tools in Left Floating Dock:** Moved **Auto-Protect Subject (`S`)** directly beneath **Protect Brush (`P`)** and **Lasso Protect (`L`)** (above **Add** and **Eraser**) so all three green Protect tools sit together. Mirrored the updated order in the Help modal (`?`) and both bilingual Tools Reference tables in `README.md`.
- **Full Turkish Localization Polish (`web/i18n.js`, `web/index.html`, `README.md`):** Re-evaluated and refined Turkish phrasing across tooltips, contextual hints, status messages, Help guide, and README to eliminate literal translations (e.g., replacing *"tepeye yapışmadan"* with *"en parlak noktaya kaymadan tam tıkladığınız pikseli örnekleyin"*, *"Kement Koru"* with *"Koruma Kementi"*, *"Düzelt (Spot Touch-Up)"* with *"Leke Düzelt (Anında Onarım)"*, *"Orijinal (Geri Boyama)"* with *"Orijinali Geri Getir"*, *"çıktıyı değiştirmeyen"* with *"kaydedilen fotoğrafı etkilemeyen"*, and *"atomik"* with *"güvenle"*), and localized the `Pan` shortcut badge (`Boşluk / H`) in the Help modal.

---

## [0.5.0] - 2026-12-30

### Added
- **Mask Overlay Color Switch (`O`):** Cycle between **Red**, **Cyan**, **Neon Green**, and **Pure B&W** mask views inside *Mask Controls* (persisted in `localStorage` and mirrored in the 5× Eyedropper Loupe) for effortless editing over warm corals, green water, and high-contrast edges.
- **Missed Speck Finder (`V`):** Non-destructive Lightroom *Visualize Spots*-style high-pass contrast boost toggle on the bottom View Dock (with live gain slider `4×–32×` in the top floating context pill) so leftover specks pop brightly over flat water without altering exports.
- **Click-to-Remove Blob (`Alt + Click` in Mask View):** Client-side 8-connected BFS flood-fill removes an entire connected masked spot/blob cleanly into a hidden `blobExcludeCanvas` (no leftover green blotches), complete with ripple feedback, Undo/Redo, Eraser (`E`), and Clear Strokes support while keeping `Alt + Click` exact-pixel sampling on Eyedropper (`I`).
- **Polygon / Freehand Lasso Protect Tool (`L`):** Hybrid protect tool in the left floating dock — click to drop polygon vertices with live green fill preview and snap-to-close ring (or drag freehand), `Backspace` to undo vertex, `Enter`/double-click to commit, `Esc` to cancel, and `Space` to pan mid-polygon.
- **True Lightroom "Edit In → Gırgır" Round-Trip (`Ctrl + S`):** Atomic metadata-safe in-place overwrite (`POST /api/session/{sid}/save-inplace`) writing to a sibling temp file and preserving TIFF 16-bit depth, ICC profile, XMP (`700`), IPTC (`33723`), and `exiftool` tags *before* `os.replace()`. Optional *"Save back over original"* checkbox appears in the post-heal footer when launched with a file argument (auto-enabled for Lightroom `-Edit` filenames).
- **High-Zoom Minimap Navigator (`>= 150%`):** Floating top-right glass navigator showing the photo thumbnail and `#4fb3ff` viewport frame with click/drag panning.
- **Standard Desktop Shortcuts & Recent Photos Dropdown:** Added `Ctrl + O` (Open), `Ctrl + S` (Save / Save Back), `Ctrl + Shift + S` (Save As), `Ctrl + 0` (Fit), and `Ctrl + 1` (100%). Added persistent Recent Photos (`GET /api/recent-files`, `POST /api/recent-files/clear`, max 10 items with embedded thumbnails in `recent_photos.json`, auto-pruning missing files) under the split **Open Photo `▾`** top-bar button.
- **Brush Hardness / Feather (`Shift + [ / ]`) & 2-Up Side-by-Side View:** Exact C¹ smoothstep `distanceTransform` hardness/feathering on `Restore (R)` (0% silky full-radius fade → 100% razor-sharp 1-px edge, zero bleed beyond cursor ring, live radial-gradient preview, inner dashed cursor ring) and mapped feathering on `Touch-Up (T)`. Added synchronized **2-Up Side-by-Side** view next to Split Compare with direct right-pane retouching, Speck Finder support, and mirror cursor indicator.
- **Launch ML Support Notification Tab:** Shows a compact, dismissible darkroom glass notification card in the bottom-left corner on every app launch inviting photographers to contribute Before/After pairs to help train Gırgır's free AI detector (opens the existing Support Development modal directly; defers until after the first-launch privacy notice on initial run).
- **Complete Tools Documentation:** Expanded bilingual `README.md` (with a full Tools Reference & updated shortcuts table) and in-app Help modal (`?`) to document every v0.5.0 tool, view mode, and Lightroom round-trip workflow. *(macOS Apple Silicon release build deferred for a future release.)*

### Tests
- Added automated tests covering atomic in-place save with 16-bit TIFF ICC/XMP/IPTC/metadata preservation, Recent Photos persistence/pruning/clear, and Brush Hardness edge falloff on Restore & Touch-Up (36 tests total).

---

## [0.4.3] - 2026-12-30

### Changed
- **Floating Darkroom UI Redesign (`web/index.html`, `web/style.css`, `web/app.js`, `web/i18n.js`):**
  - Removed the wrapping horizontal canvas toolbar and simplified the top header to brand + **Open Photo** + compact icon-only utilities + language switcher for maximum vertical canvas height.
  - Added 3 translucent floating glass docks inside the viewport: left vertical tool/history dock, top-center contextual tool pill (active brush size + `Ctrl + Scroll` chip or Eyedropper hint), and bottom-center combined View + Zoom dock, with smart asymmetric `fitToView()` padding and automatic `BEFORE`/`AFTER` split-tag offset.
  - Upgraded the right sidebar with a smart collapsible Eyedropper drawer (compact 1-line bar when idle, auto-expanding when Pick Spot is active or samples exist), **Cleaning / Temizleme** open by default, and a workflow-aware sticky footer (`Temizle` pre-clean → `Maskeye Dön` + inline format selector + primary `Kaydet` post-clean, eliminating the duplicate `Geri Al` label).

### Added
- **Proportional `Ctrl + Scroll` Brush Resizing:** Hold `Ctrl + Scroll` anywhere over the viewport to resize the brush smoothly (`±max(2, round(r * 0.14))`, clamped `4–300 px`) with a live cursor ring and transient `px` HUD pill, global WebView2 `Ctrl + Wheel` page-zoom lock, proportional `[` / `]` stepping, and updated Help/shortcut tooltips.

### Fixed
- **UI Polish & Language-Switch Fixes:** Fixed `#photo-meta` and `#status-msg` resetting on language switch, hid the amber coverage warning automatically outside Mask view, fixed long status-bar messages wrapping/clipping with single-line ellipsis + hover tooltip, and added `webview_profile/` to `.gitignore`.

---

## [0.4.2] - 2026-12-30

### Fixed
- **Stale WebView2 Static Cache (`server.py`):** Added `_NoCacheStaticFiles` (`Cache-Control: no-store, no-cache, must-revalidate`, `Pragma: no-cache`) for `/static/*` and versioned `?v={__version__}` query strings for `/static/style.css`, `/static/i18n.js`, and `/static/app.js` in `GET /`. Fixes `btn_help`, `tool_touchup`, `tool_restore`, and `btn_redo` showing raw i18n keys and not responding after upgrading from `v0.3.x`.
- **Integrated GPU DirectML Slowdown / "Not Responding" (`ort_utils.py`, `subject_protect.py`, `healer.py`):** DirectML now requires a discrete GPU with `>= 2 GiB` dedicated VRAM (skipping low-VRAM integrated GPUs like Intel Iris Xe unless `GIRGIR_DML_ALLOW_IGPU=1`). `SubjectProtector` (`u2netp.onnx`) now always runs on fast CPU (`prefer_gpu=False`, ~250–550 ms) with zero GPU stall, and `warmup_lama_async()` is delayed by 2.0s via a daemon timer so initial photo load and Auto-Protect stay responsive.
- **Native File Dialog STA Return & Help Shortcut (`launcher.py`, `web/app.js`):** Wrapped WinForms `Invoke(Func[Type](...))` dialog calls in a `None`-returning closure capturing the tuple into `result_box` so Open / Save As never hits a `System.Type` marshaling error. Removed the dead native DnD hook and JS fallback, surfaced native dialog errors in the status bar, and removed the duplicate `?` `keyup` listener that opened the Help modal while typing `?` in text fields.

### Tests
- Expanded test suite to 33 passing tests covering stale-cache prevention headers and versioned asset URLs, DirectML iGPU/discrete VRAM gating, CPU-only `SubjectProtector`, and WinForms STA `InvokeRequired=True` dialog invocation.

---

## [0.4.1] - 2026-12-30

### Fixed
- **Windows In-App Self-Updater Silent Exit (`updater.py`):** Removed the mutually exclusive `DETACHED_PROCESS` flag combined with `CREATE_NO_WINDOW` (which caused `powershell.exe` to exit immediately with code `0` without running `apply_update.ps1`). Now uses `_windows_updater_creationflags()` (`CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP`) with `stdin/stdout/stderr=subprocess.DEVNULL` and the full Windows PowerShell 5.1 path, quotes Inno Setup `/DIR=""$AppDir""` safely for paths with spaces, adds `/LOG=""$InnoLog""` (cleaned up on exit code `0`), retries `Log()` writes while `Girgir.exe` releases `girgir.log`, and increases the post-exit settle delay from `600 ms` to `1200 ms` for WebView2 DLLs.
- **Linux CI Compatibility (`tests/test_pipeline.py`):** Switched `parse_file_type` import from Windows-only `webview.platforms.winforms` to cross-platform `webview.util`.

### Tests
- Updated `test_self_updater_asset_selection_validation_and_script` for quoted `/DIR` and `/LOG`, and added `test_windows_updater_launch_flags_and_script_execution` verifying both launch flags and real PowerShell execution on Windows (32 tests total).

---

## [0.4.0] - 2026-12-30

### Added
- **Post-Clean Restore Original (`R`) & Instant Spot Touch-Up (`T`):** Edit the cleaned result directly on the **After** or **Compare** views without reverting the whole photo. **Restore (`R`)** paints feathered original pixels back onto over-healed coral/subject details with a live 60 FPS preview; **Touch-Up (`T`)** runs incremental stroke-to-heal (`POST /api/session/{sid}/touchup-stroke`) on just the brushed speck/area on pointer release. Includes bounded tight-bbox post-clean Undo/Redo stacks (`POST /api/session/{sid}/post-undo`, `POST /api/session/{sid}/post-redo`).
- **Negative Eyedropper (`Shift + Click` with `I`):** Wired backend `negative_samples` exclusion into the Studio UI and API (`SampleRequest.negative`, amber exclusion chips/pins, Shift-mode amber loupe), enhanced distance comparison with local background luminance proximity, and suppressed each negative sample's clicked connected component so fish spots, sand grains, and bubbles are cleanly excluded.
- **Native Desktop Open / Save-As Dialogs, Direct Disk Loading & Open-With (`pywebview`):** Added `NativeDesktopBridge` (`launcher.py`) with WinForms STA-safe native dialogs, valid filter tuples, and optional native viewport drag-and-drop. Added `POST /api/open-local` (direct-from-disk TIFF streaming in `io_utils.py` to cut peak RAM in half), `POST /api/session/{sid}/save-local` (defaults next to the source photo as `<stem>_cleaned.<ext>`), `POST /api/session/{sid}/save-mask-local`, `GET /api/startup-file` for CLI / drag-onto-icon `sys.argv[1]` launches, `%*` forwarding in `Baslat.bat`, and per-user **Open With → Gırgır** registry entries in `packaging/GirgirInstaller.iss`.
- **Windows GPU Acceleration (`onnxruntime-directml`):** Added `src/backscatter_cleaner/ort_utils.py` with DXGI hardware adapter detection (skipping software/WARP adapters like Microsoft Basic Render Driver on CI runners), required DirectML `SessionOptions` (`enable_mem_pattern = False`, `ORT_SEQUENTIAL`), automatic GPU→CPU init and runtime fallback across `healer.py`, `subject_protect.py`, and `detector.py`, platform-conditional dependencies in `requirements.txt` and `pyproject.toml`, and acceleration status readout in the About modal.
- **Redo (`Ctrl + Y` / `Ctrl + Shift + Z`):** Added full Undo/Redo buttons and keyboard shortcuts across both Mask editing (25-step brush history) and Post-Clean retouching (30-step tight-patch history).
- **In-App Help & User Guide (`?`):** Added a **Yardım / Help** button in the top bar opening a bilingual (TR/EN), darkroom-styled modal with 3 tabs (**Tools**, **Workflow & Tips**, and **Shortcuts**).

### Changed
- **Documentation & Housekeeping:** Updated `README.md` (TR & EN) to reflect the 1-click **Update Now / Şimdi Güncelle** self-updater, native desktop dialogs/window, DirectML GPU acceleration, post-clean brushes, negative eyedropper, and Redo shortcuts; standardized export filename suffix to `_cleaned`.

### Tests
- Added 5 unit/API tests in `tests/test_pipeline.py` covering DirectML options & CPU fallback, negative eyedropper exclusion & API lifecycle, post-clean restore/touch-up/undo/redo, native open/save-local/startup-file endpoints, and `NativeDesktopBridge` filter validation (31 tests total).

---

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
