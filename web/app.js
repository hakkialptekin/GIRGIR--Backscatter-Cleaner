(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const t = (key, vars) => window.I18N.t(key, vars);

  const state = {
    sessionId: null,
    filename: "",
    imgW: 0,
    imgH: 0,
    bitDepth: 0,
    imgFormat: "",
    prevW: 0,
    prevH: 0,
    origImg: null,
    maskBaseImg: null,
    cleanedImg: null,
    maskImg: null,
    passCount: 1,
    protectEnabled: true,
    hasProtectMask: false,

    // Offscreen brush canvases at preview resolution
    protectCanvas: document.createElement("canvas"),
    addCanvas: document.createElement("canvas"),
    blobExcludeCanvas: document.createElement("canvas"),
    mergedProtectCanvas: document.createElement("canvas"),
    maskReadCanvas: document.createElement("canvas"),
    maskTintCanvas: document.createElement("canvas"),
    speckFinderCanvas: document.createElement("canvas"),
    liveStrokeCanvas: document.createElement("canvas"),
    liveStrokeCompCanvas: document.createElement("canvas"),
    liveStrokePoints: [],
    liveStrokeHasPixels: false,
    lastMaskAlpha: null,
    blobRipples: [],
    blobRippleRaf: null,
    history: [],
    redoHistory: [],

    // Eyedropper samples [{id, nx, ny, peak_rgb, est_area_px, negative, ...}]
    samples: [],
    negativeSamples: [],

    // Local disk path metadata (native pywebview desktop mode & Lightroom round-trip)
    sourcePath: "",
    sourceDir: "",
    launchedFromArg: false,
    recentItems: [],

    // View mode: 'mask' | 'split' | 'sidebyside' | 'after' | 'before'
    viewMode: "mask",
    holdBefore: false,

    // Mask overlay color mode: 'red' | 'cyan' | 'green' | 'bw'
    maskColorMode: ["red", "cyan", "green", "bw"].includes(localStorage.getItem("girgir_mask_color"))
      ? localStorage.getItem("girgir_mask_color")
      : "red",

    // Non-destructive Missed Speck Finder (After / Split / 2-Up)
    speckFinderActive: false,
    speckGain: 14,
    speckCacheKey: "",

    // Transform
    zoom: 1,
    panX: 0,
    panY: 0,
    splitPos: 0.5,
    draggingSplit: false,
    draggingMinimap: false,

    // Interaction
    tool: "pan", // pan | eyedropper | protect | lasso | add | erase | touchup | restore
    spaceHeld: false,
    shiftHeld: false,
    altHeld: false,
    isPanning: false,
    isPainting: false,
    lastMouseX: 0,
    lastMouseY: 0,
    hoverScreenX: null,
    hoverScreenY: null,
    lastImgPt: null,
    brushRadius: 48,
    brushHardness: 50,
    maskOpacity: 0.70,

    // Hybrid Polygon / Freehand Lasso Protect state
    lassoPoints: [],
    lassoMode: null, // null | 'poly' | 'freehand'
    lassoPointerDown: false,
    lassoDragStartScreen: null,

    // Post-clean retouching undo/redo
    canPostUndo: false,
    canPostRedo: false,
    postEditBusy: false,

    // Network & jobs
    maskTimer: null,
    maskAbort: null,
    lamaAvailable: false,
    subjectProtectAvailable: false,
    autoProtectBusy: false,
    gpuActive: false,
    gpuDevice: "",
    ortProvider: "CPUExecutionProvider",
    donateUploadConfigured: false,
    feedbackRemoteConfigured: false,
    feedbackFormUrl: "",
    shareTrainingEnabled: localStorage.getItem("girgir_share_training") !== "false",
    contribAnonymous: localStorage.getItem("girgir_contrib_anon") !== "false",
    contribName: localStorage.getItem("girgir_contrib_name") || "",
    detectedOwner: "",
    downloadPoll: null,
    updatePoll: null,
    healPoll: null,
    autoProtectPoll: null,
    lastCoveragePct: 0,
    lastHealSec: null,
    updateInfo: null,
    brushHudTimer: null,

    // External Before / After ("Support Development") donation pair
    extBeforeFile: null,
    extAfterFile: null,
    extBeforeUrl: null,
    extAfterUrl: null,
    extBeforeDims: null,
    extAfterDims: null,
    extBusy: false,
    donateBusy: false,
    resultDonated: false,
  };

  const canvas = $("main-canvas");
  const ctx = canvas.getContext("2d");
  const stage = $("canvas-stage");
  const viewport = $("viewport");
  const splitHandle = $("split-handle");
  const brushCursor = $("brush-cursor");
  const brushCursorInner = $("brush-cursor-inner");
  const brushHud = $("brush-hud");
  const minimapDock = $("minimap-dock");
  const minimapCanvas = $("minimap-canvas");
  const minimapCtx = minimapCanvas.getContext("2d");

  const HEAL_STAGE_MAP = {
    "Preparing mask…": "stage_preparing",
    "Building full-resolution mask…": "stage_building_mask",
    "Fast-healing small specks": "stage_fast_small",
    "Loading LaMa AI model…": "stage_loading_lama",
    "LaMa AI healing large bokeh": "stage_lama_bokeh",
    "LaMa AI healing": "stage_lama_all",
    "Fast Telea healing": "stage_fast_telea",
  };

  function translateHealStage(stage) {
    const key = stage ? HEAL_STAGE_MAP[stage] : null;
    return key ? t(key) : stage || t("busy_healing");
  }

  const AUTO_PROTECT_STAGE_MAP = {
    "Loading subject model…": "stage_loading_subject",
    "Detecting subject…": "stage_detecting_subject",
    "Checking background subjects…": "stage_checking_bg_subjects",
  };

  function translateAutoProtectStage(stage) {
    const key = stage ? AUTO_PROTECT_STAGE_MAP[stage] : null;
    return key ? t(key) : stage || t("busy_detecting_subject");
  }

  function formatErr(msg) {
    return t("err_prefix", { msg });
  }

  function setStatus(msg) {
    const el = $("status-msg");
    el.textContent = msg;
    el.title = msg;
  }

  function setBusy(visible, text = null, { showProgress = false, cancellable = false, subText = "" } = {}) {
    $("busy-text").textContent = text || t("busy_default");
    $("busy-sub").textContent = subText || "";
    $("busy-sub").classList.toggle("hidden", !subText);
    $("busy-overlay").classList.toggle("hidden", !visible);
    viewport.classList.toggle("is-busy", !!visible);
    if (visible) {
      brushCursor.classList.add("hidden");
    }
    $("heal-progress-wrap").classList.toggle("hidden", !showProgress);
    $("btn-cancel-heal").classList.toggle("hidden", !cancellable);
    if (showProgress) {
      $("heal-progress-fill").style.width = "0%";
      $("heal-progress-sub").textContent = t("busy_starting");
    }
  }

  // ---------- Reusable In-App Alert / Confirm Dialog ----------
  let _dialogResolve = null;

  function _closeAppDialog(result) {
    const modal = $("app-dialog-modal");
    modal.classList.add("hidden");
    const resolve = _dialogResolve;
    _dialogResolve = null;
    if (resolve) resolve(result);
  }

  function _showAppDialog({ title, message, isConfirm = false, okLabel, cancelLabel }) {
    if (_dialogResolve) {
      _closeAppDialog(false);
    }
    const modal = $("app-dialog-modal");
    const titleEl = $("app-dialog-title");
    const msgEl = $("app-dialog-msg");
    const okBtn = $("btn-app-dialog-ok");
    const cancelBtn = $("btn-app-dialog-cancel");

    titleEl.textContent = title || "Gırgır";
    msgEl.textContent = message || "";
    okBtn.textContent = okLabel || t("btn_ok");
    cancelBtn.textContent = cancelLabel || t("btn_cancel");
    cancelBtn.classList.toggle("hidden", !isConfirm);
    modal.classList.remove("hidden");

    setTimeout(() => (isConfirm ? cancelBtn : okBtn).focus(), 0);

    return new Promise((resolve) => {
      _dialogResolve = resolve;
    });
  }

  function showAppAlert(message, { title } = {}) {
    return _showAppDialog({
      title: title || t("dialog_err_title"),
      message,
      isConfirm: false,
      okLabel: t("btn_ok"),
    });
  }

  function showAppConfirm(message, { title, okLabel, cancelLabel } = {}) {
    return _showAppDialog({
      title: title || t("dialog_warn_title"),
      message,
      isConfirm: true,
      okLabel: okLabel || t("btn_ok"),
      cancelLabel: cancelLabel || t("btn_cancel"),
    });
  }

  $("btn-app-dialog-ok").addEventListener("click", () => _closeAppDialog(true));
  $("btn-app-dialog-cancel").addEventListener("click", () => _closeAppDialog(false));
  $("app-dialog-modal").addEventListener("click", (e) => {
    if (e.target === $("app-dialog-modal")) _closeAppDialog(false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("app-dialog-modal").classList.contains("hidden")) {
      e.preventDefault();
      e.stopPropagation();
      _closeAppDialog(false);
    }
  }, true);

  // ---------- Language Switching ----------
  $("lang-tr").addEventListener("click", () => window.I18N.setLang("tr"));
  $("lang-en").addEventListener("click", () => window.I18N.setLang("en"));

  function renderPhotoMeta() {
    if (!state.sessionId) {
      $("photo-meta").textContent = t("no_image");
      return;
    }
    $("photo-meta").textContent = `${state.filename} · ${state.imgW}×${state.imgH} · ${state.bitDepth}-bit ${state.imgFormat}`;
  }

  window.addEventListener("bsc:langchange", () => {
    renderPhotoMeta();
    renderSampleChips();
    syncFloatingContextDock();
    syncProtectMaskControls();
    renderAccelStatus();
    updateCoverageWarning(state.lastCoveragePct);
    renderUpdateBanner();
    refreshStatus();
    if (state.lastHealSec !== null) {
      $("stat-time").textContent = `${state.lastHealSec}${t("unit_sec")}`;
    }
    if (!state.sessionId) {
      setStatus(t("status_ready"));
    }
  });

  // ---------- Auto-Update Check & In-App Self-Update ----------
  function stopUpdatePolling() {
    if (state.updatePoll) {
      clearInterval(state.updatePoll);
      state.updatePoll = null;
    }
  }

  function renderUpdateBanner() {
    const info = state.updateInfo;
    const banner = $("update-banner");
    if (!info || !info.update_available) {
      banner.classList.add("hidden");
      return;
    }
    banner.classList.remove("hidden");
    $("update-title").textContent = t("update_title", { version: info.latest_version });

    const installBtn = $("btn-install-update");
    const dlLink = $("btn-download-update");
    if (info.can_self_update) {
      installBtn.classList.remove("hidden");
      dlLink.classList.remove("btn-primary");
      dlLink.classList.add("btn-ghost");
      dlLink.textContent = t("update_manual_link");
      dlLink.href = info.release_url || info.download_url;
    } else {
      installBtn.classList.add("hidden");
      dlLink.classList.remove("btn-ghost");
      dlLink.classList.add("btn-primary");
      dlLink.textContent = t("update_btn");
      dlLink.href = info.download_url || info.release_url;
    }
  }

  $("btn-install-update").addEventListener("click", async () => {
    const installBtn = $("btn-install-update");
    const wrap = $("update-progress");
    const fill = $("update-fill");
    const label = $("update-progress-label");

    installBtn.disabled = true;
    wrap.classList.remove("hidden");
    fill.style.width = "0%";
    label.textContent = t("update_starting");

    try {
      const startRes = await fetch("/api/update/install", { method: "POST" });
      if (!startRes.ok) {
        const err = await startRes.json().catch(() => ({ detail: startRes.statusText }));
        throw new Error(err.detail || t("update_err_failed"));
      }
    } catch (err) {
      label.textContent = formatErr(err.message);
      installBtn.disabled = false;
      return;
    }

    stopUpdatePolling();
    let applyingShown = false;
    state.updatePoll = setInterval(async () => {
      try {
        const res = await fetch("/api/update/status");
        if (!res.ok) return;
        const st = await res.json();
        if (st.state === "downloading") {
          const pct = st.total_bytes > 0 ? Math.min(100, (100 * st.downloaded_bytes) / st.total_bytes) : 0;
          fill.style.width = `${pct.toFixed(1)}%`;
          label.textContent =
            st.total_bytes > 0
              ? `${(st.downloaded_bytes / 1e6).toFixed(1)} / ${(st.total_bytes / 1e6).toFixed(1)} MB (${pct.toFixed(0)}%)`
              : t("dl_connecting");
        } else if (st.state === "applying") {
          applyingShown = true;
          fill.style.width = "100%";
          label.textContent = t("update_applying");
          stopUpdatePolling();
        } else if (st.state === "error") {
          stopUpdatePolling();
          label.textContent = formatErr(st.error || t("update_err_failed"));
          installBtn.disabled = false;
        }
      } catch {
        if (applyingShown) {
          label.textContent = t("update_applying");
        }
      }
    }, 400);
  });

  async function checkForUpdates() {
    try {
      const res = await fetch("/api/update/check");
      if (!res.ok) return;
      state.updateInfo = await res.json();
      renderUpdateBanner();
    } catch {
      // Offline / unreachable — fail silently
    }
  }

  function isPostEditContext() {
    return !!(
      state.cleanedImg &&
      (state.viewMode === "after" || state.viewMode === "split" || state.viewMode === "sidebyside")
    );
  }

  function syncUndoRedoButtons() {
    if (isPostEditContext()) {
      $("btn-undo").disabled = !state.canPostUndo || state.postEditBusy;
      $("btn-redo").disabled = !state.canPostRedo || state.postEditBusy;
    } else {
      $("btn-undo").disabled = state.history.length === 0;
      $("btn-redo").disabled = state.redoHistory.length === 0;
    }
  }

  const ALL_TOOLS = ["pan", "eyedropper", "protect", "lasso", "add", "erase", "touchup", "restore"];

  function syncPostCleanTools() {
    const hasCleaned = !!state.cleanedImg;
    $("tool-touchup").disabled = !hasCleaned;
    $("tool-restore").disabled = !hasCleaned;
    $("btn-speck-finder").disabled = !hasCleaned;
    if (!hasCleaned && state.speckFinderActive) {
      state.speckFinderActive = false;
      $("btn-speck-finder").classList.remove("active");
    }
    if (!hasCleaned && (state.tool === "touchup" || state.tool === "restore")) {
      state.tool = "pan";
      for (const tName of ALL_TOOLS) {
        $(`tool-${tName}`).classList.toggle("active", tName === "pan");
      }
      canvas.classList.remove("painting", "eyedropper", "lasso");
      brushCursor.classList.add("hidden");
    }
  }

  function clearLiveStroke() {
    state.liveStrokePoints = [];
    state.liveStrokeHasPixels = false;
    if (state.liveStrokeCanvas.width && state.liveStrokeCanvas.height) {
      state.liveStrokeCanvas.getContext("2d").clearRect(0, 0, state.liveStrokeCanvas.width, state.liveStrokeCanvas.height);
    }
  }

  function renderAccelStatus() {
    const accelEl = $("about-accel");
    if (accelEl) {
      accelEl.textContent = state.gpuActive
        ? t("accel_gpu", { device: state.gpuDevice || state.ortProvider })
        : t("accel_cpu");
    }
    const lamaOpt = $("healer-select")?.querySelector('option[value="lama"]');
    if (lamaOpt) {
      lamaOpt.textContent = state.gpuActive ? t("opt_lama_gpu") : t("opt_lama");
    }
  }

  // ---------- View Mode Management ----------
  function syncFooterDock() {
    const hasCleaned = !!state.cleanedImg;
    const inResultView = hasCleaned && state.viewMode !== "mask";
    const healBtn = $("btn-heal");
    const postPassRow = $("post-pass-row");
    const fmtSel = $("export-fmt");
    const exportBtn = $("btn-export");

    if (inResultView) {
      const roundtripAvail = !!(state.launchedFromArg && state.sourcePath);
      const saveInplace = roundtripAvail && $("chk-save-inplace").checked;
      healBtn.classList.add("hidden");
      postPassRow.classList.remove("hidden");
      $("roundtrip-row").classList.toggle("hidden", !roundtripAvail);
      fmtSel.classList.toggle("hidden", saveInplace);
      exportBtn.classList.remove("hidden", "btn-subtle");
      exportBtn.classList.add("btn-primary");
      exportBtn.disabled = false;
      exportBtn.textContent = saveInplace ? t("btn_save_back") : t("btn_save");
    } else {
      healBtn.classList.remove("hidden");
      healBtn.disabled = !state.sessionId;
      postPassRow.classList.add("hidden");
      $("roundtrip-row").classList.add("hidden");
      fmtSel.classList.add("hidden");
      exportBtn.textContent = t("btn_save");
      if (hasCleaned) {
        exportBtn.classList.remove("hidden", "btn-primary");
        exportBtn.classList.add("btn-subtle");
        exportBtn.disabled = false;
      } else {
        exportBtn.classList.add("hidden");
        exportBtn.disabled = true;
      }
    }
  }

  function syncEyedropperDrawer() {
    const hasSamples = state.samples.length > 0 || state.negativeSamples.length > 0;
    const expanded = state.tool === "eyedropper" || hasSamples;
    $("eyedropper-compact-bar").classList.toggle("hidden", expanded);
    $("eyedropper-expanded").classList.toggle("hidden", !expanded);
  }

  const TOOL_DOT_COLORS = {
    protect: "#38c172",
    add: "#e55353",
    erase: "#e6e6e6",
    touchup: "#4fb3ff",
    restore: "#e59a38",
  };

  function syncFloatingContextDock() {
    const dock = $("floating-ctx-dock");
    const brushRow = $("ctx-brush-row");
    const eyeRow = $("ctx-eye-row");
    const lassoRow = $("ctx-lasso-row");
    const speckSep = $("ctx-speck-sep");
    const speckRow = $("ctx-speck-row");
    const hardnessWrap = $("ctx-hardness-wrap");
    const isBrush = BRUSH_TOOLS.includes(state.tool);
    const isPostBrush = POST_TOOLS.includes(state.tool);
    const isEye = state.tool === "eyedropper";
    const isLasso = state.tool === "lasso";
    const showSpeck =
      !!(state.cleanedImg && state.speckFinderActive) &&
      (state.viewMode === "after" || state.viewMode === "split" || state.viewMode === "sidebyside");

    brushRow.classList.toggle("hidden", !isBrush);
    hardnessWrap.classList.toggle("hidden", !isPostBrush);
    if (isBrush) {
      $("ctx-tool-dot").style.background = TOOL_DOT_COLORS[state.tool] || "#ffffff";
      $("ctx-tool-name").textContent = t(`tool_${state.tool}`);
    }
    eyeRow.classList.toggle("hidden", !isEye);
    lassoRow.classList.toggle("hidden", !isLasso);
    speckRow.classList.toggle("hidden", !showSpeck);
    speckSep.classList.toggle("hidden", !(showSpeck && (isBrush || isEye || isLasso)));

    const anyVisible = isBrush || isEye || isLasso || showSpeck;
    dock.classList.toggle("hidden", !anyVisible);
    stage.classList.toggle("has-ctx-dock", anyVisible);
  }

  function clearLasso() {
    state.lassoPoints = [];
    state.lassoMode = null;
    state.lassoPointerDown = false;
    state.lassoDragStartScreen = null;
  }

  function setViewMode(mode) {
    if ((mode === "split" || mode === "sidebyside" || mode === "after") && !state.cleanedImg) {
      mode = "mask";
    }
    state.viewMode = mode;

    const hasCleaned = !!state.cleanedImg;
    $("view-mask").classList.toggle("active", mode === "mask");
    $("view-split").classList.toggle("active", mode === "split");
    $("view-sidebyside").classList.toggle("active", mode === "sidebyside");
    $("view-after").classList.toggle("active", mode === "after");
    $("view-before").classList.toggle("active", mode === "before");

    $("view-split").disabled = !hasCleaned;
    $("view-sidebyside").disabled = !hasCleaned;
    $("view-after").disabled = !hasCleaned;
    $("view-before").disabled = !state.origImg;

    if (mode !== "mask") {
      clearLasso();
    }
    if (mode === "mask" && (state.tool === "restore" || state.tool === "touchup")) {
      state.tool = "pan";
      for (const tName of ALL_TOOLS) {
        $(`tool-${tName}`).classList.toggle("active", tName === "pan");
      }
      canvas.classList.remove("painting", "eyedropper", "lasso");
      brushCursor.classList.add("hidden");
    }

    splitHandle.classList.toggle("hidden", !(mode === "split" && hasCleaned && !state.holdBefore));
    if (mode === "split" && hasCleaned) {
      updateSplitHandlePos();
    }
    syncPostCleanTools();
    syncFloatingContextDock();
    syncFooterDock();
    updateCoverageWarning(state.lastCoveragePct);
    syncUndoRedoButtons();
    render();
  }

  $("view-mask").addEventListener("click", () => setViewMode("mask"));
  $("view-split").addEventListener("click", () => setViewMode("split"));
  $("view-sidebyside").addEventListener("click", () => setViewMode("sidebyside"));
  $("view-after").addEventListener("click", () => setViewMode("after"));
  $("view-before").addEventListener("click", () => setViewMode("before"));

  function toggleSpeckFinder() {
    if (!state.cleanedImg) return;
    state.speckFinderActive = !state.speckFinderActive;
    $("btn-speck-finder").classList.toggle("active", state.speckFinderActive);
    if (
      state.speckFinderActive &&
      state.viewMode !== "after" &&
      state.viewMode !== "split" &&
      state.viewMode !== "sidebyside"
    ) {
      setViewMode("after");
    } else {
      syncFloatingContextDock();
      render();
    }
    setStatus(t(state.speckFinderActive ? "status_speck_on" : "status_speck_off"));
  }

  $("btn-speck-finder").addEventListener("click", toggleSpeckFinder);

  const MASK_COLOR_MODES = ["red", "cyan", "green", "bw"];
  const MASK_COLOR_HEX = {
    red: "#ff384c",
    cyan: "#22d3ee",
    green: "#39ff14",
    bw: "#ffffff",
  };

  function rebuildMaskTintCanvas() {
    if (!state.maskImg || state.maskColorMode === "red") return;
    const w = state.maskImg.naturalWidth || state.prevW;
    const h = state.maskImg.naturalHeight || state.prevH;
    if (!w || !h) return;
    const tc = state.maskTintCanvas;
    if (tc.width !== w || tc.height !== h) {
      tc.width = w;
      tc.height = h;
    }
    const tg = tc.getContext("2d");
    tg.save();
    tg.globalCompositeOperation = "source-over";
    tg.clearRect(0, 0, w, h);
    tg.drawImage(state.maskImg, 0, 0, w, h);
    tg.globalCompositeOperation = "source-in";
    tg.fillStyle = MASK_COLOR_HEX[state.maskColorMode] || "#ffffff";
    tg.fillRect(0, 0, w, h);
    tg.restore();
  }

  function setMaskColorMode(mode, { announce = false } = {}) {
    if (!MASK_COLOR_MODES.includes(mode)) return;
    state.maskColorMode = mode;
    localStorage.setItem("girgir_mask_color", mode);
    for (const m of MASK_COLOR_MODES) {
      $(`mask-color-${m}`).classList.toggle("active", m === mode);
    }
    rebuildMaskTintCanvas();
    if (announce) {
      setStatus(t(`status_mask_color_${mode}`));
    }
    if (state.origImg && state.viewMode !== "mask" && announce) {
      setViewMode("mask");
    } else {
      render();
    }
  }

  for (const m of MASK_COLOR_MODES) {
    $(`mask-color-${m}`).addEventListener("click", () => setMaskColorMode(m, { announce: true }));
  }

  function cycleMaskColorMode() {
    const idx = MASK_COLOR_MODES.indexOf(state.maskColorMode);
    const next = MASK_COLOR_MODES[(idx + 1) % MASK_COLOR_MODES.length];
    setMaskColorMode(next, { announce: true });
  }

  // ---------- Eyedropper Sample UI ----------
  function renderSampleChips() {
    const hasPos = state.samples.length > 0;
    const hasNeg = state.negativeSamples.length > 0;
    const hasAny = hasPos || hasNeg;
    $("eyedropper-empty").classList.toggle("hidden", hasAny);
    $("sample-chips").classList.toggle("hidden", !hasAny);
    $("eyedropper-controls").classList.toggle("hidden", !hasPos);
    $("btn-clear-samples").classList.toggle("hidden", !hasAny);

    const wrap = $("sample-chips");
    wrap.innerHTML = "";
    const addChip = (s, labelText, isNeg) => {
      const chip = document.createElement("span");
      chip.className = isNeg ? "sample-chip sample-chip-neg" : "sample-chip";
      const [r, g, b] = s.peak_rgb.map((v) => Math.round(v * 255));
      const dot = document.createElement("span");
      dot.className = "sample-dot";
      dot.style.background = `rgb(${r},${g},${b})`;

      const txt = document.createElement("span");
      txt.textContent = labelText;

      const rm = document.createElement("button");
      rm.className = "sample-remove";
      rm.title = t("sample_remove_tip");
      rm.textContent = "×";
      rm.addEventListener("click", () => removeSample(s.id));

      chip.append(dot, txt, rm);
      wrap.appendChild(chip);
    };

    state.samples.forEach((s, i) => addChip(s, `#${i + 1} · ${s.est_area_px}px`, false));
    state.negativeSamples.forEach((s, i) => addChip(s, `−#${i + 1} · ${s.est_area_px}px`, true));

    $("btn-heal").textContent = hasPos ? t("btn_heal_matched") : t("btn_heal");
    syncEyedropperDrawer();
  }

  async function addEyedropperSample(nx, ny, exactNoSnap = false, negative = false) {
    if (!state.sessionId) return;
    setStatus(t("status_sampling"));
    // Tight zoom-aware snap: ~4 screen pixels max, or 0 when Alt is held for exact pixel click
    const snapRadiusPrev = exactNoSnap
      ? 0
      : Math.max(1, Math.min(8, Math.round(4.5 / Math.max(0.25, state.zoom))));
    try {
      const res = await fetch(`/api/session/${state.sessionId}/sample`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ nx, ny, snap_radius_px: snapRadiusPrev, negative: !!negative }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || t("err_sampling"));
      }
      const data = await res.json();
      state.samples = data.samples || [];
      state.negativeSamples = data.negative_samples || [];
      renderSampleChips();
      setViewMode("mask");
      await requestMaskUpdate();
      if (negative) {
        setStatus(
          state.samples.length
            ? t("status_neg_sampled", { n: state.negativeSamples.length })
            : t("status_neg_only_hint")
        );
      } else {
        const s = data.sample;
        setStatus(
          t("status_sampled", {
            n: state.samples.length,
            area: s.est_area_px,
            contrast: Math.round(s.delta_luma * 100),
          })
        );
      }
    } catch (err) {
      setStatus(formatErr(err.message));
    }
  }

  async function removeSample(sampleId) {
    if (!state.sessionId) return;
    const res = await fetch(`/api/session/${state.sessionId}/samples/${encodeURIComponent(sampleId)}`, {
      method: "DELETE",
    });
    if (!res.ok) return;
    const data = await res.json();
    state.samples = data.samples || [];
    state.negativeSamples = data.negative_samples || [];
    renderSampleChips();
    await requestMaskUpdate();
    const totalCount = state.samples.length + state.negativeSamples.length;
    setStatus(
      totalCount
        ? t("status_samples_updated", { n: totalCount })
        : t("status_samples_cleared")
    );
  }

  $("btn-clear-samples").addEventListener("click", async (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (!state.sessionId) return;
    await fetch(`/api/session/${state.sessionId}/samples/clear`, { method: "POST" }).catch(() => {});
    state.samples = [];
    state.negativeSamples = [];
    renderSampleChips();
    setViewMode("mask");
    await requestMaskUpdate();
    setStatus(t("status_samples_cleared"));
  });

  $("chk-combine-auto").addEventListener("change", () => scheduleMaskUpdate(20, true));

  // ---------- Status & Model Download ----------
  async function refreshStatus() {
    try {
      const res = await fetch("/api/status");
      const data = await res.json();
      state.lamaAvailable = !!data.lama_available;
      state.subjectProtectAvailable = !!data.subject_protect_available;
      state.gpuActive = !!data.gpu_active;
      state.gpuDevice = data.gpu_device || "";
      state.ortProvider = data.ort_provider || "CPUExecutionProvider";
      renderAccelStatus();
      $("btn-auto-protect").disabled = !state.sessionId || !state.subjectProtectAvailable || state.autoProtectBusy;
      state.donateUploadConfigured = !!data.donate_upload_configured;
      state.feedbackRemoteConfigured = !!data.feedback_remote_configured;
      state.feedbackFormUrl = data.feedback_form_url || "";
      if (data.app_version) {
        const verStr = `v${data.app_version}`;
        $("about-version").textContent = verStr;
        $("about-version-pill").textContent = verStr;
        $("top-version-label").textContent = verStr;
      }

      const sel = $("detector-select");
      const prev = sel.value;
      sel.innerHTML = "";
      for (const d of data.detectors || []) {
        const opt = document.createElement("option");
        opt.value = d.id;
        opt.textContent = d.kind === "classical" ? t("det_classical") : d.label;
        sel.appendChild(opt);
      }
      if ([...sel.options].some((o) => o.value === prev)) {
        sel.value = prev;
      }

      const banner = $("lama-banner");
      if (state.lamaAvailable) {
        banner.classList.add("hidden");
        if (state.downloadPoll) {
          clearInterval(state.downloadPoll);
          state.downloadPoll = null;
        }
      } else {
        banner.classList.remove("hidden");
        if (data.downloading) {
          $("download-progress").classList.remove("hidden");
          $("btn-download-lama").disabled = true;
          const pct = data.total_bytes > 0 ? Math.min(100, (100 * data.downloaded_bytes) / data.total_bytes) : 0;
          $("download-fill").style.width = `${pct.toFixed(1)}%`;
          $("download-label").textContent =
            data.total_bytes > 0
              ? `${(data.downloaded_bytes / 1e6).toFixed(1)} / ${(data.total_bytes / 1e6).toFixed(1)} MB (${pct.toFixed(0)}%)`
              : t("dl_connecting");
        } else {
          $("btn-download-lama").disabled = false;
          if (data.download_error) {
            $("download-progress").classList.remove("hidden");
            $("download-label").textContent = formatErr(data.download_error);
          }
        }
      }
    } catch (err) {
      console.error(err);
    }
  }

  $("btn-download-lama").addEventListener("click", async () => {
    $("btn-download-lama").disabled = true;
    $("download-progress").classList.remove("hidden");
    $("download-label").textContent = t("dl_starting");
    await fetch("/api/model/download", { method: "POST" });
    if (!state.downloadPoll) {
      state.downloadPoll = setInterval(refreshStatus, 600);
    }
  });

  // ---------- File Upload & Native Local File Open ----------
  function hasNativeBridge() {
    return !!(window.pywebview && window.pywebview.api);
  }

  async function applyLoadedSession(data, { launchedFromArg = false } = {}) {
    stopHealPolling();
    stopAutoProtectPolling();
    state.autoProtectBusy = false;
    state.donateBusy = false;
    state.resultDonated = false;
    state.sessionId = data.session_id;
    state.filename = data.filename;
    state.sourcePath = data.source_path || "";
    state.sourceDir = data.source_dir || "";
    state.launchedFromArg = !!(launchedFromArg && state.sourcePath);
    const isLrEditName = /-edit(?:-\d+)?\.[^.]+$/i.test(state.filename || "");
    $("chk-save-inplace").checked = state.launchedFromArg && isLrEditName;
    state.detectedOwner = data.detected_owner || "";
    state.imgW = data.width;
    state.imgH = data.height;
    state.bitDepth = data.bit_depth;
    state.imgFormat = data.format;
    state.prevW = data.preview_width;
    state.prevH = data.preview_height;
    state.cleanedImg = null;
    state.maskImg = null;
    state.lastMaskAlpha = null;
    state.speckFinderActive = false;
    state.speckCacheKey = "";
    $("btn-speck-finder").classList.remove("active");
    clearLasso();
    state.history = [];
    state.redoHistory = [];
    state.canPostUndo = false;
    state.canPostRedo = false;
    state.postEditBusy = false;
    state.samples = [];
    state.negativeSamples = [];
    renderSampleChips();

    state.protectCanvas.width = state.prevW;
    state.protectCanvas.height = state.prevH;
    state.addCanvas.width = state.prevW;
    state.addCanvas.height = state.prevH;
    state.blobExcludeCanvas.width = state.prevW;
    state.blobExcludeCanvas.height = state.prevH;
    state.mergedProtectCanvas.width = state.prevW;
    state.mergedProtectCanvas.height = state.prevH;
    state.maskReadCanvas.width = state.prevW;
    state.maskReadCanvas.height = state.prevH;
    state.liveStrokeCanvas.width = state.prevW;
    state.liveStrokeCanvas.height = state.prevH;
    state.liveStrokeCompCanvas.width = state.prevW;
    state.liveStrokeCompCanvas.height = state.prevH;
    state.protectCanvas.getContext("2d").clearRect(0, 0, state.prevW, state.prevH);
    state.addCanvas.getContext("2d").clearRect(0, 0, state.prevW, state.prevH);
    state.blobExcludeCanvas.getContext("2d").clearRect(0, 0, state.prevW, state.prevH);
    clearLiveStroke();

    state.origImg = await loadImg(data.original_url);
    state.maskBaseImg = state.origImg;
    state.passCount = 1;
    state.protectEnabled = true;

    $("dropzone").classList.add("hidden");
    stage.classList.remove("hidden");
    $("btn-heal").disabled = false;
    $("btn-auto-protect").disabled = !state.subjectProtectAvailable;
    syncProtectMaskControls();
    $("post-pass-row").classList.add("hidden");
    $("btn-export").disabled = true;
    $("btn-export-mask").disabled = false;
    syncDonateButtons();
    renderPhotoMeta();
    state.lastHealSec = null;
    $("stat-time").textContent = "—";

    resizeCanvas();
    fitToView();
    syncPostCleanTools();
    setViewMode("mask");
    syncFooterDock();
    syncUndoRedoButtons();
    await requestMaskUpdate();
    setStatus(t("status_scanned", { name: data.filename, ms: data.detect_ms }));
  }

  async function openLocalPath(filePath, { launchedFromArg = false } = {}) {
    if (!filePath) return;
    const baseName = String(filePath).split(/[\\/]/).pop() || filePath;
    setBusy(true, t("busy_loading", { name: baseName }));
    setStatus(t("status_uploading", { name: baseName }));
    try {
      const res = await fetch("/api/open-local", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: filePath, detector: $("detector-select").value }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || t("err_open_local"));
      }
      const data = await res.json();
      await applyLoadedSession(data, { launchedFromArg });
      refreshRecentFiles();
    } catch (err) {
      await showAppAlert(err.message);
      setStatus(formatErr(err.message));
    } finally {
      setBusy(false);
    }
  }

  window.__girgirOpenLocalPath = (path, opts) => {
    openLocalPath(path, opts || {});
  };

  // ---------- Recent Photos Dropdown ----------
  function closeRecentDropdown() {
    $("recent-dropdown").classList.add("hidden");
    $("btn-recent-toggle").setAttribute("aria-expanded", "false");
  }

  function renderRecentFiles(items) {
    state.recentItems = Array.isArray(items) ? items : [];
    const listEl = $("recent-list");
    const emptyEl = $("recent-empty");
    const clearBtn = $("btn-clear-recent");
    listEl.innerHTML = "";
    const hasItems = state.recentItems.length > 0;
    emptyEl.classList.toggle("hidden", hasItems);
    clearBtn.classList.toggle("hidden", !hasItems);
    if (!hasItems) return;

    for (const item of state.recentItems) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "recent-item";
      btn.setAttribute("role", "menuitem");
      btn.title = item.path || "";

      if (item.thumb_b64) {
        const img = document.createElement("img");
        img.className = "recent-thumb";
        img.src = item.thumb_b64;
        img.alt = "";
        btn.appendChild(img);
      } else {
        const ph = document.createElement("div");
        ph.className = "recent-thumb";
        btn.appendChild(ph);
      }

      const meta = document.createElement("div");
      meta.className = "recent-meta";
      const name = document.createElement("div");
      name.className = "recent-name";
      name.textContent = item.filename || item.path || "";
      const sub = document.createElement("div");
      sub.className = "recent-sub";
      const dim = item.width && item.height ? `${item.width}×${item.height}` : "";
      const fmt = item.format ? `${item.bit_depth ? item.bit_depth + "-bit " : ""}${item.format}` : "";
      const folder = item.parent_dir || "";
      sub.textContent = [fmt, dim, folder].filter(Boolean).join(" · ");
      meta.append(name, sub);
      btn.appendChild(meta);

      btn.addEventListener("click", () => {
        closeRecentDropdown();
        openLocalPath(item.path);
      });
      listEl.appendChild(btn);
    }
  }

  async function refreshRecentFiles() {
    try {
      const res = await fetch("/api/recent-files");
      if (!res.ok) return;
      const data = await res.json();
      renderRecentFiles(data.items || []);
    } catch {
      // Ignore offline/transient error
    }
  }

  $("btn-recent-toggle").addEventListener("click", async (e) => {
    e.stopPropagation();
    const dd = $("recent-dropdown");
    const willOpen = dd.classList.contains("hidden");
    if (willOpen) {
      await refreshRecentFiles();
      dd.classList.remove("hidden");
      $("btn-recent-toggle").setAttribute("aria-expanded", "true");
    } else {
      closeRecentDropdown();
    }
  });

  $("btn-clear-recent").addEventListener("click", async (e) => {
    e.stopPropagation();
    await fetch("/api/recent-files/clear", { method: "POST" }).catch(() => {});
    renderRecentFiles([]);
  });

  document.addEventListener("click", (e) => {
    if (!$("recent-dropdown").classList.contains("hidden")) {
      if (!e.target.closest(".open-split-wrap")) {
        closeRecentDropdown();
      }
    }
  });

  async function triggerOpenPhoto() {
    closeRecentDropdown();
    if (hasNativeBridge() && typeof window.pywebview.api.pick_open_photo === "function") {
      try {
        const chosen = await window.pywebview.api.pick_open_photo(state.sourceDir || "");
        if (chosen) {
          await openLocalPath(chosen);
        }
      } catch (err) {
        console.error(err);
        setStatus(formatErr(err.message || t("err_open_local")));
      }
      return;
    }
    $("file-input").click();
  }

  async function uploadFile(file) {
    if (!file) return;
    setBusy(true, t("busy_loading", { name: file.name }));
    setStatus(t("status_uploading", { name: file.name }));
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("detector", $("detector-select").value);
      const res = await fetch("/api/upload", { method: "POST", body: fd });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || t("err_upload"));
      }
      const data = await res.json();
      await applyLoadedSession(data);
    } catch (err) {
      await showAppAlert(err.message);
      setStatus(formatErr(err.message));
    } finally {
      setBusy(false);
    }
  }

  async function maybeNativeOpenDialog(e) {
    if (!hasNativeBridge() || typeof window.pywebview.api.pick_open_photo !== "function") {
      return;
    }
    e.preventDefault();
    try {
      const chosen = await window.pywebview.api.pick_open_photo(state.sourceDir || "");
      if (chosen) {
        await openLocalPath(chosen);
      }
    } catch (err) {
      console.error(err);
      setStatus(formatErr(err.message || t("err_open_local")));
    }
  }

  $("btn-open-photo-top").addEventListener("click", maybeNativeOpenDialog);
  $("btn-open-photo-drop").addEventListener("click", maybeNativeOpenDialog);

  function loadImg(url) {
    return new Promise((resolve, reject) => {
      const im = new Image();
      im.onload = () => resolve(im);
      im.onerror = () => reject(new Error(t("err_img_load")));
      im.src = url;
    });
  }

  $("file-input").addEventListener("change", (e) => {
    if (e.target.files[0]) uploadFile(e.target.files[0]);
    e.target.value = "";
  });
  $("file-input-center").addEventListener("change", (e) => {
    if (e.target.files[0]) uploadFile(e.target.files[0]);
    e.target.value = "";
  });

  viewport.addEventListener("dragover", (e) => {
    e.preventDefault();
    viewport.classList.add("dragover");
  });
  viewport.addEventListener("dragleave", () => viewport.classList.remove("dragover"));
  viewport.addEventListener("drop", (e) => {
    e.preventDefault();
    viewport.classList.remove("dragover");
    const file = e.dataTransfer.files[0];
    if (!file) return;
    uploadFile(file);
  });

  // ---------- Params & Live Mask Fetching ----------
  function buildMergedProtectB64() {
    const hasProtect = state.protectEnabled && canvasHasPixels(state.protectCanvas);
    const hasBlobExcl = canvasHasPixels(state.blobExcludeCanvas);
    if (!hasProtect && !hasBlobExcl) return null;
    if (hasProtect && !hasBlobExcl) return state.protectCanvas.toDataURL("image/png");
    if (!hasProtect && hasBlobExcl) return state.blobExcludeCanvas.toDataURL("image/png");
    const mc = state.mergedProtectCanvas;
    if (mc.width !== state.prevW || mc.height !== state.prevH) {
      mc.width = state.prevW;
      mc.height = state.prevH;
    }
    const mg = mc.getContext("2d");
    mg.clearRect(0, 0, mc.width, mc.height);
    mg.drawImage(state.protectCanvas, 0, 0);
    mg.drawImage(state.blobExcludeCanvas, 0, 0);
    return mc.toDataURL("image/png");
  }

  function collectMaskPayload() {
    const hasAdd = canvasHasPixels(state.addCanvas);
    return {
      sensitivity: parseFloat($("sensitivity").value),
      min_spot_area: parseInt($("min-area").value, 10),
      max_spot_area: parseInt($("max-area").value, 10),
      roundness: parseFloat($("roundness").value),
      max_bg_brightness: parseFloat($("max-bg").value),
      halo_px: parseInt($("halo-px").value, 10),
      adaptive_halo: true,
      protect_mask_b64: buildMergedProtectB64(),
      add_mask_b64: hasAdd ? state.addCanvas.toDataURL("image/png") : null,
      use_eyedropper: state.samples.length > 0,
      eyedropper_combine_auto: $("chk-combine-auto").checked,
      eyedropper_tolerance: parseFloat($("sample-tolerance").value),
    };
  }

  function canvasHasPixels(c) {
    if (!c.width || !c.height) return false;
    const data = c.getContext("2d", { willReadFrequently: true }).getImageData(0, 0, c.width, c.height).data;
    for (let i = 3; i < data.length; i += 4) {
      if (data[i] > 10) return true;
    }
    return false;
  }

  function updateCoverageWarning(covPct) {
    state.lastCoveragePct = covPct;
    const box = $("coverage-warning");
    if (covPct >= 8.0 && state.viewMode === "mask") {
      box.classList.remove("hidden");
      box.textContent = t("warn_coverage", { pct: covPct.toFixed(1) });
    } else {
      box.classList.add("hidden");
    }
  }

  function scheduleMaskUpdate(delayMs = 55, switchToMaskView = false) {
    if (!state.sessionId) return;
    if (switchToMaskView && state.viewMode !== "mask") {
      setViewMode("mask");
    }
    if (state.maskTimer) clearTimeout(state.maskTimer);
    state.maskTimer = setTimeout(requestMaskUpdate, delayMs);
  }

  async function requestMaskUpdate() {
    if (!state.sessionId) return;
    if (state.maskAbort) state.maskAbort.abort();
    state.maskAbort = new AbortController();

    try {
      const payload = collectMaskPayload();
      const res = await fetch(`/api/session/${state.sessionId}/mask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: state.maskAbort.signal,
      });
      if (!res.ok) return;
      const spots = res.headers.get("X-Spot-Count") || "0";
      const cov = parseFloat(res.headers.get("X-Coverage-Pct") || "0");
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const im = await loadImg(url);
      URL.revokeObjectURL(url);

      state.maskImg = im;
      rebuildMaskTintCanvas();
      // Cache preview alpha map for instant Alt+Click connected-component blob removal
      if (state.prevW > 0 && state.prevH > 0) {
        const rc = state.maskReadCanvas;
        if (rc.width !== state.prevW || rc.height !== state.prevH) {
          rc.width = state.prevW;
          rc.height = state.prevH;
        }
        const rg = rc.getContext("2d", { willReadFrequently: true });
        rg.clearRect(0, 0, state.prevW, state.prevH);
        rg.drawImage(im, 0, 0, state.prevW, state.prevH);
        const rgba = rg.getImageData(0, 0, state.prevW, state.prevH).data;
        const alpha = new Uint8Array(state.prevW * state.prevH);
        for (let i = 0, j = 3; i < alpha.length; i++, j += 4) {
          alpha[i] = rgba[j];
        }
        state.lastMaskAlpha = alpha;
      }
      $("stat-spots").textContent = spots;
      $("stat-coverage").textContent = `${cov}%`;
      updateCoverageWarning(cov);
      render();
    } catch (err) {
      if (err.name !== "AbortError") console.error(err);
    }
  }

  // ---------- Async Healing with Live Progress & Cancel ----------
  function stopHealPolling() {
    if (state.healPoll) {
      clearInterval(state.healPoll);
      state.healPoll = null;
    }
  }

  $("btn-cancel-heal").addEventListener("click", async () => {
    if (!state.sessionId) return;
    $("btn-cancel-heal").disabled = true;
    $("busy-text").textContent = t("busy_cancelling");
    await fetch(`/api/session/${state.sessionId}/heal/cancel`, { method: "POST" }).catch(() => {});
  });

  $("btn-heal").addEventListener("click", async () => {
    if (!state.sessionId) return;

    if (state.lastCoveragePct >= 15.0) {
      const ok = await showAppConfirm(
        t("confirm_huge_mask", { pct: state.lastCoveragePct.toFixed(1) }),
        { title: t("dialog_warn_title"), okLabel: t("btn_continue") }
      );
      if (!ok) {
        setViewMode("mask");
        return;
      }
    }

    const method = $("healer-select").value;
    $("btn-cancel-heal").disabled = false;
    setBusy(true, t("busy_healing"), { showProgress: true, cancellable: true });

    try {
      const payload = {
        ...collectMaskPayload(),
        method,
        grain_match: parseInt($("grain-match").value, 10) / 100.0,
        feather_sigma: 1.4,
      };
      const startRes = await fetch(`/api/session/${state.sessionId}/heal/start`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!startRes.ok) {
        const err = await startRes.json().catch(() => ({ detail: startRes.statusText }));
        throw new Error(err.detail || t("err_heal_start"));
      }

      stopHealPolling();
      state.healPoll = setInterval(async () => {
        try {
          const stRes = await fetch(`/api/session/${state.sessionId}/heal/status`);
          if (!stRes.ok) return;
          const st = await stRes.json();

          if (st.state === "running") {
            $("busy-text").textContent = translateHealStage(st.stage);
            const pct = st.total > 0 ? Math.min(100, Math.round((100 * st.current) / st.total)) : 8;
            $("heal-progress-fill").style.width = `${pct}%`;
            $("heal-progress-sub").textContent =
              st.total > 0
                ? t("progress_patch", { cur: st.current, tot: st.total, s: st.elapsed_s })
                : t("progress_elapsed", { s: st.elapsed_s });
            return;
          }

          stopHealPolling();
          if (st.state === "done" && st.result) {
            const data = st.result;
            state.cleanedImg = await loadImg(data.cleaned_url);
            state.speckCacheKey = "";
            state.canPostUndo = !!data.can_undo;
            state.canPostRedo = !!data.can_redo;
            state.resultDonated = false;
            clearLiveStroke();
            $("btn-export").disabled = false;
            syncDonateButtons();
            $("post-pass-row").classList.remove("hidden");
            $("stat-spots").textContent = data.spots_detected;
            $("stat-coverage").textContent = `${data.coverage_pct}%`;
            state.lastHealSec = data.heal_s;
            $("stat-time").textContent = `${data.heal_s}${t("unit_sec")}`;
            syncPostCleanTools();
            setViewMode("split");
            syncFooterDock();
            setBusy(false);
            setStatus(
              t("status_healed", {
                spots: data.spots_detected,
                telea: data.telea_patches,
                lama: data.lama_patches,
                s: data.heal_s,
              })
            );
          } else if (st.state === "cancelled") {
            setBusy(false);
            setViewMode("mask");
            setStatus(t("status_cancelled"));
          } else if (st.state === "error") {
            setBusy(false);
            const errMsg = st.error || t("err_heal_failed");
            showAppAlert(errMsg);
            setStatus(formatErr(errMsg));
          }
        } catch (err) {
          console.error(err);
        }
      }, 350);
    } catch (err) {
      stopHealPolling();
      setBusy(false);
      await showAppAlert(err.message);
      setStatus(formatErr(err.message));
    }
  });

  // ---------- Revert / Discard Heal ----------
  $("btn-revert").addEventListener("click", async () => {
    if (!state.sessionId) return;
    await fetch(`/api/session/${state.sessionId}/revert`, { method: "POST" }).catch(() => {});
    state.cleanedImg = null;
    state.speckFinderActive = false;
    state.speckCacheKey = "";
    $("btn-speck-finder").classList.remove("active");
    state.canPostUndo = false;
    state.canPostRedo = false;
    state.resultDonated = false;
    clearLiveStroke();
    $("btn-export").disabled = true;
    syncDonateButtons();
    $("post-pass-row").classList.add("hidden");
    state.lastHealSec = null;
    $("stat-time").textContent = "—";
    syncPostCleanTools();
    setViewMode("mask");
    syncFooterDock();
    syncUndoRedoButtons();
    await requestMaskUpdate();
    setStatus(t("status_reverted"));
  });

  // ---------- 2nd-Pass Iterative Clean ----------
  $("btn-second-pass").addEventListener("click", async () => {
    if (!state.sessionId || !state.cleanedImg) return;
    const det = $("detector-select").value;
    setBusy(true, t("busy_second_pass"));
    try {
      const res = await fetch(
        `/api/session/${state.sessionId}/commit-pass?detector=${encodeURIComponent(det)}`,
        { method: "POST" }
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || t("err_second_pass"));
      }
      const data = await res.json();
      state.maskBaseImg = await loadImg(data.working_url);
      state.passCount = data.pass_count || state.passCount + 1;
      state.cleanedImg = null;
      state.samples = [];
      state.negativeSamples = [];
      renderSampleChips();
      syncEyedropperDrawer();
      state.addCanvas.getContext("2d").clearRect(0, 0, state.prevW, state.prevH);
      state.blobExcludeCanvas.getContext("2d").clearRect(0, 0, state.prevW, state.prevH);
      state.speckFinderActive = false;
      state.speckCacheKey = "";
      $("btn-speck-finder").classList.remove("active");
      state.canPostUndo = false;
      state.canPostRedo = false;
      state.resultDonated = false;
      clearLiveStroke();
      $("btn-export").disabled = true;
      syncDonateButtons();
      $("post-pass-row").classList.add("hidden");
      state.lastHealSec = null;
      $("stat-time").textContent = "—";
      syncPostCleanTools();
      setViewMode("mask");
      syncFooterDock();
      syncUndoRedoButtons();
      syncProtectMaskControls();
      await requestMaskUpdate();
      setStatus(t("status_second_pass", { n: state.passCount, ms: data.detect_ms }));
    } catch (err) {
      await showAppAlert(err.message);
      setStatus(formatErr(err.message));
    } finally {
      setBusy(false);
    }
  });

  // ---------- Export (Native Save As + Browser Fallback) ----------
  function defaultSaveExtension(fmt) {
    if (fmt === "tiff16") return ".tif";
    if (fmt === "png16" || fmt === "png") return ".png";
    if (fmt === "jpeg") return ".jpg";
    const m = (state.filename || "").match(/\.[^.]+$/);
    return m ? m[0].toLowerCase() : ".tif";
  }

  async function triggerExport({ forceSaveAs = false } = {}) {
    if (!state.sessionId || !state.cleanedImg) return;
    const roundtripAvail = !!(state.launchedFromArg && state.sourcePath);
    if (!forceSaveAs && roundtripAvail && $("chk-save-inplace").checked) {
      setStatus(t("status_saving_inplace"));
      try {
        const res = await fetch(`/api/session/${state.sessionId}/save-inplace`, { method: "POST" });
        if (!res.ok) {
          const err = await res.json().catch(() => ({ detail: res.statusText }));
          throw new Error(err.detail || t("err_save_local"));
        }
        const saved = await res.json();
        setStatus(t("status_saved_inplace", { path: saved.path || state.sourcePath }));
        if (state.shareTrainingEnabled && !state.resultDonated && !state.donateBusy) {
          openDonateModal({ precheckConsent: true });
        }
      } catch (err) {
        await showAppAlert(err.message);
        setStatus(formatErr(err.message));
      }
      return;
    }

    const fmt = $("export-fmt").value;

    if (hasNativeBridge() && typeof window.pywebview.api.pick_save_photo === "function") {
      const stem = (state.filename || "photo").replace(/\.[^.]+$/, "") || "photo";
      const suggestedName = `${stem}_cleaned${defaultSaveExtension(fmt)}`;
      let targetPath = null;
      try {
        targetPath = await window.pywebview.api.pick_save_photo(
          state.sourceDir || "",
          suggestedName,
          fmt
        );
      } catch (err) {
        console.error(err);
        setStatus(formatErr(err.message || t("err_save_local")));
      }
      if (!targetPath) return;

      setStatus(t("status_exporting", { fmt }));
      try {
        const res = await fetch(`/api/session/${state.sessionId}/save-local`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: targetPath, fmt, quality: 95 }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({ detail: res.statusText }));
          throw new Error(err.detail || t("err_save_local"));
        }
        const saved = await res.json();
        setStatus(t("status_saved_local", { path: saved.path || targetPath }));
        if (state.shareTrainingEnabled && !state.resultDonated && !state.donateBusy) {
          openDonateModal({ precheckConsent: true });
        }
      } catch (err) {
        await showAppAlert(err.message);
        setStatus(formatErr(err.message));
      }
      return;
    }

    const exportUrl = `/api/session/${state.sessionId}/export?fmt=${encodeURIComponent(fmt)}&quality=95`;
    const a = document.createElement("a");
    a.href = exportUrl;
    a.download = "";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setStatus(t("status_exporting", { fmt }));

    if (state.shareTrainingEnabled && !state.resultDonated && !state.donateBusy) {
      openDonateModal({ precheckConsent: true });
    }
  }

  $("btn-export").addEventListener("click", () => triggerExport());
  $("chk-save-inplace").addEventListener("change", () => syncFooterDock());

  // ---------- First-Launch Notice & Always-Available Consent Toggle ----------
  function setShareTrainingConsent(enabled, announce = false) {
    state.shareTrainingEnabled = !!enabled;
    localStorage.setItem("girgir_share_training", state.shareTrainingEnabled ? "true" : "false");
    $("chk-share-training").checked = state.shareTrainingEnabled;
    $("chk-welcome-share").checked = state.shareTrainingEnabled;
    if (announce) {
      setStatus(state.shareTrainingEnabled ? t("status_share_on") : t("status_share_off"));
    }
  }

  function openWelcomeConsentModal() {
    $("chk-welcome-share").checked = state.shareTrainingEnabled;
    $("welcome-consent-modal").classList.remove("hidden");
  }

  function showMlSupportToast() {
    $("ml-support-toast").classList.remove("hidden");
  }

  function dismissMlSupportToast() {
    $("ml-support-toast").classList.add("hidden");
  }

  $("btn-ml-toast-close").addEventListener("click", dismissMlSupportToast);
  $("btn-ml-toast-dismiss").addEventListener("click", dismissMlSupportToast);
  $("btn-ml-toast-share").addEventListener("click", () => {
    dismissMlSupportToast();
    $("btn-open-external").click();
  });

  function closeWelcomeConsentModal(acceptedChoice) {
    setShareTrainingConsent(acceptedChoice, true);
    localStorage.setItem("girgir_onboarding_seen", "1");
    $("welcome-consent-modal").classList.add("hidden");
    setTimeout(showMlSupportToast, 400);
  }

  $("chk-share-training").addEventListener("change", (e) => {
    setShareTrainingConsent(e.target.checked, true);
  });

  $("btn-share-info").addEventListener("click", openWelcomeConsentModal);

  $("btn-welcome-continue").addEventListener("click", () => {
    closeWelcomeConsentModal($("chk-welcome-share").checked);
  });

  $("btn-welcome-optout").addEventListener("click", () => {
    closeWelcomeConsentModal(false);
  });

  // ---------- In-App Feedback Modal ----------
  $("btn-open-feedback").addEventListener("click", () => {
    $("fb-status").classList.add("hidden");
    const hasPhoto = !!state.sessionId;
    $("fb-attach-photo").disabled = !hasPhoto;
    $("fb-attach-photo").checked = false;
    const formLink = $("fb-form-link");
    if (state.feedbackFormUrl) {
      formLink.href = state.feedbackFormUrl;
      formLink.classList.remove("hidden");
    } else {
      formLink.classList.add("hidden");
    }
    $("btn-fb-send").disabled = false;
    $("feedback-modal").classList.remove("hidden");
    $("fb-message").focus();
  });

  $("btn-close-feedback").addEventListener("click", () => $("feedback-modal").classList.add("hidden"));
  $("feedback-modal").addEventListener("click", (e) => {
    if (e.target === $("feedback-modal")) $("feedback-modal").classList.add("hidden");
  });

  $("btn-fb-send").addEventListener("click", async () => {
    const msg = $("fb-message").value.trim();
    const st = $("fb-status");
    if (msg.length < 3) {
      st.classList.remove("hidden");
      st.textContent = t("fb_err_short");
      return;
    }

    $("btn-fb-send").disabled = true;
    st.classList.remove("hidden");
    st.textContent = t("fb_sending");

    try {
      const payload = {
        ...collectMaskPayload(),
        session_id: state.sessionId,
        category: $("fb-category").value,
        message: msg,
        contact: $("fb-contact").value.trim(),
        attach_photo: $("fb-attach-photo").checked && !!state.sessionId,
        include_diagnostics: $("fb-include-diag").checked,
        lang: window.I18N.getLang(),
        healer: $("healer-select").value,
      };
      const res = await fetch("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || t("err_feedback"));
      }
      const data = await res.json();
      $("fb-message").value = "";
      if (data.status === "sent") {
        st.textContent = t("fb_sent_ok");
        setStatus(t("fb_sent_ok"));
      } else if (data.status === "saved_local_offline") {
        st.textContent = t("fb_saved_offline", { path: data.path });
      } else {
        st.textContent = t("fb_saved_local", { path: data.path });
      }
    } catch (err) {
      st.textContent = formatErr(err.message);
    } finally {
      $("btn-fb-send").disabled = false;
    }
  });

  $("btn-export-mask").addEventListener("click", async () => {
    if (!state.sessionId) return;
    const stem = state.filename.replace(/\.[^.]+$/, "") || "photo";

    if (hasNativeBridge() && typeof window.pywebview.api.pick_save_mask === "function") {
      let targetPath = null;
      try {
        targetPath = await window.pywebview.api.pick_save_mask(state.sourceDir || "", `${stem}_mask.png`);
      } catch (err) {
        console.error(err);
        setStatus(formatErr(err.message || t("err_save_local")));
      }
      if (!targetPath) return;

      setStatus(t("status_exporting_mask"));
      try {
        const res = await fetch(`/api/session/${state.sessionId}/save-mask-local`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...collectMaskPayload(), path: targetPath }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({ detail: res.statusText }));
          throw new Error(err.detail || t("err_save_local"));
        }
        const saved = await res.json();
        setStatus(t("status_saved_local", { path: saved.path || targetPath }));
      } catch (err) {
        await showAppAlert(err.message);
        setStatus(formatErr(err.message));
      }
      return;
    }

    setStatus(t("status_exporting_mask"));
    const res = await fetch(`/api/session/${state.sessionId}/export-mask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectMaskPayload()),
    });
    if (!res.ok) return;
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${stem}_mask.png`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    setStatus(t("status_mask_saved", { name: stem }));
  });

  // ---------- Opt-In Training Donation Modal ----------
  function syncAttributionControls(prefix) {
    const isAnon = $(`${prefix}-anon-yes`).checked;
    $(`${prefix}-name-wrap`).classList.toggle("hidden", isAnon);
    state.contribAnonymous = isAnon;
    localStorage.setItem("girgir_contrib_anon", isAnon ? "true" : "false");
  }

  function hydrateAttributionControls(prefix, detectedOwner = "") {
    $(`${prefix}-anon-yes`).checked = state.contribAnonymous;
    $(`${prefix}-anon-no`).checked = !state.contribAnonymous;
    const nameInput = $(`${prefix}-contrib-name`);
    if (!nameInput.value.trim()) {
      nameInput.value = state.contribName || detectedOwner || "";
    }
    syncAttributionControls(prefix);
  }

  function syncDonateButtons() {
    const consented = $("donate-consent").checked;
    $("btn-donate-upload").disabled =
      state.donateBusy || state.resultDonated || !(consented && state.donateUploadConfigured);
    const openBtn = $("btn-open-donate");
    if (openBtn) {
      openBtn.disabled = !state.sessionId || state.donateBusy || state.resultDonated;
    }
  }

  function openDonateModal({ precheckConsent = false } = {}) {
    if (!state.sessionId || state.donateBusy) return;
    if (state.resultDonated) {
      setStatus(t("donate_already_sent"));
      return;
    }
    $("donate-consent").checked = !!precheckConsent;
    const hasAfter = !!(state.cleanedImg || state.passCount > 1);
    $("donate-include-after").disabled = !hasAfter;
    $("donate-include-after").checked = hasAfter;
    const mpNote = $("donate-multipass-note");
    if (state.passCount > 1) {
      mpNote.textContent = t("donate_multipass_note", { n: state.passCount });
      mpNote.classList.remove("hidden");
    } else {
      mpNote.textContent = "";
      mpNote.classList.add("hidden");
    }
    hydrateAttributionControls("donate", state.detectedOwner);
    const fb = $("donate-feedback");
    if (!state.donateUploadConfigured) {
      fb.classList.remove("hidden");
      fb.textContent = t("donate_no_endpoint");
    } else {
      fb.classList.add("hidden");
    }
    syncDonateButtons();
    $("donate-modal").classList.remove("hidden");
  }

  $("donate-anon-yes").addEventListener("change", () => syncAttributionControls("donate"));
  $("donate-anon-no").addEventListener("change", () => syncAttributionControls("donate"));
  $("donate-contrib-name").addEventListener("input", (e) => {
    state.contribName = e.target.value.trim();
    localStorage.setItem("girgir_contrib_name", state.contribName);
  });
  $("btn-donate-view-thanks").addEventListener("click", () => {
    $("donate-modal").classList.add("hidden");
    openAboutModal("thanks");
  });

  $("btn-open-donate").addEventListener("click", () => {
    openDonateModal({ precheckConsent: state.shareTrainingEnabled });
  });

  $("btn-close-donate").addEventListener("click", () => $("donate-modal").classList.add("hidden"));
  $("donate-modal").addEventListener("click", (e) => {
    if (e.target === $("donate-modal")) $("donate-modal").classList.add("hidden");
  });
  $("donate-consent").addEventListener("change", syncDonateButtons);

  function collectTrickyElements(containerId) {
    const el = $(containerId);
    if (!el) return [];
    return [...el.querySelectorAll('input[type="checkbox"]:checked')].map((cb) => cb.value);
  }

  function clearTrickyElements(containerId) {
    const el = $(containerId);
    if (!el) return;
    el.querySelectorAll('input[type="checkbox"]').forEach((cb) => {
      cb.checked = false;
    });
  }

  async function submitDonation() {
    if (
      !state.sessionId ||
      state.donateBusy ||
      state.resultDonated ||
      !$("donate-consent").checked ||
      !state.donateUploadConfigured
    ) {
      return;
    }
    const sid = state.sessionId;
    state.donateBusy = true;
    state.resultDonated = true;
    syncDonateButtons();
    const isAnon = $("donate-anon-yes").checked;
    const contribName = isAnon ? "" : $("donate-contrib-name").value.trim();
    // Hide the modal immediately so the user cannot accidentally double-submit
    $("donate-modal").classList.add("hidden");
    setStatus(isAnon ? t("donate_scrubbing_anon") : t("donate_scrubbing_up"));

    try {
      const payload = {
        ...collectMaskPayload(),
        consent_accepted: true,
        include_after: $("donate-include-after").checked && !!(state.cleanedImg || state.passCount > 1),
        scene_type: $("donate-scene").value,
        water_type: $("donate-water").value,
        backscatter_type: $("donate-backscatter").value,
        tricky_elements: collectTrickyElements("donate-tricky-chips"),
        rating: $("donate-rating").value,
        notes: $("donate-notes").value,
        anonymous: isAnon,
        contributor_name: contribName,
        mode: "upload",
      };
      const res = await fetch(`/api/session/${sid}/donate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || t("err_donate"));
      }

      const data = await res.json();
      const passes = data.pass_count || 1;
      const msg =
        passes > 1
          ? isAnon
            ? t("donate_done_anon_multi", { size: data.size_kb, res: data.resolution, passes })
            : t("donate_done_upload_multi", { size: data.size_kb, res: data.resolution, passes })
          : isAnon
            ? t("donate_done_anon", { size: data.size_kb, res: data.resolution })
            : t("donate_done_upload", { size: data.size_kb, res: data.resolution });
      if (state.sessionId === sid) {
        setStatus(msg);
      }
    } catch (err) {
      if (state.sessionId === sid) {
        state.resultDonated = false;
        setStatus(formatErr(err.message));
        await showAppAlert(err.message);
      }
    } finally {
      state.donateBusy = false;
      syncDonateButtons();
    }
  }

  $("btn-donate-upload").addEventListener("click", submitDonation);

  // ---------- External Before / After ("Geliştirmeye Destek Ol") Modal ----------
  function checkExternalPairMatch() {
    const warn = $("ext-pair-warn");
    const b = state.extBeforeDims;
    const a = state.extAfterDims;
    if (b && a) {
      const rb = b.w / Math.max(1, b.h);
      const ra = a.w / Math.max(1, a.h);
      const relDiff = Math.abs(rb - ra) / Math.max(rb, ra, 1e-6);
      if (relDiff > 0.03) {
        warn.textContent = t("ext_warn_aspect", { bw: b.w, bh: b.h, aw: a.w, ah: a.h });
        warn.classList.remove("hidden");
        return false;
      }
    }
    warn.classList.add("hidden");
    return true;
  }

  function syncExternalButtons() {
    const ready =
      !state.extBusy &&
      !!state.extBeforeFile &&
      !!state.extAfterFile &&
      $("ext-consent").checked &&
      checkExternalPairMatch();
    $("btn-ext-upload").disabled = !(ready && state.donateUploadConfigured);
  }

  function setExternalSlot(slot, file) {
    const isBefore = slot === "before";
    const fileKey = isBefore ? "extBeforeFile" : "extAfterFile";
    const urlKey = isBefore ? "extBeforeUrl" : "extAfterUrl";
    const dimsKey = isBefore ? "extBeforeDims" : "extAfterDims";

    const dropEl = $(isBefore ? "ext-before-drop" : "ext-after-drop");
    const thumbEl = $(isBefore ? "ext-before-thumb" : "ext-after-thumb");
    const phEl = $(isBefore ? "ext-before-placeholder" : "ext-after-placeholder");
    const infoEl = $(isBefore ? "ext-before-info" : "ext-after-info");
    const clearBtn = $(isBefore ? "btn-ext-clear-before" : "btn-ext-clear-after");
    const inputEl = $(isBefore ? "ext-before-input" : "ext-after-input");

    if (state[urlKey]) {
      URL.revokeObjectURL(state[urlKey]);
      state[urlKey] = null;
    }
    state[fileKey] = file || null;
    state[dimsKey] = null;

    if (!file) {
      inputEl.value = "";
      thumbEl.removeAttribute("src");
      thumbEl.classList.add("hidden");
      phEl.classList.remove("hidden");
      dropEl.classList.remove("has-file");
      clearBtn.classList.add("hidden");
      infoEl.textContent = "";
      syncExternalButtons();
      return;
    }

    const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
    dropEl.classList.add("has-file");
    clearBtn.classList.remove("hidden");
    infoEl.textContent = `${file.name} (${sizeMb} MB)`;

    const isNonPreviewable = /\.(tiff?|jp2|j2k)$/i.test(file.name);
    if (isNonPreviewable) {
      thumbEl.removeAttribute("src");
      thumbEl.classList.add("hidden");
      phEl.classList.remove("hidden");
      infoEl.textContent = `${file.name} (${sizeMb} MB) · ${t("ext_tiff_badge")}`;
      syncExternalButtons();
      return;
    }

    const objUrl = URL.createObjectURL(file);
    state[urlKey] = objUrl;
    thumbEl.onload = () => {
      state[dimsKey] = { w: thumbEl.naturalWidth, h: thumbEl.naturalHeight };
      infoEl.textContent = `${file.name} · ${thumbEl.naturalWidth}×${thumbEl.naturalHeight}`;
      syncExternalButtons();
    };
    thumbEl.onerror = () => {
      thumbEl.classList.add("hidden");
      phEl.classList.remove("hidden");
      syncExternalButtons();
    };
    thumbEl.src = objUrl;
    thumbEl.classList.remove("hidden");
    phEl.classList.add("hidden");
    syncExternalButtons();
  }

  function wireExternalDrop(slot) {
    const isBefore = slot === "before";
    const dropEl = $(isBefore ? "ext-before-drop" : "ext-after-drop");
    const inputEl = $(isBefore ? "ext-before-input" : "ext-after-input");
    const clearBtn = $(isBefore ? "btn-ext-clear-before" : "btn-ext-clear-after");

    inputEl.addEventListener("change", (e) => {
      if (e.target.files[0]) setExternalSlot(slot, e.target.files[0]);
    });
    clearBtn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      setExternalSlot(slot, null);
    });
    dropEl.addEventListener("dragover", (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropEl.classList.add("dragover");
    });
    dropEl.addEventListener("dragleave", (e) => {
      e.stopPropagation();
      dropEl.classList.remove("dragover");
    });
    dropEl.addEventListener("drop", (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropEl.classList.remove("dragover");
      if (e.dataTransfer.files[0]) setExternalSlot(slot, e.dataTransfer.files[0]);
    });
  }

  wireExternalDrop("before");
  wireExternalDrop("after");

  $("btn-open-external").addEventListener("click", () => {
    dismissMlSupportToast();
    hydrateAttributionControls("ext", "");
    const fb = $("ext-feedback");
    if (!state.donateUploadConfigured) {
      fb.classList.remove("hidden");
      fb.textContent = t("donate_no_endpoint");
    } else {
      fb.classList.add("hidden");
    }
    syncExternalButtons();
    $("external-modal").classList.remove("hidden");
  });

  $("ext-anon-yes").addEventListener("change", () => syncAttributionControls("ext"));
  $("ext-anon-no").addEventListener("change", () => syncAttributionControls("ext"));
  $("ext-contrib-name").addEventListener("input", (e) => {
    state.contribName = e.target.value.trim();
    localStorage.setItem("girgir_contrib_name", state.contribName);
  });
  $("btn-ext-view-thanks").addEventListener("click", () => {
    $("external-modal").classList.add("hidden");
    openAboutModal("thanks");
  });

  $("btn-close-external").addEventListener("click", () => $("external-modal").classList.add("hidden"));
  $("external-modal").addEventListener("click", (e) => {
    if (e.target === $("external-modal")) $("external-modal").classList.add("hidden");
  });
  $("ext-consent").addEventListener("change", syncExternalButtons);

  async function submitExternalDonation() {
    if (
      state.extBusy ||
      !state.extBeforeFile ||
      !state.extAfterFile ||
      !$("ext-consent").checked ||
      !state.donateUploadConfigured
    ) {
      return;
    }
    state.extBusy = true;
    syncExternalButtons();

    const isAnon = $("ext-anon-yes").checked;
    const contribName = isAnon ? "" : $("ext-contrib-name").value.trim();
    const fb = $("ext-feedback");
    fb.classList.remove("hidden");
    fb.textContent = isAnon ? t("ext_processing_anon") : t("ext_processing_up");

    try {
      const fd = new FormData();
      fd.append("before_file", state.extBeforeFile);
      fd.append("after_file", state.extAfterFile);
      fd.append("consent_accepted", "true");
      fd.append("scene_type", $("ext-scene").value);
      fd.append("water_type", $("ext-water").value);
      fd.append("backscatter_type", $("ext-backscatter").value);
      fd.append("tricky_elements", collectTrickyElements("ext-tricky-chips").join(","));
      fd.append("cleaned_with", $("ext-tool").value);
      fd.append("only_backscatter_removed", $("ext-only-backscatter").checked ? "true" : "false");
      fd.append("notes", $("ext-notes").value.trim());
      fd.append("anonymous", isAnon ? "true" : "false");
      fd.append("contributor_name", contribName);
      fd.append("mode", "upload");

      const res = await fetch("/api/donate/external", { method: "POST", body: fd });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        const rawDetail = String(err.detail || t("err_upload"));
        if (rawDetail.startsWith("aspect_mismatch:")) {
          throw new Error(t("ext_err_aspect"));
        }
        if (rawDetail.startsWith("identical_images:")) {
          throw new Error(t("ext_err_identical"));
        }
        throw new Error(rawDetail);
      }

      const data = await res.json();
      const msg = isAnon
        ? t("ext_done_anon", {
            size: data.size_kb,
            res: data.resolution,
            cov: data.mask_coverage_pct,
          })
        : t("ext_done_upload", {
            size: data.size_kb,
            res: data.resolution,
            cov: data.mask_coverage_pct,
          });
      fb.textContent = msg;
      setStatus(msg);

      // Reset picked pair cleanly so user can immediately donate another pair if desired
      setExternalSlot("before", null);
      setExternalSlot("after", null);
      clearTrickyElements("ext-tricky-chips");
      $("ext-only-backscatter").checked = true;
      $("ext-notes").value = "";
    } catch (err) {
      fb.textContent = formatErr(err.message);
    } finally {
      state.extBusy = false;
      syncExternalButtons();
    }
  }

  $("btn-ext-upload").addEventListener("click", submitExternalDonation);

  // ---------- Help & User Guide Modal ----------
  function setHelpTab(tab) {
    const isTools = tab === "tools";
    const isTips = tab === "tips";
    const isShortcuts = tab === "shortcuts";
    $("tab-help-tools").classList.toggle("active", isTools);
    $("tab-help-tips").classList.toggle("active", isTips);
    $("tab-help-shortcuts").classList.toggle("active", isShortcuts);
    $("help-panel-tools").classList.toggle("hidden", !isTools);
    $("help-panel-tips").classList.toggle("hidden", !isTips);
    $("help-panel-shortcuts").classList.toggle("hidden", !isShortcuts);
  }

  function openHelpModal(initialTab = "tools") {
    setHelpTab(initialTab);
    $("help-modal").classList.remove("hidden");
  }

  function closeHelpModal() {
    $("help-modal").classList.add("hidden");
  }

  $("tab-help-tools").addEventListener("click", () => setHelpTab("tools"));
  $("tab-help-tips").addEventListener("click", () => setHelpTab("tips"));
  $("tab-help-shortcuts").addEventListener("click", () => setHelpTab("shortcuts"));
  $("btn-open-help").addEventListener("click", () => openHelpModal("tools"));
  $("btn-close-help").addEventListener("click", closeHelpModal);
  $("btn-help-ok").addEventListener("click", closeHelpModal);
  $("help-modal").addEventListener("click", (e) => {
    if (e.target === $("help-modal")) closeHelpModal();
  });

  // ---------- About & Thanks Modal ----------
  async function loadThanksContributors() {
    const loading = $("thanks-loading");
    const empty = $("thanks-empty");
    const listEl = $("thanks-list");
    loading.classList.remove("hidden");
    empty.classList.add("hidden");
    listEl.classList.add("hidden");
    listEl.innerHTML = "";

    try {
      const res = await fetch("/api/thanks");
      const data = await res.json();
      const items = Array.isArray(data.contributors) ? data.contributors : [];
      if (!items.length) {
        empty.classList.remove("hidden");
        return;
      }
      for (const item of items) {
        const chip = document.createElement("span");
        chip.className = "thanks-chip";
        const nameSpan = document.createElement("span");
        nameSpan.textContent = item.name;
        chip.appendChild(nameSpan);
        if (item.count && item.count > 1) {
          const badge = document.createElement("span");
          badge.className = "thanks-count";
          badge.textContent = t("thanks_count_badge", { n: item.count });
          chip.appendChild(badge);
        }
        listEl.appendChild(chip);
      }
      listEl.classList.remove("hidden");
    } catch {
      empty.classList.remove("hidden");
    } finally {
      loading.classList.add("hidden");
    }
  }

  function setAboutTab(tab) {
    const isThanks = tab === "thanks";
    $("tab-about-info").classList.toggle("active", !isThanks);
    $("tab-about-thanks").classList.toggle("active", isThanks);
    $("about-panel-info").classList.toggle("hidden", isThanks);
    $("about-panel-thanks").classList.toggle("hidden", !isThanks);
    if (isThanks) {
      loadThanksContributors();
    }
  }

  function openAboutModal(initialTab = "info") {
    setAboutTab(initialTab);
    $("about-modal").classList.remove("hidden");
  }

  function closeAboutModal() {
    $("about-modal").classList.add("hidden");
  }

  $("tab-about-info").addEventListener("click", () => setAboutTab("info"));
  $("tab-about-thanks").addEventListener("click", () => setAboutTab("thanks"));
  $("btn-thanks-refresh").addEventListener("click", loadThanksContributors);
  $("btn-open-about").addEventListener("click", () => openAboutModal("info"));
  $("btn-footer-about").addEventListener("click", () => openAboutModal("info"));
  $("btn-close-about").addEventListener("click", closeAboutModal);
  $("btn-about-ok").addEventListener("click", closeAboutModal);
  $("about-modal").addEventListener("click", (e) => {
    if (e.target === $("about-modal")) closeAboutModal();
  });
  $("btn-about-support").addEventListener("click", () => {
    closeAboutModal();
    $("btn-open-external").click();
  });
  $("btn-about-feedback").addEventListener("click", () => {
    closeAboutModal();
    $("btn-open-feedback").click();
  });

  // ---------- Canvas Rendering & Transforms ----------
  function resizeCanvas() {
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const nextW = Math.max(1, Math.round(rect.width * dpr));
    const nextH = Math.max(1, Math.round(rect.height * dpr));
    if (canvas.width !== nextW || canvas.height !== nextH) {
      canvas.width = nextW;
      canvas.height = nextH;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    updateSplitHandlePos();
    render();
  }

  window.addEventListener("resize", resizeCanvas);
  if (typeof ResizeObserver !== "undefined") {
    new ResizeObserver(() => {
      if (state.origImg) resizeCanvas();
    }).observe(stage);
  }

  function fitToView() {
    if (!state.origImg) return;
    const rect = stage.getBoundingClientRect();
    const padL = 62;
    const padR = 24;
    const padT = 22;
    const padB = 58;
    const is2Up = state.viewMode === "sidebyside" && !!state.cleanedImg;
    const availW = Math.max(80, (is2Up ? rect.width * 0.5 - 12 : rect.width) - padL - padR);
    const availH = Math.max(80, rect.height - padT - padB);
    const scale = Math.min(availW / state.prevW, availH / state.prevH, 1.5);
    state.zoom = Math.max(0.05, scale);
    state.panX = is2Up
      ? rect.width * 0.5 - (state.prevW * state.zoom) * 0.5
      : padL + (availW - state.prevW * state.zoom) / 2;
    state.panY = padT + (availH - state.prevH * state.zoom) / 2;
    updateZoomLabel();
    render();
  }

  function zoomTo100() {
    if (!state.origImg) return;
    const rect = stage.getBoundingClientRect();
    state.zoom = 1.0;
    state.panX = (rect.width - state.prevW) / 2;
    state.panY = (rect.height - state.prevH) / 2;
    updateZoomLabel();
    render();
  }

  function updateZoomLabel() {
    $("zoom-label").textContent = `${Math.round(state.zoom * 100)}%`;
  }

  function getActiveOriginX(sx, rect) {
    if (state.viewMode === "sidebyside" && state.cleanedImg && !state.holdBefore) {
      const midX = rect.width * 0.5;
      return sx < midX ? state.panX - rect.width * 0.25 : state.panX + rect.width * 0.25;
    }
    return state.panX;
  }

  function screenToImg(sx, sy, { pane = null } = {}) {
    const rect = stage.getBoundingClientRect();
    let ox = state.panX;
    if (state.viewMode === "sidebyside" && state.cleanedImg && !state.holdBefore) {
      if (pane === "left") ox = state.panX - rect.width * 0.25;
      else if (pane === "right") ox = state.panX + rect.width * 0.25;
      else ox = getActiveOriginX(sx, rect);
    }
    return {
      x: (sx - ox) / state.zoom,
      y: (sy - state.panY) / state.zoom,
    };
  }

  function imgToScreen(ix, iy, { pane = null } = {}) {
    const rect = stage.getBoundingClientRect();
    let ox = state.panX;
    if (state.viewMode === "sidebyside" && state.cleanedImg && !state.holdBefore) {
      if (pane === "left") ox = state.panX - rect.width * 0.25;
      else if (pane === "right") ox = state.panX + rect.width * 0.25;
    }
    return {
      x: ox + ix * state.zoom,
      y: state.panY + iy * state.zoom,
    };
  }

  // ---------- Missed Speck Finder (Lightroom Visualize Spots Style) ----------
  function ensureSpeckFinderCanvas() {
    if (!state.cleanedImg) return null;
    const key = `${state.cleanedImg.src}|${state.speckGain}`;
    if (state.speckCacheKey === key && state.speckFinderCanvas.width > 0) {
      return state.speckFinderCanvas;
    }
    const w = state.prevW || state.cleanedImg.naturalWidth;
    const h = state.prevH || state.cleanedImg.naturalHeight;
    if (!w || !h) return null;

    const sc = state.speckFinderCanvas;
    if (sc.width !== w || sc.height !== h) {
      sc.width = w;
      sc.height = h;
    }
    const sg = sc.getContext("2d", { willReadFrequently: true });
    sg.drawImage(state.cleanedImg, 0, 0, w, h);
    const imgData = sg.getImageData(0, 0, w, h);
    const d = imgData.data;

    // 1. Luminance array
    const luma = new Float32Array(w * h);
    for (let i = 0, p = 0; i < luma.length; i++, p += 4) {
      luma[i] = 0.2126 * d[p] + 0.7152 * d[p + 1] + 0.0722 * d[p + 2];
    }

    // 2. Downsample 2x and run 2-pass separable box blur for smooth local background
    const hw = Math.max(2, w >> 1);
    const hh = Math.max(2, h >> 1);
    const half = new Float32Array(hw * hh);
    for (let y = 0; y < hh; y++) {
      const sy = Math.min(h - 1, y * 2);
      const row = sy * w;
      const hrow = y * hw;
      for (let x = 0; x < hw; x++) {
        const sx = Math.min(w - 1, x * 2);
        half[hrow + x] = luma[row + sx];
      }
    }

    const rad = 6;
    const tmp = new Float32Array(hw * hh);
    const blur = new Float32Array(hw * hh);

    const boxPass = (src, dst) => {
      for (let y = 0; y < hh; y++) {
        const off = y * hw;
        let sum = 0;
        let cnt = 0;
        for (let x = 0; x <= Math.min(hw - 1, rad); x++) {
          sum += src[off + x];
          cnt++;
        }
        for (let x = 0; x < hw; x++) {
          dst[off + x] = sum / cnt;
          const addX = x + rad + 1;
          const remX = x - rad;
          if (addX < hw) { sum += src[off + addX]; cnt++; }
          if (remX >= 0) { sum -= src[off + remX]; cnt--; }
        }
      }
      for (let x = 0; x < hw; x++) {
        let sum = 0;
        let cnt = 0;
        for (let y = 0; y <= Math.min(hh - 1, rad); y++) {
          sum += dst[y * hw + x];
          cnt++;
        }
        for (let y = 0; y < hh; y++) {
          src[y * hw + x] = sum / cnt;
          const addY = y + rad + 1;
          const remY = y - rad;
          if (addY < hh) { sum += dst[addY * hw + x]; cnt++; }
          if (remY >= 0) { sum -= dst[remY * hw + x]; cnt--; }
        }
      }
    };

    blur.set(half);
    boxPass(blur, tmp);
    boxPass(blur, tmp);

    // 3. Render high-pass contrast boost with subtle structural ghost
    const gain = state.speckGain;
    for (let y = 0; y < h; y++) {
      const fy = Math.min(hh - 1.001, (y * (hh - 1)) / Math.max(1, h - 1));
      const y0 = fy | 0;
      const wy = fy - y0;
      const r0 = y0 * hw;
      const r1 = (y0 + 1) * hw;
      const off = y * w;
      for (let x = 0; x < w; x++) {
        const fx = Math.min(hw - 1.001, (x * (hw - 1)) / Math.max(1, w - 1));
        const x0 = fx | 0;
        const wx = fx - x0;
        const top = blur[r0 + x0] * (1 - wx) + blur[r0 + x0 + 1] * wx;
        const bot = blur[r1 + x0] * (1 - wx) + blur[r1 + x0 + 1] * wx;
        const bg = top * (1 - wy) + bot * wy;
        const lv = luma[off + x];
        const diff = lv - bg;
        const pos = diff > 0 ? diff : 0;
        const v = Math.max(0, Math.min(255, Math.round(0.15 * lv + gain * pos + 0.35 * Math.abs(diff))));
        const p = (off + x) * 4;
        d[p] = v;
        d[p + 1] = v;
        d[p + 2] = v;
        d[p + 3] = 255;
      }
    }

    sg.putImageData(imgData, 0, 0);
    state.speckCacheKey = key;
    return sc;
  }

  function getActiveAfterImage() {
    if (state.speckFinderActive && state.cleanedImg) {
      return ensureSpeckFinderCanvas() || state.cleanedImg;
    }
    return state.cleanedImg;
  }

  // ---------- High-Zoom Minimap Navigator (>= 150%) ----------
  function renderMinimap() {
    const show = !!(state.origImg && state.zoom >= 1.5);
    minimapDock.classList.toggle("hidden", !show);
    if (!show) return;

    const maxW = 160;
    const maxH = 116;
    const aspect = state.prevW / Math.max(1, state.prevH);
    let mw = maxW;
    let mh = Math.round(mw / aspect);
    if (mh > maxH) {
      mh = maxH;
      mw = Math.round(mh * aspect);
    }
    mw = Math.max(48, mw);
    mh = Math.max(36, mh);
    const dpr = window.devicePixelRatio || 1;
    if (minimapCanvas.style.width !== `${mw}px` || minimapCanvas.style.height !== `${mh}px`) {
      minimapCanvas.style.width = `${mw}px`;
      minimapCanvas.style.height = `${mh}px`;
    }
    if (minimapCanvas.width !== Math.round(mw * dpr) || minimapCanvas.height !== Math.round(mh * dpr)) {
      minimapCanvas.width = Math.round(mw * dpr);
      minimapCanvas.height = Math.round(mh * dpr);
    }

    minimapCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    minimapCtx.clearRect(0, 0, mw, mh);

    const eff = state.holdBefore ? "before" : state.viewMode;
    const imgSrc =
      (eff === "after" || eff === "split" || eff === "sidebyside") && state.cleanedImg
        ? getActiveAfterImage()
        : state.origImg;
    if (imgSrc) {
      minimapCtx.drawImage(imgSrc, 0, 0, mw, mh);
    }

    const rect = stage.getBoundingClientRect();
    let visX0, visY0, visX1, visY1;
    if (eff === "sidebyside" && state.cleanedImg) {
      const paneW = rect.width * 0.5;
      const ox0 = state.panX - rect.width * 0.25;
      visX0 = (0 - ox0) / state.zoom;
      visX1 = (paneW - ox0) / state.zoom;
      visY0 = (0 - state.panY) / state.zoom;
      visY1 = (rect.height - state.panY) / state.zoom;
    } else {
      visX0 = (0 - state.panX) / state.zoom;
      visX1 = (rect.width - state.panX) / state.zoom;
      visY0 = (0 - state.panY) / state.zoom;
      visY1 = (rect.height - state.panY) / state.zoom;
    }

    const sx = mw / Math.max(1, state.prevW);
    const sy = mh / Math.max(1, state.prevH);
    const rx0 = Math.max(0, Math.min(mw, visX0 * sx));
    const ry0 = Math.max(0, Math.min(mh, visY0 * sy));
    const rx1 = Math.max(0, Math.min(mw, visX1 * sx));
    const ry1 = Math.max(0, Math.min(mh, visY1 * sy));

    minimapCtx.save();
    minimapCtx.fillStyle = "rgba(0, 0, 0, 0.52)";
    minimapCtx.beginPath();
    minimapCtx.rect(0, 0, mw, mh);
    minimapCtx.rect(rx0, ry0, Math.max(1, rx1 - rx0), Math.max(1, ry1 - ry0));
    minimapCtx.fill("evenodd");

    minimapCtx.strokeStyle = "rgba(0, 0, 0, 0.85)";
    minimapCtx.lineWidth = 2.6;
    minimapCtx.strokeRect(rx0, ry0, Math.max(2, rx1 - rx0), Math.max(2, ry1 - ry0));
    minimapCtx.strokeStyle = "#4fb3ff";
    minimapCtx.lineWidth = 1.4;
    minimapCtx.strokeRect(rx0, ry0, Math.max(2, rx1 - rx0), Math.max(2, ry1 - ry0));
    minimapCtx.restore();
  }

  function panFromMinimapEvent(e) {
    if (!state.origImg) return;
    const mRect = minimapCanvas.getBoundingClientRect();
    const nx = Math.max(0, Math.min(1, (e.clientX - mRect.left) / Math.max(1, mRect.width)));
    const ny = Math.max(0, Math.min(1, (e.clientY - mRect.top) / Math.max(1, mRect.height)));
    const ix = nx * state.prevW;
    const iy = ny * state.prevH;
    const rect = stage.getBoundingClientRect();
    state.panX = rect.width * 0.5 - ix * state.zoom;
    state.panY = rect.height * 0.5 - iy * state.zoom;
    render();
  }

  minimapCanvas.addEventListener("pointerdown", (e) => {
    e.stopPropagation();
    state.draggingMinimap = true;
    minimapCanvas.setPointerCapture(e.pointerId);
    panFromMinimapEvent(e);
  });
  minimapCanvas.addEventListener("pointermove", (e) => {
    if (!state.draggingMinimap) return;
    e.stopPropagation();
    panFromMinimapEvent(e);
  });
  minimapCanvas.addEventListener("pointerup", (e) => {
    e.stopPropagation();
    state.draggingMinimap = false;
  });

  function drawSamplePins() {
    if (!state.samples.length && !state.negativeSamples.length) return;
    ctx.save();
    const drawPinList = (list, isNeg) => {
      list.forEach((s, idx) => {
        const pt = imgToScreen(
          s.nx * Math.max(1, state.prevW - 1),
          s.ny * Math.max(1, state.prevH - 1)
        );
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, 11, 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(8, 13, 20, 0.9)";
        ctx.lineWidth = 4;
        ctx.stroke();

        ctx.beginPath();
        ctx.arc(pt.x, pt.y, 11, 0, Math.PI * 2);
        ctx.strokeStyle = isNeg ? "#f59e0b" : "#38bdf8";
        ctx.lineWidth = 2;
        ctx.stroke();

        ctx.beginPath();
        ctx.arc(pt.x, pt.y, 2.2, 0, Math.PI * 2);
        ctx.fillStyle = "#ffffff";
        ctx.fill();

        ctx.fillStyle = isNeg ? "#d97706" : "#0ea5e9";
        ctx.beginPath();
        ctx.arc(pt.x + 11, pt.y - 11, 8, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = "#ffffff";
        ctx.font = "bold 9.5px sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(isNeg ? `−${idx + 1}` : String(idx + 1), pt.x + 11, pt.y - 10.5);
      });
    };
    drawPinList(state.samples, false);
    drawPinList(state.negativeSamples, true);
    ctx.restore();
  }

  function drawLivePostStrokeOverlay(effectiveMode, rect, drawW, drawH, originX = state.panX) {
    if (
      !state.liveStrokeHasPixels ||
      (effectiveMode !== "after" && effectiveMode !== "split" && effectiveMode !== "sidebyside")
    ) {
      return;
    }
    if (!state.cleanedImg || !state.origImg) return;

    ctx.save();
    if (effectiveMode === "split") {
      const splitX = rect.width * state.splitPos;
      ctx.beginPath();
      ctx.rect(splitX, 0, rect.width - splitX, rect.height);
      ctx.clip();
    } else if (effectiveMode === "sidebyside") {
      const midX = rect.width * 0.5;
      ctx.beginPath();
      ctx.rect(midX, 0, rect.width - midX, rect.height);
      ctx.clip();
    }

    if (state.tool === "restore") {
      const comp = state.liveStrokeCompCanvas;
      if (comp.width !== state.prevW || comp.height !== state.prevH) {
        comp.width = state.prevW;
        comp.height = state.prevH;
      }
      const cg = comp.getContext("2d");
      cg.save();
      cg.globalCompositeOperation = "source-over";
      cg.clearRect(0, 0, comp.width, comp.height);
      cg.drawImage(state.origImg, 0, 0, comp.width, comp.height);
      cg.globalCompositeOperation = "destination-in";
      cg.drawImage(state.liveStrokeCanvas, 0, 0, comp.width, comp.height);
      cg.restore();
      ctx.drawImage(comp, originX, state.panY, drawW, drawH);
    } else if (state.tool === "touchup") {
      ctx.globalAlpha = 0.45;
      ctx.drawImage(state.liveStrokeCanvas, originX, state.panY, drawW, drawH);
    }
    ctx.restore();
  }

  function getActiveMaskOverlaySource() {
    if (!state.maskImg) return null;
    if (state.maskColorMode === "red") return state.maskImg;
    if (state.maskTintCanvas.width === 0) rebuildMaskTintCanvas();
    return state.maskTintCanvas;
  }

  function drawLassoOverlay() {
    const pts = state.lassoPoints;
    if (state.tool !== "lasso" || !pts.length || state.viewMode !== "mask") return;

    ctx.save();
    const screenPts = pts.map((p) => imgToScreen(p.x, p.y));
    ctx.beginPath();
    ctx.moveTo(screenPts[0].x, screenPts[0].y);
    for (let i = 1; i < screenPts.length; i++) {
      ctx.lineTo(screenPts[i].x, screenPts[i].y);
    }
    if (state.lassoMode === "poly" && state.hoverScreenX !== null && state.hoverScreenY !== null) {
      ctx.lineTo(state.hoverScreenX, state.hoverScreenY);
    }
    if (screenPts.length >= 3) {
      ctx.closePath();
      ctx.fillStyle = "rgba(52, 211, 153, 0.22)";
      ctx.fill();
    }
    ctx.strokeStyle = "rgba(0, 0, 0, 0.72)";
    ctx.lineWidth = 3;
    ctx.stroke();

    ctx.strokeStyle = "#34d399";
    ctx.lineWidth = 1.6;
    if (state.lassoMode === "poly") {
      ctx.setLineDash([5, 4]);
    }
    ctx.stroke();
    ctx.setLineDash([]);

    if (state.lassoMode === "poly") {
      for (let i = 0; i < screenPts.length; i++) {
        ctx.beginPath();
        ctx.arc(screenPts[i].x, screenPts[i].y, i === 0 ? 4.5 : 3.2, 0, Math.PI * 2);
        ctx.fillStyle = i === 0 ? "#ffffff" : "#34d399";
        ctx.fill();
        ctx.strokeStyle = "#064e3b";
        ctx.lineWidth = 1.3;
        ctx.stroke();
      }
      if (
        screenPts.length >= 3 &&
        state.hoverScreenX !== null &&
        Math.hypot(state.hoverScreenX - screenPts[0].x, state.hoverScreenY - screenPts[0].y) <= 12
      ) {
        ctx.beginPath();
        ctx.arc(screenPts[0].x, screenPts[0].y, 10, 0, Math.PI * 2);
        ctx.strokeStyle = "#39ff14";
        ctx.lineWidth = 2;
        ctx.stroke();
      }
    }
    ctx.restore();
  }

  function drawBlobRipples() {
    if (!state.blobRipples.length || state.viewMode !== "mask") return;
    const now = performance.now();
    ctx.save();
    state.blobRipples = state.blobRipples.filter((r) => {
      const age = (now - r.t0) / 260;
      if (age >= 1) return false;
      const sp = imgToScreen(r.x, r.y);
      const rad = 6 + age * 28;
      ctx.beginPath();
      ctx.arc(sp.x, sp.y, rad, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(79, 179, 255, ${(1 - age) * 0.9})`;
      ctx.lineWidth = 2;
      ctx.stroke();
      return true;
    });
    ctx.restore();
    if (state.blobRipples.length && !state.blobRippleRaf) {
      state.blobRippleRaf = requestAnimationFrame(() => {
        state.blobRippleRaf = null;
        render();
      });
    }
  }

  function drawPaneTag(label, x, y) {
    ctx.save();
    ctx.font = "600 9.5px 'Segoe UI', sans-serif";
    const padX = 6;
    const tw = ctx.measureText(label).width;
    const bw = tw + padX * 2;
    const bh = 18;
    ctx.fillStyle = "rgba(20, 20, 20, 0.8)";
    ctx.strokeStyle = "rgba(255, 255, 255, 0.14)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.roundRect(x, y, bw, bh, 3);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = "#e5e5e5";
    ctx.textBaseline = "middle";
    ctx.fillText(label, x + padX, y + bh / 2 + 0.5);
    ctx.restore();
  }

  function render() {
    const rect = stage.getBoundingClientRect();
    ctx.clearRect(0, 0, rect.width, rect.height);
    if (!state.origImg) {
      renderMinimap();
      return;
    }

    ctx.save();
    ctx.imageSmoothingEnabled = state.zoom < 2.5;

    const drawW = state.prevW * state.zoom;
    const drawH = state.prevH * state.zoom;

    const effectiveMode = state.holdBefore ? "before" : state.viewMode;
    const afterSrc = getActiveAfterImage();
    let activeOverlayOriginX = state.panX;

    if (effectiveMode === "sidebyside" && state.cleanedImg) {
      const midX = rect.width * 0.5;
      const ox0 = state.panX - rect.width * 0.25;
      const ox1 = state.panX + rect.width * 0.25;
      activeOverlayOriginX = ox1;

      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, midX, rect.height);
      ctx.clip();
      ctx.drawImage(state.origImg, ox0, state.panY, drawW, drawH);
      ctx.restore();

      ctx.save();
      ctx.beginPath();
      ctx.rect(midX, 0, rect.width - midX, rect.height);
      ctx.clip();
      ctx.drawImage(afterSrc, ox1, state.panY, drawW, drawH);
      ctx.restore();

      ctx.save();
      ctx.strokeStyle = "rgba(255, 255, 255, 0.22)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(midX, 0);
      ctx.lineTo(midX, rect.height);
      ctx.stroke();
      ctx.restore();

      const tagY = stage.classList.contains("has-ctx-dock") ? 52 : 12;
      drawPaneTag(t("split_before"), 64, tagY);
      drawPaneTag(t("split_after"), midX + 12, tagY);

      if (
        POST_TOOLS.includes(state.tool) &&
        !state.spaceHeld &&
        state.hoverScreenX !== null &&
        state.hoverScreenY !== null
      ) {
        const hoverPane = state.hoverScreenX < midX ? "left" : "right";
        const mirrorPane = hoverPane === "left" ? "right" : "left";
        const pt = screenToImg(state.hoverScreenX, state.hoverScreenY, { pane: hoverPane });
        const mp = imgToScreen(pt.x, pt.y, { pane: mirrorPane });
        ctx.save();
        ctx.beginPath();
        ctx.rect(mirrorPane === "left" ? 0 : midX, 0, midX, rect.height);
        ctx.clip();
        ctx.beginPath();
        ctx.arc(mp.x, mp.y, Math.max(4, state.brushRadius * 0.85), 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(255, 255, 255, 0.45)";
        ctx.setLineDash([3, 3]);
        ctx.lineWidth = 1.2;
        ctx.stroke();
        ctx.restore();
      }
    } else if (effectiveMode === "split" && state.cleanedImg) {
      const splitX = rect.width * state.splitPos;

      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, splitX, rect.height);
      ctx.clip();
      ctx.drawImage(state.origImg, state.panX, state.panY, drawW, drawH);
      ctx.restore();

      ctx.save();
      ctx.beginPath();
      ctx.rect(splitX, 0, rect.width - splitX, rect.height);
      ctx.clip();
      ctx.drawImage(afterSrc, state.panX, state.panY, drawW, drawH);
      ctx.restore();
    } else if (effectiveMode === "after" && state.cleanedImg) {
      ctx.drawImage(afterSrc, state.panX, state.panY, drawW, drawH);
    } else if (effectiveMode === "mask" && state.maskColorMode === "bw") {
      ctx.fillStyle = "#000000";
      ctx.fillRect(state.panX, state.panY, drawW, drawH);
    } else {
      ctx.drawImage(
        effectiveMode === "mask" ? state.maskBaseImg || state.origImg : state.origImg,
        state.panX,
        state.panY,
        drawW,
        drawH
      );
    }

    drawLivePostStrokeOverlay(effectiveMode, rect, drawW, drawH, activeOverlayOriginX);

    if (effectiveMode === "mask") {
      const maskSrc = getActiveMaskOverlaySource();
      if (state.maskColorMode === "bw") {
        if (maskSrc) {
          ctx.drawImage(maskSrc, state.panX, state.panY, drawW, drawH);
        }
        if (state.protectEnabled) {
          ctx.save();
          ctx.globalAlpha = 0.25;
          ctx.drawImage(state.protectCanvas, state.panX, state.panY, drawW, drawH);
          ctx.restore();
        }
        ctx.save();
        ctx.globalAlpha = 0.6;
        ctx.drawImage(state.addCanvas, state.panX, state.panY, drawW, drawH);
        ctx.restore();
      } else {
        if (maskSrc && state.maskOpacity > 0.01) {
          ctx.save();
          ctx.globalAlpha = state.maskOpacity;
          ctx.drawImage(maskSrc, state.panX, state.panY, drawW, drawH);
          ctx.restore();
        }
        if (state.protectEnabled) {
          ctx.save();
          ctx.globalAlpha = 0.45;
          ctx.drawImage(state.protectCanvas, state.panX, state.panY, drawW, drawH);
          ctx.restore();
        }

        ctx.save();
        ctx.globalAlpha = 0.40;
        ctx.drawImage(state.addCanvas, state.panX, state.panY, drawW, drawH);
        ctx.restore();
      }

      drawSamplePins();
      drawLassoOverlay();
      drawBlobRipples();
    }

    drawEyedropperLoupe(rect);

    ctx.restore();
    renderMinimap();
  }

  // ---------- Precision Open-Center Reticle + 5x Magnifying Loupe ----------
  function drawEyedropperLoupe(rect) {
    if (
      state.tool !== "eyedropper" ||
      state.spaceHeld ||
      state.isPanning ||
      !state.origImg ||
      state.hoverScreenX === null ||
      state.hoverScreenY === null
    ) {
      return;
    }

    const sx = state.hoverScreenX;
    const sy = state.hoverScreenY;
    const pt = screenToImg(sx, sy);

    // 1. Razor-sharp open-center precision reticle right at exact pointer pixel (never covers tiny specks!)
    ctx.save();
    const gap = 4.5;
    const arm = 12;
    ctx.lineCap = "butt";
    // Dark outline for contrast on bright spots
    ctx.strokeStyle = "rgba(0, 0, 0, 0.85)";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(sx - arm, sy); ctx.lineTo(sx - gap, sy);
    ctx.moveTo(sx + gap, sy); ctx.lineTo(sx + arm, sy);
    ctx.moveTo(sx, sy - arm); ctx.lineTo(sx, sy - gap);
    ctx.moveTo(sx, sy + gap); ctx.lineTo(sx, sy + arm);
    ctx.stroke();

    // Crisp white inner hairlines
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 1.25;
    ctx.beginPath();
    ctx.moveTo(sx - arm, sy); ctx.lineTo(sx - gap, sy);
    ctx.moveTo(sx + gap, sy); ctx.lineTo(sx + arm, sy);
    ctx.moveTo(sx, sy - arm); ctx.lineTo(sx, sy - gap);
    ctx.moveTo(sx, sy + gap); ctx.lineTo(sx, sy + arm);
    ctx.stroke();

    // 2. Circular 5x magnifying pixel loupe offset cleanly beside cursor (auto-flips near viewport edges)
    if (pt.x >= 0 && pt.x <= state.prevW && pt.y >= 0 && pt.y <= state.prevH) {
      const r = 52;
      const offset = 74;
      let lx = sx + offset;
      let ly = sy - offset;
      if (lx + r + 8 > rect.width) lx = sx - offset;
      if (ly - r - 8 < 0) ly = sy + offset;

      // Zoom at least 5x relative to screen (or at least 3.5x native preview pixels)
      const loupeScale = Math.max(state.zoom * 5.0, 3.5);
      const srcHalf = r / loupeScale;

      ctx.save();
      ctx.beginPath();
      ctx.arc(lx, ly, r, 0, Math.PI * 2);
      ctx.shadowColor = "rgba(0, 0, 0, 0.72)";
      ctx.shadowBlur = 14;
      ctx.fillStyle = "#141414";
      ctx.fill();
      ctx.shadowBlur = 0;
      ctx.clip();

      // Draw magnified crisp pixels centered precisely on (pt.x, pt.y)
      ctx.imageSmoothingEnabled = false;
      if (state.viewMode === "mask" && state.maskColorMode === "bw") {
        ctx.fillStyle = "#000000";
        ctx.fillRect(lx - r, ly - r, r * 2, r * 2);
        const maskSrc = getActiveMaskOverlaySource();
        if (maskSrc) {
          ctx.drawImage(
            maskSrc,
            pt.x - srcHalf,
            pt.y - srcHalf,
            srcHalf * 2,
            srcHalf * 2,
            lx - r,
            ly - r,
            r * 2,
            r * 2
          );
        }
      } else {
        ctx.drawImage(
          state.viewMode === "mask" ? state.maskBaseImg || state.origImg : state.origImg,
          pt.x - srcHalf,
          pt.y - srcHalf,
          srcHalf * 2,
          srcHalf * 2,
          lx - r,
          ly - r,
          r * 2,
          r * 2
        );

        const maskSrc = getActiveMaskOverlaySource();
        if (state.viewMode === "mask" && maskSrc && state.maskOpacity > 0.01) {
          ctx.globalAlpha = state.maskOpacity * 0.65;
          ctx.drawImage(
            maskSrc,
            pt.x - srcHalf,
            pt.y - srcHalf,
            srcHalf * 2,
            srcHalf * 2,
            lx - r,
            ly - r,
            r * 2,
            r * 2
          );
          ctx.globalAlpha = 1.0;
        }
      }

      // Magnified 1-pixel target box in center of loupe
      const accentHex = state.shiftHeld ? "#f59e0b" : "#4fb3ff";
      const box = Math.max(4, Math.min(10, loupeScale));
      ctx.strokeStyle = "rgba(0, 0, 0, 0.85)";
      ctx.lineWidth = 2.5;
      ctx.strokeRect(lx - box / 2, ly - box / 2, box, box);
      ctx.strokeStyle = accentHex;
      ctx.lineWidth = 1.25;
      ctx.strokeRect(lx - box / 2, ly - box / 2, box, box);

      if (state.shiftHeld) {
        ctx.fillStyle = "rgba(217, 119, 6, 0.92)";
        ctx.beginPath();
        ctx.arc(lx, ly + r - 12, 8, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = "#ffffff";
        ctx.font = "bold 12px sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText("−", lx, ly + r - 12.5);
      }

      ctx.restore();

      // Crisp double rim around loupe
      ctx.beginPath();
      ctx.arc(lx, ly, r, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(0, 0, 0, 0.85)";
      ctx.lineWidth = 3.5;
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(lx, ly, r, 0, Math.PI * 2);
      ctx.strokeStyle = accentHex;
      ctx.lineWidth = 1.6;
      ctx.stroke();
    }

    ctx.restore();
  }

  // ---------- Split Curtain ----------
  function updateSplitHandlePos() {
    const rect = stage.getBoundingClientRect();
    splitHandle.style.left = `${rect.width * state.splitPos}px`;
  }

  splitHandle.addEventListener("pointerdown", (e) => {
    e.stopPropagation();
    state.draggingSplit = true;
    splitHandle.setPointerCapture(e.pointerId);
  });

  splitHandle.addEventListener("pointermove", (e) => {
    if (!state.draggingSplit) return;
    const rect = stage.getBoundingClientRect();
    state.splitPos = Math.max(0.02, Math.min(0.98, (e.clientX - rect.left) / rect.width));
    updateSplitHandlePos();
    render();
  });

  splitHandle.addEventListener("pointerup", () => {
    state.draggingSplit = false;
  });

  // ---------- Brush, Eyedropper, Lasso & Pan/Zoom Interactions ----------
  const BRUSH_TOOLS = ["protect", "add", "erase", "touchup", "restore"];
  const POST_TOOLS = ["touchup", "restore"];
  const MASK_TOOLS = ["eyedropper", "protect", "lasso", "add", "erase"];

  function setTool(tool) {
    if (POST_TOOLS.includes(tool) && !state.cleanedImg) {
      return;
    }
    if (tool !== "lasso") {
      clearLasso();
    }
    state.tool = tool;
    for (const tName of ALL_TOOLS) {
      $(`tool-${tName}`).classList.toggle("active", tName === tool);
    }
    const isBrush = BRUSH_TOOLS.includes(tool) && !state.spaceHeld;
    const isEye = tool === "eyedropper" && !state.spaceHeld;
    const isLasso = tool === "lasso" && !state.spaceHeld;
    canvas.classList.toggle("painting", isBrush);
    canvas.classList.toggle("eyedropper", isEye);
    canvas.classList.toggle("lasso", isLasso);
    if (!isBrush) brushCursor.classList.add("hidden");

    if (POST_TOOLS.includes(tool) && state.origImg) {
      if (state.viewMode !== "after" && state.viewMode !== "split" && state.viewMode !== "sidebyside") {
        setViewMode("after");
      }
    } else if (MASK_TOOLS.includes(tool) && state.origImg && state.viewMode !== "mask") {
      setViewMode("mask");
    }
    syncFloatingContextDock();
    syncEyedropperDrawer();
    render();
  }

  $("eyedropper-compact-bar").addEventListener("click", () => setTool("eyedropper"));
  $("eyedropper-compact-bar").addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      setTool("eyedropper");
    }
  });

  $("tool-pan").addEventListener("click", () => setTool("pan"));
  $("tool-eyedropper").addEventListener("click", () => setTool("eyedropper"));
  $("tool-protect").addEventListener("click", () => setTool("protect"));
  $("tool-lasso").addEventListener("click", () => setTool("lasso"));
  $("tool-add").addEventListener("click", () => setTool("add"));
  $("tool-erase").addEventListener("click", () => setTool("erase"));
  $("tool-touchup").addEventListener("click", () => setTool("touchup"));
  $("tool-restore").addEventListener("click", () => setTool("restore"));

  function snapshotMaskState() {
    const pCtx = state.protectCanvas.getContext("2d", { willReadFrequently: true });
    const aCtx = state.addCanvas.getContext("2d", { willReadFrequently: true });
    const bCtx = state.blobExcludeCanvas.getContext("2d", { willReadFrequently: true });
    return {
      protect: pCtx.getImageData(0, 0, state.prevW, state.prevH),
      add: aCtx.getImageData(0, 0, state.prevW, state.prevH),
      blobExclude: bCtx.getImageData(0, 0, state.prevW, state.prevH),
    };
  }

  function applyMaskSnapshot(snap) {
    state.protectCanvas.getContext("2d").putImageData(snap.protect, 0, 0);
    state.addCanvas.getContext("2d").putImageData(snap.add, 0, 0);
    if (snap.blobExclude) {
      state.blobExcludeCanvas.getContext("2d").putImageData(snap.blobExclude, 0, 0);
    }
    syncProtectMaskControls();
    scheduleMaskUpdate(10, true);
    render();
  }

  function commitLassoPolygon() {
    const pts = state.lassoPoints;
    if (pts.length < 3 || !state.sessionId) {
      clearLasso();
      render();
      return;
    }
    pushUndo();
    const fillPoly = (c, color, erase) => {
      const g = c.getContext("2d");
      g.save();
      g.globalCompositeOperation = erase ? "destination-out" : "source-over";
      g.fillStyle = color;
      g.beginPath();
      g.moveTo(pts[0].x, pts[0].y);
      for (let i = 1; i < pts.length; i++) g.lineTo(pts[i].x, pts[i].y);
      g.closePath();
      g.fill();
      g.restore();
    };
    fillPoly(state.protectCanvas, "rgba(52, 211, 153, 1)", false);
    fillPoly(state.addCanvas, "rgba(0, 0, 0, 1)", true);
    fillPoly(state.blobExcludeCanvas, "rgba(0, 0, 0, 1)", true);
    state.protectEnabled = true;
    syncProtectMaskControls();
    clearLasso();
    scheduleMaskUpdate(15, true);
    render();
    setStatus(t("status_lasso_applied"));
  }

  function removeMaskBlobAt(imgX, imgY) {
    const alpha = state.lastMaskAlpha;
    const w = state.prevW;
    const h = state.prevH;
    if (!alpha || !w || !h) return false;

    const cx = Math.round(imgX);
    const cy = Math.round(imgY);
    const tol = Math.max(2, Math.min(10, Math.round(5 / Math.max(0.25, state.zoom))));

    let seedX = -1;
    let seedY = -1;
    let bestD2 = Infinity;
    for (let dy = -tol; dy <= tol; dy++) {
      const ny = cy + dy;
      if (ny < 0 || ny >= h) continue;
      for (let dx = -tol; dx <= tol; dx++) {
        const nx = cx + dx;
        if (nx < 0 || nx >= w) continue;
        const d2 = dx * dx + dy * dy;
        if (d2 <= tol * tol && d2 < bestD2 && alpha[ny * w + nx] > 127) {
          bestD2 = d2;
          seedX = nx;
          seedY = ny;
        }
      }
    }
    if (seedX < 0) {
      setStatus(t("status_blob_miss"));
      return false;
    }

    const n = w * h;
    const visited = new Uint8Array(n);
    const queue = new Int32Array(Math.min(n, 500000));
    let head = 0;
    let tail = 0;
    const startIdx = seedY * w + seedX;
    visited[startIdx] = 1;
    queue[tail++] = startIdx;

    while (head < tail && tail < queue.length - 8) {
      const idx = queue[head++];
      const x = idx % w;
      const y = (idx - x) / w;
      for (let oy = -1; oy <= 1; oy++) {
        const ny = y + oy;
        if (ny < 0 || ny >= h) continue;
        const row = ny * w;
        for (let ox = -1; ox <= 1; ox++) {
          if (ox === 0 && oy === 0) continue;
          const nx = x + ox;
          if (nx < 0 || nx >= w) continue;
          const nidx = row + nx;
          if (!visited[nidx] && alpha[nidx] > 127) {
            visited[nidx] = 1;
            queue[tail++] = nidx;
          }
        }
      }
    }

    pushUndo();
    const bg = state.blobExcludeCanvas.getContext("2d", { willReadFrequently: true });
    const bImg = bg.getImageData(0, 0, w, h);
    const bd = bImg.data;
    const ag = state.addCanvas.getContext("2d", { willReadFrequently: true });
    const aImg = ag.getImageData(0, 0, w, h);
    const ad = aImg.data;

    for (let i = 0; i < tail; i++) {
      const idx = queue[i];
      alpha[idx] = 0;
      const x = idx % w;
      const y = (idx - x) / w;
      ad[idx * 4 + 3] = 0;
      for (let oy = -1; oy <= 1; oy++) {
        const ny = y + oy;
        if (ny < 0 || ny >= h) continue;
        for (let ox = -1; ox <= 1; ox++) {
          const nx = x + ox;
          if (nx < 0 || nx >= w) continue;
          const p = (ny * w + nx) * 4;
          bd[p] = 52;
          bd[p + 1] = 211;
          bd[p + 2] = 153;
          bd[p + 3] = 255;
        }
      }
    }
    bg.putImageData(bImg, 0, 0);
    ag.putImageData(aImg, 0, 0);

    state.blobRipples.push({ x: seedX, y: seedY, t0: performance.now() });
    scheduleMaskUpdate(10, true);
    render();
    setStatus(t("status_blob_removed", { px: tail }));
    return true;
  }

  function pushUndo() {
    state.history.push(snapshotMaskState());
    if (state.history.length > 25) state.history.shift();
    state.redoHistory = [];
    syncUndoRedoButtons();
  }

  async function postUndoRedo(action) {
    if (!state.sessionId || !state.cleanedImg || state.postEditBusy) return;
    const isUndo = action === "undo";
    if (isUndo && !state.canPostUndo) return;
    if (!isUndo && !state.canPostRedo) return;
    state.postEditBusy = true;
    syncUndoRedoButtons();
    try {
      const res = await fetch(`/api/session/${state.sessionId}/post-${action}`, { method: "POST" });
      if (!res.ok) return;
      const data = await res.json();
      state.canPostUndo = !!data.can_undo;
      state.canPostRedo = !!data.can_redo;
      if (data.changed && data.cleaned_url) {
        state.cleanedImg = await loadImg(data.cleaned_url);
        state.speckCacheKey = "";
        state.resultDonated = false;
        syncDonateButtons();
        render();
        setStatus(t(isUndo ? "status_post_undo" : "status_post_redo"));
      }
    } catch (err) {
      setStatus(formatErr(err.message));
    } finally {
      state.postEditBusy = false;
      syncUndoRedoButtons();
    }
  }

  function handleUndo() {
    if (isPostEditContext()) {
      postUndoRedo("undo");
      return;
    }
    if (!state.history.length) return;
    state.redoHistory.push(snapshotMaskState());
    if (state.redoHistory.length > 25) state.redoHistory.shift();
    const snap = state.history.pop();
    applyMaskSnapshot(snap);
    syncUndoRedoButtons();
  }

  function handleRedo() {
    if (isPostEditContext()) {
      postUndoRedo("redo");
      return;
    }
    if (!state.redoHistory.length) return;
    state.history.push(snapshotMaskState());
    if (state.history.length > 25) state.history.shift();
    const snap = state.redoHistory.pop();
    applyMaskSnapshot(snap);
    syncUndoRedoButtons();
  }

  $("btn-undo").addEventListener("click", handleUndo);
  $("btn-redo").addEventListener("click", handleRedo);
  $("btn-clear-strokes").addEventListener("click", () => {
    if (!state.sessionId) return;
    pushUndo();
    state.protectCanvas.getContext("2d").clearRect(0, 0, state.prevW, state.prevH);
    state.addCanvas.getContext("2d").clearRect(0, 0, state.prevW, state.prevH);
    state.blobExcludeCanvas.getContext("2d").clearRect(0, 0, state.prevW, state.prevH);
    state.protectEnabled = true;
    syncProtectMaskControls();
    scheduleMaskUpdate(10, true);
    render();
  });

  function syncProtectMaskControls() {
    const toggleBtn = $("btn-toggle-protect");
    const toggleLbl = $("btn-toggle-protect-label");
    const invertBtn = $("btn-invert-protect");
    if (!toggleBtn || !toggleLbl || !invertBtn) return;

    const has = !!(state.sessionId && canvasHasPixels(state.protectCanvas));
    state.hasProtectMask = has;

    toggleBtn.disabled = !state.sessionId || state.autoProtectBusy || (!has && !state.subjectProtectAvailable);
    toggleBtn.classList.toggle("is-on", has && state.protectEnabled);
    toggleBtn.classList.toggle("is-paused", has && !state.protectEnabled);
    toggleLbl.textContent = t(has && state.protectEnabled ? "protect_state_on" : "protect_state_off");

    invertBtn.disabled = !has || state.autoProtectBusy;
  }

  function toggleProtectMask() {
    if (!state.sessionId) return;
    if (!canvasHasPixels(state.protectCanvas)) {
      if (state.subjectProtectAvailable) {
        runAutoProtect();
      } else {
        setStatus(t("status_protect_empty"));
      }
      return;
    }
    state.protectEnabled = !state.protectEnabled;
    syncProtectMaskControls();
    if (state.viewMode !== "mask") setViewMode("mask");
    render();
    scheduleMaskUpdate(10, true);
    setStatus(t(state.protectEnabled ? "status_protect_resumed" : "status_protect_paused"));
  }

  function invertProtectMask() {
    if (!state.sessionId) return;
    if (!canvasHasPixels(state.protectCanvas)) {
      setStatus(t("status_protect_empty"));
      return;
    }
    pushUndo();
    const pCtx = state.protectCanvas.getContext("2d");
    const imgData = pCtx.getImageData(0, 0, state.prevW, state.prevH);
    const d = imgData.data;
    for (let i = 0; i < d.length; i += 4) {
      const invA = 255 - d[i + 3];
      if (invA > 0) {
        d[i] = 52;
        d[i + 1] = 211;
        d[i + 2] = 153;
        d[i + 3] = invA;
      } else {
        d[i] = 0;
        d[i + 1] = 0;
        d[i + 2] = 0;
        d[i + 3] = 0;
      }
    }
    pCtx.putImageData(imgData, 0, 0);
    state.protectEnabled = true;
    syncProtectMaskControls();
    setViewMode("mask");
    render();
    scheduleMaskUpdate(10, true);
    setStatus(t("status_protect_inverted"));
  }

  $("btn-toggle-protect").addEventListener("click", toggleProtectMask);
  $("btn-invert-protect").addEventListener("click", invertProtectMask);

  function stopAutoProtectPolling() {
    if (state.autoProtectPoll) {
      clearTimeout(state.autoProtectPoll);
      state.autoProtectPoll = null;
    }
  }

  async function runAutoProtect() {
    if (!state.sessionId || !state.subjectProtectAvailable || state.autoProtectBusy) return;
    const sid = state.sessionId;
    state.autoProtectBusy = true;
    $("btn-auto-protect").disabled = true;
    syncProtectMaskControls();
    setBusy(true, t("busy_detecting_subject"));
    setStatus(t("status_auto_protecting"));
    await new Promise((resolve) => requestAnimationFrame(resolve));
    try {
      const startRes = await fetch(`/api/session/${sid}/auto-protect/start`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ threshold: 0.5, dilate_px: 2 }),
      });
      if (!startRes.ok) {
        const err = await startRes.json().catch(() => ({ detail: startRes.statusText }));
        throw new Error(err.detail || t("err_autoprotect"));
      }

      let st = null;
      while (true) {
        if (state.sessionId !== sid) return;
        const stRes = await fetch(`/api/session/${sid}/auto-protect/status`);
        if (!stRes.ok) {
          const err = await stRes.json().catch(() => ({ detail: stRes.statusText }));
          throw new Error(err.detail || t("err_autoprotect"));
        }
        st = await stRes.json();
        if (st.state === "running") {
          $("busy-text").textContent = translateAutoProtectStage(st.stage);
          const subEl = $("busy-sub");
          if (st.elapsed_s >= 0.4) {
            subEl.textContent = t("progress_elapsed", { s: st.elapsed_s });
            subEl.classList.remove("hidden");
          }
          await new Promise((resolve) => {
            state.autoProtectPoll = setTimeout(() => {
              state.autoProtectPoll = null;
              resolve();
            }, 180);
          });
          continue;
        }
        break;
      }

      if (state.sessionId !== sid) return;
      if (!st || st.state === "error") {
        throw new Error((st && st.error) || t("err_autoprotect"));
      }
      if (st.state !== "done" || !st.result_url) {
        throw new Error(t("err_autoprotect"));
      }

      const res = await fetch(st.result_url);
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || t("err_autoprotect"));
      }
      const cov = parseFloat(res.headers.get("X-Subject-Coverage-Pct") || String(st.coverage_pct || 0));
      const ms = Math.round(parseFloat(res.headers.get("X-Protect-Ms") || String(st.elapsed_ms || 0)));
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const im = await loadImg(url);
      URL.revokeObjectURL(url);

      if (state.sessionId !== sid) return;
      if (cov < 0.2) {
        setStatus(t("status_auto_protect_empty"));
        return;
      }

      pushUndo();
      const pCtx = state.protectCanvas.getContext("2d");
      pCtx.save();
      pCtx.globalCompositeOperation = "source-over";
      pCtx.drawImage(im, 0, 0, state.prevW, state.prevH);
      pCtx.restore();
      state.protectEnabled = true;

      const aCtx = state.addCanvas.getContext("2d");
      aCtx.save();
      aCtx.globalCompositeOperation = "destination-out";
      aCtx.drawImage(im, 0, 0, state.prevW, state.prevH);
      aCtx.restore();

      setViewMode("mask");
      render();
      await requestMaskUpdate();
      setStatus(t("status_auto_protected", { pct: cov.toFixed(1), ms }));
    } catch (err) {
      if (state.sessionId === sid) {
        setStatus(formatErr(err.message));
      }
    } finally {
      stopAutoProtectPolling();
      state.autoProtectBusy = false;
      if (state.sessionId === sid) {
        setBusy(false);
      }
      $("btn-auto-protect").disabled = !state.sessionId || !state.subjectProtectAvailable;
      syncProtectMaskControls();
    }
  }

  $("btn-auto-protect").addEventListener("click", runAutoProtect);

  function paintStroke(p0, p1) {
    const r = state.brushRadius / state.zoom;
    const drawOn = (c, color, erase) => {
      const g = c.getContext("2d");
      g.save();
      g.globalCompositeOperation = erase ? "destination-out" : "source-over";
      g.strokeStyle = color;
      g.fillStyle = color;
      g.lineWidth = r * 2;
      g.lineCap = "round";
      g.lineJoin = "round";
      g.beginPath();
      g.moveTo(p0.x, p0.y);
      g.lineTo(p1.x, p1.y);
      g.stroke();
      g.beginPath();
      g.arc(p1.x, p1.y, r, 0, Math.PI * 2);
      g.fill();
      g.restore();
    };

    if (state.tool === "protect") {
      state.protectEnabled = true;
      drawOn(state.protectCanvas, "rgba(52, 211, 153, 1)", false);
      drawOn(state.addCanvas, "rgba(0,0,0,1)", true);
      drawOn(state.blobExcludeCanvas, "rgba(0,0,0,1)", true);
    } else if (state.tool === "add") {
      drawOn(state.addCanvas, "rgba(251, 86, 96, 1)", false);
      drawOn(state.protectCanvas, "rgba(0,0,0,1)", true);
      drawOn(state.blobExcludeCanvas, "rgba(0,0,0,1)", true);
    } else if (state.tool === "erase") {
      drawOn(state.protectCanvas, "rgba(0,0,0,1)", true);
      drawOn(state.addCanvas, "rgba(0,0,0,1)", true);
      drawOn(state.blobExcludeCanvas, "rgba(0,0,0,1)", true);
    } else if (state.tool === "restore") {
      const g = state.liveStrokeCanvas.getContext("2d");
      const dist = Math.hypot(p1.x - p0.x, p1.y - p0.y);
      const step = Math.max(1.0, r * 0.18);
      const steps = Math.max(1, Math.ceil(dist / step));
      const hRatio = Math.max(0, Math.min(0.98, state.brushHardness / 100));
      g.save();
      g.globalCompositeOperation = "source-over";
      for (let i = 0; i <= steps; i++) {
        const frac = i / steps;
        const cx = p0.x + (p1.x - p0.x) * frac;
        const cy = p0.y + (p1.y - p0.y) * frac;
        const grad = g.createRadialGradient(cx, cy, r * hRatio, cx, cy, Math.max(r * hRatio + 0.5, r));
        grad.addColorStop(0, "rgba(255,255,255,1)");
        grad.addColorStop(1, "rgba(255,255,255,0)");
        g.fillStyle = grad;
        g.beginPath();
        g.arc(cx, cy, r, 0, Math.PI * 2);
        g.fill();
      }
      g.restore();
      state.liveStrokeHasPixels = true;
    } else if (state.tool === "touchup") {
      drawOn(state.liveStrokeCanvas, "rgba(79,179,255,1)", false);
      state.liveStrokeHasPixels = true;
    }
  }

  async function commitPostCleanStroke() {
    if (!state.sessionId || !state.cleanedImg || !state.liveStrokePoints.length) {
      clearLiveStroke();
      render();
      return;
    }
    const tool = state.tool;
    const pts = state.liveStrokePoints.slice();
    const radiusNorm = (state.brushRadius / state.zoom) / Math.max(1, Math.max(state.prevW, state.prevH));
    const hardnessNorm = Math.max(0, Math.min(1, state.brushHardness / 100.0));
    state.postEditBusy = true;
    syncUndoRedoButtons();
    setStatus(t(tool === "restore" ? "status_restoring" : "status_touchup_busy"));

    try {
      const endpoint =
        tool === "restore"
          ? `/api/session/${state.sessionId}/restore-stroke`
          : `/api/session/${state.sessionId}/touchup-stroke`;
      const body =
        tool === "restore"
          ? { points: pts, radius_norm: radiusNorm, hardness: hardnessNorm }
          : {
              points: pts,
              radius_norm: radiusNorm,
              method: $("healer-select").value,
              grain_match: parseInt($("grain-match").value, 10) / 100.0,
              feather_sigma: 1.4,
              hardness: hardnessNorm,
            };
      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || t("err_post_edit"));
      }
      const data = await res.json();
      state.cleanedImg = await loadImg(data.cleaned_url);
      state.speckCacheKey = "";
      state.canPostUndo = !!data.can_undo;
      state.canPostRedo = !!data.can_redo;
      state.resultDonated = false;
      syncDonateButtons();
      clearLiveStroke();
      render();
      setStatus(
        t(tool === "restore" ? "status_restored" : "status_touchup_done", {
          ms: Math.round(data.elapsed_ms || 0),
        })
      );
    } catch (err) {
      clearLiveStroke();
      render();
      setStatus(formatErr(err.message));
    } finally {
      state.postEditBusy = false;
      syncUndoRedoButtons();
    }
  }

  function updateBrushCursor(clientX, clientY) {
    const showAltBlob = state.altHeld && state.viewMode === "mask" && state.tool !== "eyedropper" && !state.spaceHeld;
    canvas.classList.toggle("alt-remove-blob", showAltBlob);
    const isBrush = BRUSH_TOOLS.includes(state.tool) && !state.spaceHeld && !showAltBlob && state.origImg;
    if (!isBrush) {
      brushCursor.classList.add("hidden");
      return;
    }
    const rect = stage.getBoundingClientRect();
    const d = state.brushRadius * 2;
    brushCursor.classList.remove("hidden");
    brushCursor.style.width = `${d}px`;
    brushCursor.style.height = `${d}px`;
    brushCursor.style.left = `${clientX - rect.left}px`;
    brushCursor.style.top = `${clientY - rect.top}px`;
    const colorMap = {
      protect: "#34d399",
      add: "#fb5660",
      erase: "#ffffff",
      restore: "#f59e0b",
      touchup: "#4fb3ff",
    };
    brushCursor.style.borderColor = colorMap[state.tool] || "#ffffff";
    const showInner = POST_TOOLS.includes(state.tool);
    brushCursorInner.classList.toggle("hidden", !showInner);
    if (showInner) {
      const innerD = Math.max(2, d * (state.brushHardness / 100));
      brushCursorInner.style.width = `${innerD}px`;
      brushCursorInner.style.height = `${innerD}px`;
    }
  }

  canvas.addEventListener("pointerdown", (e) => {
    if (!state.origImg) return;
    canvas.setPointerCapture(e.pointerId);
    const rect = canvas.getBoundingClientRect();
    const sx = e.clientX - rect.left;
    const sy = e.clientY - rect.top;

    if (state.tool === "pan" || state.spaceHeld || e.button === 1) {
      state.isPanning = true;
      state.lastMouseX = e.clientX;
      state.lastMouseY = e.clientY;
      canvas.classList.add("panning");
      return;
    }

    if (e.button === 0 && e.altKey && state.viewMode === "mask" && state.tool !== "eyedropper") {
      const pt = screenToImg(sx, sy);
      if (pt.x >= 0 && pt.x <= state.prevW && pt.y >= 0 && pt.y <= state.prevH) {
        removeMaskBlobAt(pt.x, pt.y);
      }
      return;
    }

    if (e.button === 0 && state.tool === "lasso") {
      if (state.viewMode !== "mask") setViewMode("mask");
      const pt = screenToImg(sx, sy);
      if (state.lassoMode === "poly" && state.lassoPoints.length >= 3) {
        const sp0 = imgToScreen(state.lassoPoints[0].x, state.lassoPoints[0].y);
        if (Math.hypot(sx - sp0.x, sy - sp0.y) <= 12) {
          commitLassoPolygon();
          return;
        }
      }
      state.lassoPointerDown = true;
      state.lassoDragStartScreen = { x: sx, y: sy };
      if (!state.lassoMode) {
        state.lassoMode = "poly";
        state.lassoPoints = [pt];
      } else if (state.lassoMode === "poly") {
        state.lassoPoints.push(pt);
      }
      render();
      return;
    }

    if (e.button === 0 && state.tool === "eyedropper") {
      const pt = screenToImg(sx, sy);
      if (pt.x >= 0 && pt.x <= state.prevW && pt.y >= 0 && pt.y <= state.prevH) {
        const nx = Math.max(0, Math.min(1, pt.x / Math.max(1, state.prevW - 1)));
        const ny = Math.max(0, Math.min(1, pt.y / Math.max(1, state.prevH - 1)));
        addEyedropperSample(nx, ny, e.altKey, e.shiftKey);
      }
      return;
    }

    if (e.button === 0 && POST_TOOLS.includes(state.tool)) {
      if (!state.cleanedImg || state.postEditBusy) return;
      if (state.viewMode !== "after" && state.viewMode !== "split" && state.viewMode !== "sidebyside") {
        setViewMode("after");
      }
      const pt = state.viewMode === "sidebyside"
        ? screenToImg(sx, sy, { pane: "right" })
        : screenToImg(sx, sy);
      if (state.viewMode === "sidebyside" && sx < rect.width * 0.5) return;
      if (pt.x < 0 || pt.x > state.prevW || pt.y < 0 || pt.y > state.prevH) return;
      clearLiveStroke();
      state.isPainting = true;
      state.lastImgPt = pt;
      const nx = Math.max(0, Math.min(1, pt.x / Math.max(1, state.prevW - 1)));
      const ny = Math.max(0, Math.min(1, pt.y / Math.max(1, state.prevH - 1)));
      state.liveStrokePoints.push([nx, ny]);
      paintStroke(pt, pt);
      render();
      return;
    }

    if (e.button === 0) {
      if (state.viewMode !== "mask") setViewMode("mask");
      pushUndo();
      state.isPainting = true;
      const pt = screenToImg(sx, sy);
      state.lastImgPt = pt;
      paintStroke(pt, pt);
      render();
    }
  });

  canvas.addEventListener("dblclick", (e) => {
    if (state.tool === "lasso" && state.lassoMode === "poly" && state.lassoPoints.length >= 3) {
      e.preventDefault();
      commitLassoPolygon();
    }
  });

  canvas.addEventListener("pointermove", (e) => {
    updateBrushCursor(e.clientX, e.clientY);
    if (!state.origImg) return;

    const rect = canvas.getBoundingClientRect();
    state.hoverScreenX = e.clientX - rect.left;
    state.hoverScreenY = e.clientY - rect.top;

    if (state.isPanning) {
      state.panX += e.clientX - state.lastMouseX;
      state.panY += e.clientY - state.lastMouseY;
      state.lastMouseX = e.clientX;
      state.lastMouseY = e.clientY;
      render();
      return;
    }

    if (state.tool === "lasso" && state.lassoPointerDown && state.lassoDragStartScreen) {
      const moved = Math.hypot(
        state.hoverScreenX - state.lassoDragStartScreen.x,
        state.hoverScreenY - state.lassoDragStartScreen.y
      );
      if (state.lassoMode === "poly" && moved > 6) {
        state.lassoMode = "freehand";
      }
      if (state.lassoMode === "freehand") {
        const pt = screenToImg(state.hoverScreenX, state.hoverScreenY);
        const last = state.lassoPoints[state.lassoPoints.length - 1];
        if (!last || Math.hypot(pt.x - last.x, pt.y - last.y) >= 2.0) {
          state.lassoPoints.push(pt);
          render();
        }
        return;
      }
    }

    if (state.isPainting) {
      const pt = state.viewMode === "sidebyside" && POST_TOOLS.includes(state.tool)
        ? screenToImg(state.hoverScreenX, state.hoverScreenY, { pane: "right" })
        : screenToImg(state.hoverScreenX, state.hoverScreenY);
      if (POST_TOOLS.includes(state.tool)) {
        const prev = state.lastImgPt;
        if (!prev || Math.hypot(pt.x - prev.x, pt.y - prev.y) >= 1.5) {
          const nx = Math.max(0, Math.min(1, pt.x / Math.max(1, state.prevW - 1)));
          const ny = Math.max(0, Math.min(1, pt.y / Math.max(1, state.prevH - 1)));
          state.liveStrokePoints.push([nx, ny]);
          paintStroke(prev || pt, pt);
          state.lastImgPt = pt;
          render();
        }
        return;
      }
      paintStroke(state.lastImgPt || pt, pt);
      state.lastImgPt = pt;
      render();
      return;
    }

    if (
      (state.tool === "eyedropper" && !state.spaceHeld) ||
      (state.tool === "lasso" && state.lassoMode === "poly") ||
      (state.viewMode === "sidebyside" && POST_TOOLS.includes(state.tool))
    ) {
      render();
    }
  });

  canvas.addEventListener("pointerup", () => {
    if (state.isPanning) {
      state.isPanning = false;
      canvas.classList.remove("panning");
    }
    if (state.tool === "lasso" && state.lassoPointerDown) {
      state.lassoPointerDown = false;
      state.lassoDragStartScreen = null;
      if (state.lassoMode === "freehand") {
        commitLassoPolygon();
      }
      return;
    }
    if (state.isPainting) {
      state.isPainting = false;
      state.lastImgPt = null;
      if (POST_TOOLS.includes(state.tool)) {
        commitPostCleanStroke();
      } else {
        syncProtectMaskControls();
        scheduleMaskUpdate(20, true);
      }
    }
  });

  canvas.addEventListener("pointerleave", () => {
    brushCursor.classList.add("hidden");
    state.hoverScreenX = null;
    state.hoverScreenY = null;
    if (state.tool === "eyedropper") render();
  });

  // Prevent accidental WebView2 / browser UI zooming on Ctrl + Wheel anywhere
  window.addEventListener(
    "wheel",
    (e) => {
      if (e.ctrlKey || e.metaKey) e.preventDefault();
    },
    { passive: false }
  );

  // Proportional Ctrl + Scroll brush resizing anywhere inside the viewport
  viewport.addEventListener(
    "wheel",
    (e) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      if (!state.origImg) return;
      const rect = stage.getBoundingClientRect();
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      stepBrushProportional(e.deltaY < 0 ? 1 : -1, { x: sx, y: sy });
    },
    { passive: false }
  );

  canvas.addEventListener(
    "wheel",
    (e) => {
      if (!state.origImg) return;
      if (e.ctrlKey || e.metaKey) return;
      e.preventDefault();
      const rect = canvas.getBoundingClientRect();
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      state.hoverScreenX = sx;
      state.hoverScreenY = sy;
      const before = screenToImg(sx, sy);
      const is2Up = state.viewMode === "sidebyside" && state.cleanedImg && !state.holdBefore;
      const oxBefore = is2Up ? getActiveOriginX(sx, rect) : state.panX;
      const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
      state.zoom = Math.max(0.08, Math.min(8.0, state.zoom * factor));
      const newOx = sx - before.x * state.zoom;
      state.panX = is2Up ? state.panX + (newOx - oxBefore) : newOx;
      state.panY = sy - before.y * state.zoom;
      updateZoomLabel();
      render();
    },
    { passive: false }
  );

  // ---------- Sliders & Controls ----------
  function syncSliderFill(el) {
    const min = parseFloat(el.min || "0");
    const max = parseFloat(el.max || "100");
    const val = parseFloat(el.value || "0");
    const pct = max > min ? ((val - min) / (max - min)) * 100 : 0;
    el.style.setProperty("--fill", `${Math.max(0, Math.min(100, pct)).toFixed(1)}%`);
  }

  const MASK_PRESETS = {
    silt: {
      sensitivity: "0.68",
      "halo-px": "1",
      "min-area": "2",
      "max-area": "4500",
      roundness: "0.20",
      "max-bg": "0.88",
    },
    balanced: {
      sensitivity: "0.55",
      "halo-px": "3",
      "min-area": "3",
      "max-area": "18000",
      roundness: "0.25",
      "max-bg": "0.88",
    },
    bokeh: {
      sensitivity: "0.48",
      "halo-px": "4",
      "min-area": "12",
      "max-area": "35000",
      roundness: "0.30",
      "max-bg": "0.90",
    },
  };
  const SLIDER_FMTS = {
    sensitivity: (v) => Number(v).toFixed(2),
    "halo-px": (v) => `${v} px`,
    "min-area": (v) => `${v} px`,
    "max-area": (v) => `${v} px`,
    roundness: (v) => Number(v).toFixed(2),
    "max-bg": (v) => Number(v).toFixed(2),
  };

  function syncActivePreset() {
    let matched = "";
    for (const [name, vals] of Object.entries(MASK_PRESETS)) {
      if (Object.entries(vals).every(([k, v]) => Number($(k).value) === Number(v))) {
        matched = name;
        break;
      }
    }
    for (const name of Object.keys(MASK_PRESETS)) {
      $(`preset-${name}`)?.classList.toggle("active", name === matched);
    }
  }

  for (const [name, vals] of Object.entries(MASK_PRESETS)) {
    $(`preset-${name}`)?.addEventListener("click", () => {
      for (const [k, v] of Object.entries(vals)) {
        const el = $(k);
        el.value = v;
        $(`${k}-val`).textContent = SLIDER_FMTS[k](v);
        syncSliderFill(el);
      }
      syncActivePreset();
      if (state.origImg && state.viewMode !== "mask") setViewMode("mask");
      if (state.sessionId) requestMaskUpdate();
    });
  }

  function bindSlider(id, valId, fmt, triggersMask = true) {
    const el = $(id);
    const out = $(valId);
    const update = (fromUser) => {
      out.textContent = fmt(el.value);
      syncSliderFill(el);
      if (id in SLIDER_FMTS) syncActivePreset();
      if (triggersMask && fromUser) scheduleMaskUpdate(55, true);
    };
    el.addEventListener("input", () => update(true));
    // Lightroom-style double-click resets any individual slider to its default
    el.addEventListener("dblclick", () => {
      if (el.dataset.default !== undefined) {
        el.value = el.dataset.default;
        update(true);
      }
    });
    update(false);
  }

  bindSlider("sample-tolerance", "sample-tolerance-val", (v) => Number(v).toFixed(2));
  bindSlider("sensitivity", "sensitivity-val", (v) => Number(v).toFixed(2));
  bindSlider("min-area", "min-area-val", (v) => `${v} px`);
  bindSlider("max-area", "max-area-val", (v) => `${v} px`);
  bindSlider("roundness", "roundness-val", (v) => Number(v).toFixed(2));
  bindSlider("max-bg", "max-bg-val", (v) => Number(v).toFixed(2));
  bindSlider("halo-px", "halo-px-val", (v) => `${v} px`);
  bindSlider("grain-match", "grain-match-val", (v) => `${v}%`, false);

  $("mask-opacity").addEventListener("input", (e) => {
    state.maskOpacity = parseInt(e.target.value, 10) / 100.0;
    $("mask-opacity-val").textContent = `${e.target.value}%`;
    syncSliderFill(e.target);
    if (state.origImg && state.viewMode !== "mask") setViewMode("mask");
    render();
  });
  syncSliderFill($("mask-opacity"));

  $("mask-opacity").addEventListener("dblclick", (e) => {
    e.target.value = e.target.dataset.default || "70";
    e.target.dispatchEvent(new Event("input"));
  });

  const BRUSH_MIN = 4;
  const BRUSH_MAX = 300;

  function setBrushRadius(val, { updateInput = true } = {}) {
    const clamped = Math.max(BRUSH_MIN, Math.min(BRUSH_MAX, Math.round(val)));
    state.brushRadius = clamped;
    $("brush-size").value = String(clamped);
    syncSliderFill($("brush-size"));
    if (updateInput) {
      $("brush-size-input").value = String(clamped);
    }
    if (!brushCursor.classList.contains("hidden")) {
      const d = clamped * 2;
      brushCursor.style.width = `${d}px`;
      brushCursor.style.height = `${d}px`;
    }
  }

  function stepBrushProportional(direction, hudPos = null) {
    const step = Math.max(2, Math.round(state.brushRadius * 0.14));
    setBrushRadius(state.brushRadius + direction * step);
    if (hudPos) {
      const d = state.brushRadius * 2;
      brushCursor.classList.remove("hidden");
      brushCursor.style.width = `${d}px`;
      brushCursor.style.height = `${d}px`;
      brushCursor.style.left = `${hudPos.x}px`;
      brushCursor.style.top = `${hudPos.y}px`;
      brushCursor.style.borderColor = TOOL_DOT_COLORS[state.tool] || "#ffffff";

      brushHud.textContent = `${state.brushRadius} px`;
      brushHud.style.left = `${Math.max(8, Math.min(stage.clientWidth - 70, hudPos.x + 18))}px`;
      brushHud.style.top = `${Math.max(12, hudPos.y - 26)}px`;
      brushHud.classList.remove("hidden");

      if (state.brushHudTimer) clearTimeout(state.brushHudTimer);
      state.brushHudTimer = setTimeout(() => {
        brushHud.classList.add("hidden");
        if (!BRUSH_TOOLS.includes(state.tool) || state.spaceHeld) {
          brushCursor.classList.add("hidden");
        }
      }, 650);
    }
  }

  $("brush-size").addEventListener("input", (e) => {
    setBrushRadius(parseInt(e.target.value, 10));
  });
  syncSliderFill($("brush-size"));

  function setBrushHardness(val, { showHud = false } = {}) {
    const clamped = Math.max(0, Math.min(100, Math.round(val)));
    state.brushHardness = clamped;
    $("brush-hardness").value = String(clamped);
    $("brush-hardness-val").textContent = `${clamped}%`;
    syncSliderFill($("brush-hardness"));
    if (POST_TOOLS.includes(state.tool) && !brushCursor.classList.contains("hidden")) {
      const innerD = Math.max(2, state.brushRadius * 2 * (clamped / 100));
      brushCursorInner.style.width = `${innerD}px`;
      brushCursorInner.style.height = `${innerD}px`;
    }
    if (showHud) {
      brushHud.textContent = `${t("lbl_hardness")} ${clamped}%`;
      brushHud.style.left = `${Math.max(12, Math.min(stage.clientWidth - 110, (state.hoverScreenX || stage.clientWidth * 0.5) + 18))}px`;
      brushHud.style.top = `${Math.max(12, (state.hoverScreenY || stage.clientHeight * 0.5) - 26)}px`;
      brushHud.classList.remove("hidden");
      if (state.brushHudTimer) clearTimeout(state.brushHudTimer);
      state.brushHudTimer = setTimeout(() => brushHud.classList.add("hidden"), 700);
    }
  }

  $("brush-hardness").addEventListener("input", (e) => setBrushHardness(parseInt(e.target.value, 10)));
  $("brush-hardness").addEventListener("dblclick", (e) => {
    setBrushHardness(parseInt(e.target.dataset.default || "50", 10));
  });
  syncSliderFill($("brush-hardness"));

  $("speck-gain").addEventListener("input", (e) => {
    state.speckGain = parseInt(e.target.value, 10);
    $("speck-gain-val").textContent = `${state.speckGain}×`;
    syncSliderFill(e.target);
    state.speckCacheKey = "";
    render();
  });
  $("speck-gain").addEventListener("dblclick", (e) => {
    e.target.value = e.target.dataset.default || "14";
    e.target.dispatchEvent(new Event("input"));
  });
  syncSliderFill($("speck-gain"));

  $("brush-size").addEventListener("dblclick", (e) => {
    setBrushRadius(parseInt(e.target.dataset.default || "48", 10));
  });

  $("brush-size-input").addEventListener("focus", (e) => {
    e.target.select();
  });

  $("brush-size-input").addEventListener("input", (e) => {
    const raw = e.target.value.trim();
    if (raw === "") return;
    const num = Number(raw);
    if (Number.isFinite(num)) {
      // Update slider & brush live without rewriting the user's in-progress digits
      setBrushRadius(num, { updateInput: false });
    }
  });

  function commitBrushInput() {
    const inp = $("brush-size-input");
    const num = Number(inp.value.trim());
    if (Number.isFinite(num) && inp.value.trim() !== "") {
      setBrushRadius(num, { updateInput: true });
    } else {
      inp.value = String(state.brushRadius);
    }
  }

  $("brush-size-input").addEventListener("change", commitBrushInput);
  $("brush-size-input").addEventListener("blur", commitBrushInput);
  $("brush-size-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      commitBrushInput();
      e.target.blur();
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.target.value = String(state.brushRadius);
      e.target.blur();
    } else if (e.shiftKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      e.preventDefault();
      setBrushRadius(state.brushRadius + (e.key === "ArrowUp" ? 10 : -10));
    }
  });

  $("btn-reset-params").addEventListener("click", (e) => {
    e.preventDefault();
    e.stopPropagation();
    const defaults = {
      sensitivity: "0.55",
      "min-area": "3",
      "max-area": "18000",
      roundness: "0.25",
      "max-bg": "0.88",
      "halo-px": "3",
    };
    for (const [k, v] of Object.entries(defaults)) {
      $(k).value = v;
      $(k).dispatchEvent(new Event("input"));
    }
    syncActivePreset();
  });

  $("btn-zoom-fit").addEventListener("click", fitToView);
  $("btn-zoom-100").addEventListener("click", zoomTo100);

  $("detector-select").addEventListener("change", async () => {
    if (!state.sessionId) return;
    const det = $("detector-select").value;
    setBusy(true, t("busy_redetect", { det }));
    try {
      const res = await fetch(`/api/session/${state.sessionId}/redetect?detector=${encodeURIComponent(det)}`, {
        method: "POST",
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || t("err_redetect"));
      }
      const data = await res.json();
      setViewMode("mask");
      await requestMaskUpdate();
      setStatus(t("status_redetected", { det: data.detector, ms: data.detect_ms }));
    } catch (err) {
      await showAppAlert(err.message);
    } finally {
      setBusy(false);
    }
  });

  // ---------- Keyboard Shortcuts ----------
  window.addEventListener("keydown", (e) => {
    if (e.key === "Shift") {
      state.shiftHeld = true;
      if (state.tool === "eyedropper") render();
    }
    if (e.key === "Alt") {
      state.altHeld = true;
      if (state.origImg && state.viewMode === "mask" && state.tool !== "eyedropper") {
        canvas.classList.add("alt-remove-blob");
        brushCursor.classList.add("hidden");
      }
    }
    const tag = e.target.tagName;
    const isTextInput =
      tag === "TEXTAREA" ||
      tag === "SELECT" ||
      (tag === "INPUT" && !["range", "checkbox", "radio", "button"].includes((e.target.type || "").toLowerCase()));
    if (isTextInput) return;
    if (!$("app-dialog-modal").classList.contains("hidden") || state.autoProtectBusy) {
      return;
    }
    if (
      !$("welcome-consent-modal").classList.contains("hidden") ||
      !$("feedback-modal").classList.contains("hidden") ||
      !$("donate-modal").classList.contains("hidden") ||
      !$("external-modal").classList.contains("hidden") ||
      !$("help-modal").classList.contains("hidden") ||
      !$("about-modal").classList.contains("hidden")
    ) {
      if (e.key === "Escape") {
        $("feedback-modal").classList.add("hidden");
        $("donate-modal").classList.add("hidden");
        $("external-modal").classList.add("hidden");
        $("help-modal").classList.add("hidden");
        $("about-modal").classList.add("hidden");
      }
      return;
    }

    const lowerKey = e.key.toLowerCase();
    const hasAccel = e.ctrlKey || e.metaKey;

    if (e.key === "Escape") {
      if (!$("recent-dropdown").classList.contains("hidden")) {
        closeRecentDropdown();
        return;
      }
      if (state.lassoPoints.length) {
        clearLasso();
        render();
        setStatus(t("status_lasso_cancelled"));
        return;
      }
    }

    if (hasAccel && !e.altKey) {
      if (lowerKey === "o") {
        e.preventDefault();
        triggerOpenPhoto();
        return;
      }
      if (lowerKey === "s") {
        e.preventDefault();
        if (state.cleanedImg) {
          triggerExport({ forceSaveAs: e.shiftKey });
        } else {
          setStatus(t("status_clean_before_save"));
        }
        return;
      }
      if (e.key === "0") {
        e.preventDefault();
        fitToView();
        return;
      }
      if (e.key === "1") {
        e.preventDefault();
        zoomTo100();
        return;
      }
      if (lowerKey === "z") {
        e.preventDefault();
        if (e.shiftKey) handleRedo();
        else handleUndo();
        return;
      }
      if (lowerKey === "y") {
        e.preventDefault();
        handleRedo();
        return;
      }
      return;
    }

    if (e.altKey) return;

    if (state.tool === "lasso" && state.lassoMode === "poly" && state.lassoPoints.length > 0) {
      if (e.key === "Enter" && state.lassoPoints.length >= 3) {
        e.preventDefault();
        commitLassoPolygon();
        return;
      }
      if (e.key === "Backspace") {
        e.preventDefault();
        state.lassoPoints.pop();
        if (!state.lassoPoints.length) state.lassoMode = null;
        render();
        return;
      }
    }

    if (e.code === "Space") {
      e.preventDefault();
      state.spaceHeld = true;
      canvas.classList.remove("painting", "eyedropper", "lasso");
      brushCursor.classList.add("hidden");
    } else if (e.shiftKey && (e.key === "{" || e.key === "[")) {
      setBrushHardness(state.brushHardness - 10, { showHud: true });
    } else if (e.shiftKey && (e.key === "}" || e.key === "]")) {
      setBrushHardness(state.brushHardness + 10, { showHud: true });
    } else if (e.shiftKey && lowerKey === "p") {
      e.preventDefault();
      toggleProtectMask();
    } else if (e.shiftKey && lowerKey === "i") {
      e.preventDefault();
      invertProtectMask();
    } else if (lowerKey === "h") {
      setTool("pan");
    } else if (lowerKey === "i") {
      setTool("eyedropper");
    } else if (lowerKey === "s") {
      runAutoProtect();
    } else if (lowerKey === "p") {
      setTool("protect");
    } else if (lowerKey === "l") {
      setTool("lasso");
    } else if (lowerKey === "a") {
      setTool("add");
    } else if (lowerKey === "e") {
      setTool("erase");
    } else if (lowerKey === "t") {
      if (state.cleanedImg) setTool("touchup");
    } else if (lowerKey === "r") {
      if (state.cleanedImg) setTool("restore");
    } else if (lowerKey === "o") {
      cycleMaskColorMode();
    } else if (lowerKey === "v") {
      if (state.cleanedImg) toggleSpeckFinder();
    } else if (lowerKey === "m") {
      if (state.viewMode === "mask" && state.cleanedImg) {
        setViewMode("split");
      } else {
        setViewMode("mask");
      }
    } else if (e.key === "0") {
      fitToView();
    } else if (e.key === "1") {
      zoomTo100();
    } else if (e.key === "[") {
      stepBrushProportional(-1);
    } else if (e.key === "]") {
      stepBrushProportional(1);
    } else if (e.key === "?") {
      e.preventDefault();
      openHelpModal("tools");
    } else if (e.key === "\\") {
      if (state.origImg) {
        state.holdBefore = true;
        splitHandle.classList.add("hidden");
        render();
      }
    }
  });

  window.addEventListener("keyup", (e) => {
    if (e.key === "Shift") {
      state.shiftHeld = false;
      if (state.tool === "eyedropper") render();
    }
    if (e.key === "Alt") {
      state.altHeld = false;
      canvas.classList.remove("alt-remove-blob");
    }
    if (e.code === "Space") {
      state.spaceHeld = false;
      canvas.classList.toggle("painting", BRUSH_TOOLS.includes(state.tool));
      canvas.classList.toggle("eyedropper", state.tool === "eyedropper");
      canvas.classList.toggle("lasso", state.tool === "lasso");
    } else if (e.key === "\\") {
      state.holdBefore = false;
      if (state.viewMode === "split" && state.cleanedImg) {
        splitHandle.classList.remove("hidden");
      }
      render();
    }
  });

  window.addEventListener("blur", () => {
    if (state.shiftHeld) {
      state.shiftHeld = false;
      if (state.tool === "eyedropper") render();
    }
    if (state.altHeld) {
      state.altHeld = false;
      canvas.classList.remove("alt-remove-blob");
    }
  });

  // ---------- Client Lifecycle Signaling ----------
  const CLIENT_ID =
    window.crypto && typeof window.crypto.randomUUID === "function"
      ? window.crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  let _goodbyeSent = false;

  function sendClientHeartbeat() {
    fetch("/api/client/heartbeat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ client_id: CLIENT_ID }),
      keepalive: true,
    }).catch(() => {});
  }

  function sendClientGoodbye() {
    if (_goodbyeSent) return;
    _goodbyeSent = true;
    const url = `/api/client/goodbye?client_id=${encodeURIComponent(CLIENT_ID)}`;
    if (navigator.sendBeacon && navigator.sendBeacon(url)) {
      return;
    }
    fetch(url, { method: "POST", keepalive: true }).catch(() => {});
  }

  sendClientHeartbeat();
  setInterval(sendClientHeartbeat, 4000);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      _goodbyeSent = false;
      sendClientHeartbeat();
    }
  });
  window.addEventListener("pageshow", () => {
    _goodbyeSent = false;
    sendClientHeartbeat();
  });
  window.addEventListener("pagehide", sendClientGoodbye);
  window.addEventListener("beforeunload", sendClientGoodbye);

  // Boot with Turkish default (or saved preference)
  window.I18N.applyDomTranslations();
  renderPhotoMeta();
  setStatus(t("status_ready"));
  setShareTrainingConsent(state.shareTrainingEnabled, false);
  setMaskColorMode(state.maskColorMode, { announce: false });
  syncActivePreset();
  renderSampleChips();
  syncFloatingContextDock();
  syncFooterDock();
  syncProtectMaskControls();
  refreshStatus();
  refreshRecentFiles();
  checkForUpdates();

  // Auto-open photo passed via command line / "Open With -> Gırgır" / Lightroom Edit In
  fetch("/api/startup-file")
    .then((r) => (r.ok ? r.json() : null))
    .then((data) => {
      if (data && data.path) {
        openLocalPath(data.path, { launchedFromArg: !!data.launched_from_arg });
      }
    })
    .catch(() => {});

  // Show first-launch AI training privacy & opt-out notice once;
  // show the compact ML support notification card on every app open.
  if (!localStorage.getItem("girgir_onboarding_seen")) {
    openWelcomeConsentModal();
  } else {
    setTimeout(showMlSupportToast, 600);
  }
})();
