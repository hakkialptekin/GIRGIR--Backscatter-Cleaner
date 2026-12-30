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
    cleanedImg: null,
    maskImg: null,

    // Offscreen brush canvases at preview resolution
    protectCanvas: document.createElement("canvas"),
    addCanvas: document.createElement("canvas"),
    liveStrokeCanvas: document.createElement("canvas"),
    liveStrokeCompCanvas: document.createElement("canvas"),
    liveStrokePoints: [],
    liveStrokeHasPixels: false,
    history: [],
    redoHistory: [],

    // Eyedropper samples [{id, nx, ny, peak_rgb, est_area_px, negative, ...}]
    samples: [],
    negativeSamples: [],

    // Local disk path metadata (native pywebview desktop mode)
    sourcePath: "",
    sourceDir: "",

    // View mode: 'mask' | 'split' | 'after' | 'before'
    viewMode: "mask",
    holdBefore: false,

    // Transform
    zoom: 1,
    panX: 0,
    panY: 0,
    splitPos: 0.5,
    draggingSplit: false,

    // Interaction
    tool: "pan", // pan | eyedropper | protect | add | erase | touchup | restore
    spaceHeld: false,
    shiftHeld: false,
    isPanning: false,
    isPainting: false,
    lastMouseX: 0,
    lastMouseY: 0,
    hoverScreenX: null,
    hoverScreenY: null,
    lastImgPt: null,
    brushRadius: 48,
    maskOpacity: 0.70,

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
  };

  const canvas = $("main-canvas");
  const ctx = canvas.getContext("2d");
  const stage = $("canvas-stage");
  const viewport = $("viewport");
  const splitHandle = $("split-handle");
  const brushCursor = $("brush-cursor");
  const brushHud = $("brush-hud");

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

  function formatErr(msg) {
    return t("err_prefix", { msg });
  }

  function setStatus(msg) {
    const el = $("status-msg");
    el.textContent = msg;
    el.title = msg;
  }

  function setBusy(visible, text = null, { showProgress = false, cancellable = false } = {}) {
    $("busy-text").textContent = text || t("busy_default");
    $("busy-overlay").classList.toggle("hidden", !visible);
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
    return !!(state.cleanedImg && (state.viewMode === "after" || state.viewMode === "split"));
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

  function syncPostCleanTools() {
    const hasCleaned = !!state.cleanedImg;
    $("tool-touchup").disabled = !hasCleaned;
    $("tool-restore").disabled = !hasCleaned;
    if (!hasCleaned && (state.tool === "touchup" || state.tool === "restore")) {
      state.tool = "pan";
      for (const tName of ["pan", "eyedropper", "protect", "add", "erase", "touchup", "restore"]) {
        $(`tool-${tName}`).classList.toggle("active", tName === "pan");
      }
      canvas.classList.remove("painting", "eyedropper");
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
    const revertBtn = $("btn-revert");
    const fmtSel = $("export-fmt");
    const exportBtn = $("btn-export");

    if (inResultView) {
      healBtn.classList.add("hidden");
      revertBtn.classList.remove("hidden");
      fmtSel.classList.remove("hidden");
      exportBtn.classList.remove("hidden", "btn-subtle");
      exportBtn.classList.add("btn-primary");
      exportBtn.disabled = false;
    } else {
      healBtn.classList.remove("hidden");
      healBtn.disabled = !state.sessionId;
      revertBtn.classList.add("hidden");
      fmtSel.classList.add("hidden");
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
    const isBrush = BRUSH_TOOLS.includes(state.tool);
    const isEye = state.tool === "eyedropper";

    if (isBrush) {
      dock.classList.remove("hidden");
      stage.classList.add("has-ctx-dock");
      brushRow.classList.remove("hidden");
      eyeRow.classList.add("hidden");
      $("ctx-tool-dot").style.background = TOOL_DOT_COLORS[state.tool] || "#ffffff";
      $("ctx-tool-name").textContent = t(`tool_${state.tool}`);
    } else if (isEye) {
      dock.classList.remove("hidden");
      stage.classList.add("has-ctx-dock");
      brushRow.classList.add("hidden");
      eyeRow.classList.remove("hidden");
    } else {
      dock.classList.add("hidden");
      stage.classList.remove("has-ctx-dock");
    }
  }

  function setViewMode(mode) {
    if ((mode === "split" || mode === "after") && !state.cleanedImg) {
      mode = "mask";
    }
    state.viewMode = mode;

    const hasCleaned = !!state.cleanedImg;
    $("view-mask").classList.toggle("active", mode === "mask");
    $("view-split").classList.toggle("active", mode === "split");
    $("view-after").classList.toggle("active", mode === "after");
    $("view-before").classList.toggle("active", mode === "before");

    $("view-split").disabled = !hasCleaned;
    $("view-after").disabled = !hasCleaned;
    $("view-before").disabled = !state.origImg;

    if (mode === "mask" && (state.tool === "restore" || state.tool === "touchup")) {
      state.tool = "pan";
      for (const tName of ["pan", "eyedropper", "protect", "add", "erase", "touchup", "restore"]) {
        $(`tool-${tName}`).classList.toggle("active", tName === "pan");
      }
      canvas.classList.remove("painting", "eyedropper");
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
  $("view-after").addEventListener("click", () => setViewMode("after"));
  $("view-before").addEventListener("click", () => setViewMode("before"));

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

  async function applyLoadedSession(data) {
    state.sessionId = data.session_id;
    state.filename = data.filename;
    state.sourcePath = data.source_path || "";
    state.sourceDir = data.source_dir || "";
    state.detectedOwner = data.detected_owner || "";
    state.imgW = data.width;
    state.imgH = data.height;
    state.bitDepth = data.bit_depth;
    state.imgFormat = data.format;
    state.prevW = data.preview_width;
    state.prevH = data.preview_height;
    state.cleanedImg = null;
    state.maskImg = null;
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
    state.liveStrokeCanvas.width = state.prevW;
    state.liveStrokeCanvas.height = state.prevH;
    state.liveStrokeCompCanvas.width = state.prevW;
    state.liveStrokeCompCanvas.height = state.prevH;
    state.protectCanvas.getContext("2d").clearRect(0, 0, state.prevW, state.prevH);
    state.addCanvas.getContext("2d").clearRect(0, 0, state.prevW, state.prevH);
    clearLiveStroke();

    state.origImg = await loadImg(data.original_url);

    $("dropzone").classList.add("hidden");
    stage.classList.remove("hidden");
    $("btn-heal").disabled = false;
    $("btn-auto-protect").disabled = !state.subjectProtectAvailable;
    $("btn-revert").classList.add("hidden");
    $("btn-export").disabled = true;
    $("btn-export-mask").disabled = false;
    $("btn-open-donate").disabled = false;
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

  async function openLocalPath(filePath) {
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
      await applyLoadedSession(data);
    } catch (err) {
      await showAppAlert(err.message);
      setStatus(formatErr(err.message));
    } finally {
      setBusy(false);
    }
  }

  window.__girgirOpenLocalPath = (path) => {
    openLocalPath(path);
  };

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
  function collectMaskPayload() {
    const hasProtect = canvasHasPixels(state.protectCanvas);
    const hasAdd = canvasHasPixels(state.addCanvas);
    return {
      sensitivity: parseFloat($("sensitivity").value),
      min_spot_area: parseInt($("min-area").value, 10),
      max_spot_area: parseInt($("max-area").value, 10),
      roundness: parseFloat($("roundness").value),
      max_bg_brightness: parseFloat($("max-bg").value),
      halo_px: parseInt($("halo-px").value, 10),
      adaptive_halo: true,
      protect_mask_b64: hasProtect ? state.protectCanvas.toDataURL("image/png") : null,
      add_mask_b64: hasAdd ? state.addCanvas.toDataURL("image/png") : null,
      use_eyedropper: state.samples.length > 0,
      eyedropper_combine_auto: $("chk-combine-auto").checked,
      eyedropper_tolerance: parseFloat($("sample-tolerance").value),
    };
  }

  function canvasHasPixels(c) {
    if (!c.width || !c.height) return false;
    const data = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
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
            state.canPostUndo = !!data.can_undo;
            state.canPostRedo = !!data.can_redo;
            clearLiveStroke();
            $("btn-export").disabled = false;
            $("btn-revert").classList.remove("hidden");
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
    state.canPostUndo = false;
    state.canPostRedo = false;
    clearLiveStroke();
    $("btn-export").disabled = true;
    $("btn-revert").classList.add("hidden");
    state.lastHealSec = null;
    $("stat-time").textContent = "—";
    syncPostCleanTools();
    setViewMode("mask");
    syncFooterDock();
    syncUndoRedoButtons();
    await requestMaskUpdate();
    setStatus(t("status_reverted"));
  });

  // ---------- Export (Native Save As + Browser Fallback) ----------
  function defaultSaveExtension(fmt) {
    if (fmt === "tiff16") return ".tif";
    if (fmt === "png16" || fmt === "png") return ".png";
    if (fmt === "jpeg") return ".jpg";
    const m = (state.filename || "").match(/\.[^.]+$/);
    return m ? m[0].toLowerCase() : ".tif";
  }

  $("btn-export").addEventListener("click", async () => {
    if (!state.sessionId || !state.cleanedImg) return;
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
        if (state.shareTrainingEnabled) {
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

    if (state.shareTrainingEnabled) {
      openDonateModal({ precheckConsent: true });
    }
  });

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

  function closeWelcomeConsentModal(acceptedChoice) {
    setShareTrainingConsent(acceptedChoice, true);
    localStorage.setItem("girgir_onboarding_seen", "1");
    $("welcome-consent-modal").classList.add("hidden");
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
    $("btn-donate-upload").disabled = !(consented && state.donateUploadConfigured);
  }

  function openDonateModal({ precheckConsent = false } = {}) {
    if (!state.sessionId) return;
    $("donate-consent").checked = !!precheckConsent;
    $("donate-include-after").disabled = !state.cleanedImg;
    $("donate-include-after").checked = !!state.cleanedImg;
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
    if (!state.sessionId || !$("donate-consent").checked || !state.donateUploadConfigured) return;
    $("btn-donate-upload").disabled = true;
    const isAnon = $("donate-anon-yes").checked;
    const contribName = isAnon ? "" : $("donate-contrib-name").value.trim();
    const fb = $("donate-feedback");
    fb.classList.remove("hidden");
    fb.textContent = isAnon ? t("donate_scrubbing_anon") : t("donate_scrubbing_up");

    try {
      const payload = {
        ...collectMaskPayload(),
        consent_accepted: true,
        include_after: $("donate-include-after").checked && !!state.cleanedImg,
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
      const res = await fetch(`/api/session/${state.sessionId}/donate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || t("err_donate"));
      }

      const data = await res.json();
      const msg = isAnon
        ? t("donate_done_anon", { size: data.size_kb, res: data.resolution })
        : t("donate_done_upload", { size: data.size_kb, res: data.resolution });
      fb.textContent = msg;
      setStatus(msg);
    } catch (err) {
      fb.textContent = formatErr(err.message);
    } finally {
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
    const availW = Math.max(80, rect.width - padL - padR);
    const availH = Math.max(80, rect.height - padT - padB);
    const scale = Math.min(availW / state.prevW, availH / state.prevH, 1.5);
    state.zoom = Math.max(0.05, scale);
    state.panX = padL + (availW - state.prevW * state.zoom) / 2;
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

  function screenToImg(sx, sy) {
    return {
      x: (sx - state.panX) / state.zoom,
      y: (sy - state.panY) / state.zoom,
    };
  }

  function imgToScreen(ix, iy) {
    return {
      x: state.panX + ix * state.zoom,
      y: state.panY + iy * state.zoom,
    };
  }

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

  function drawLivePostStrokeOverlay(effectiveMode, rect, drawW, drawH) {
    if (!state.liveStrokeHasPixels || (effectiveMode !== "after" && effectiveMode !== "split")) return;
    if (!state.cleanedImg || !state.origImg) return;

    ctx.save();
    if (effectiveMode === "split") {
      const splitX = rect.width * state.splitPos;
      ctx.beginPath();
      ctx.rect(splitX, 0, rect.width - splitX, rect.height);
      ctx.clip();
    }

    if (state.tool === "restore") {
      // Live 60fps preview of original pixels painted back onto the cleaned image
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
      ctx.drawImage(comp, state.panX, state.panY, drawW, drawH);
    } else if (state.tool === "touchup") {
      ctx.globalAlpha = 0.45;
      ctx.drawImage(state.liveStrokeCanvas, state.panX, state.panY, drawW, drawH);
    }
    ctx.restore();
  }

  function render() {
    const rect = stage.getBoundingClientRect();
    ctx.clearRect(0, 0, rect.width, rect.height);
    if (!state.origImg) return;

    ctx.save();
    ctx.imageSmoothingEnabled = state.zoom < 2.5;

    const drawW = state.prevW * state.zoom;
    const drawH = state.prevH * state.zoom;

    const effectiveMode = state.holdBefore ? "before" : state.viewMode;

    if (effectiveMode === "split" && state.cleanedImg) {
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
      ctx.drawImage(state.cleanedImg, state.panX, state.panY, drawW, drawH);
      ctx.restore();
    } else if (effectiveMode === "after" && state.cleanedImg) {
      ctx.drawImage(state.cleanedImg, state.panX, state.panY, drawW, drawH);
    } else {
      ctx.drawImage(state.origImg, state.panX, state.panY, drawW, drawH);
    }

    drawLivePostStrokeOverlay(effectiveMode, rect, drawW, drawH);

    if (effectiveMode === "mask") {
      if (state.maskImg && state.maskOpacity > 0.01) {
        ctx.save();
        ctx.globalAlpha = state.maskOpacity;
        ctx.drawImage(state.maskImg, state.panX, state.panY, drawW, drawH);
        ctx.restore();
      }
      ctx.save();
      ctx.globalAlpha = 0.45;
      ctx.drawImage(state.protectCanvas, state.panX, state.panY, drawW, drawH);
      ctx.restore();

      ctx.save();
      ctx.globalAlpha = 0.40;
      ctx.drawImage(state.addCanvas, state.panX, state.panY, drawW, drawH);
      ctx.restore();

      drawSamplePins();
    }

    drawEyedropperLoupe(rect);

    ctx.restore();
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
      ctx.drawImage(
        state.origImg,
        pt.x - srcHalf,
        pt.y - srcHalf,
        srcHalf * 2,
        srcHalf * 2,
        lx - r,
        ly - r,
        r * 2,
        r * 2
      );

      // Subtle red mask preview inside loupe too when editing mask
      if (state.viewMode === "mask" && state.maskImg && state.maskOpacity > 0.01) {
        ctx.globalAlpha = state.maskOpacity * 0.65;
        ctx.drawImage(
          state.maskImg,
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

  // ---------- Brush, Eyedropper & Pan/Zoom Interactions ----------
  const BRUSH_TOOLS = ["protect", "add", "erase", "touchup", "restore"];
  const POST_TOOLS = ["touchup", "restore"];
  const MASK_TOOLS = ["eyedropper", "protect", "add", "erase"];

  function setTool(tool) {
    if (POST_TOOLS.includes(tool) && !state.cleanedImg) {
      return;
    }
    state.tool = tool;
    for (const tName of ["pan", "eyedropper", "protect", "add", "erase", "touchup", "restore"]) {
      $(`tool-${tName}`).classList.toggle("active", tName === tool);
    }
    const isBrush = BRUSH_TOOLS.includes(tool) && !state.spaceHeld;
    const isEye = tool === "eyedropper" && !state.spaceHeld;
    canvas.classList.toggle("painting", isBrush);
    canvas.classList.toggle("eyedropper", isEye);
    if (!isBrush) brushCursor.classList.add("hidden");

    if (POST_TOOLS.includes(tool) && state.origImg) {
      if (state.viewMode !== "after" && state.viewMode !== "split") {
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
  $("tool-add").addEventListener("click", () => setTool("add"));
  $("tool-erase").addEventListener("click", () => setTool("erase"));
  $("tool-touchup").addEventListener("click", () => setTool("touchup"));
  $("tool-restore").addEventListener("click", () => setTool("restore"));

  function snapshotMaskState() {
    const pCtx = state.protectCanvas.getContext("2d");
    const aCtx = state.addCanvas.getContext("2d");
    return {
      protect: pCtx.getImageData(0, 0, state.prevW, state.prevH),
      add: aCtx.getImageData(0, 0, state.prevW, state.prevH),
    };
  }

  function applyMaskSnapshot(snap) {
    state.protectCanvas.getContext("2d").putImageData(snap.protect, 0, 0);
    state.addCanvas.getContext("2d").putImageData(snap.add, 0, 0);
    scheduleMaskUpdate(10, true);
    render();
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
    scheduleMaskUpdate(10, true);
    render();
  });

  async function runAutoProtect() {
    if (!state.sessionId || !state.subjectProtectAvailable || state.autoProtectBusy) return;
    state.autoProtectBusy = true;
    $("btn-auto-protect").disabled = true;
    setStatus(t("status_auto_protecting"));
    try {
      const res = await fetch(`/api/session/${state.sessionId}/auto-protect`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ threshold: 0.5, dilate_px: 2 }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || t("err_autoprotect"));
      }
      const cov = parseFloat(res.headers.get("X-Subject-Coverage-Pct") || "0");
      const ms = Math.round(parseFloat(res.headers.get("X-Protect-Ms") || "0"));
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const im = await loadImg(url);
      URL.revokeObjectURL(url);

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
      setStatus(formatErr(err.message));
    } finally {
      state.autoProtectBusy = false;
      $("btn-auto-protect").disabled = !state.sessionId || !state.subjectProtectAvailable;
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
      drawOn(state.protectCanvas, "rgba(52, 211, 153, 1)", false);
      drawOn(state.addCanvas, "rgba(0,0,0,1)", true);
    } else if (state.tool === "add") {
      drawOn(state.addCanvas, "rgba(251, 86, 96, 1)", false);
      drawOn(state.protectCanvas, "rgba(0,0,0,1)", true);
    } else if (state.tool === "erase") {
      drawOn(state.protectCanvas, "rgba(0,0,0,1)", true);
      drawOn(state.addCanvas, "rgba(0,0,0,1)", true);
    } else if (state.tool === "restore") {
      drawOn(state.liveStrokeCanvas, "rgba(255,255,255,1)", false);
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
          ? { points: pts, radius_norm: radiusNorm, feather_ratio: 0.25 }
          : {
              points: pts,
              radius_norm: radiusNorm,
              method: $("healer-select").value,
              grain_match: parseInt($("grain-match").value, 10) / 100.0,
              feather_sigma: 1.4,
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
      state.canPostUndo = !!data.can_undo;
      state.canPostRedo = !!data.can_redo;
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
    const isBrush = BRUSH_TOOLS.includes(state.tool) && !state.spaceHeld && state.origImg;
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
      if (state.viewMode !== "after" && state.viewMode !== "split") {
        setViewMode("after");
      }
      const pt = screenToImg(sx, sy);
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

    if (state.isPainting) {
      const pt = screenToImg(state.hoverScreenX, state.hoverScreenY);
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

    if (state.tool === "eyedropper" && !state.spaceHeld) {
      render();
    }
  });

  canvas.addEventListener("pointerup", () => {
    if (state.isPanning) {
      state.isPanning = false;
      canvas.classList.remove("panning");
    }
    if (state.isPainting) {
      state.isPainting = false;
      state.lastImgPt = null;
      if (POST_TOOLS.includes(state.tool)) {
        commitPostCleanStroke();
      } else {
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
      const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
      state.zoom = Math.max(0.08, Math.min(8.0, state.zoom * factor));
      state.panX = sx - before.x * state.zoom;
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

  function bindSlider(id, valId, fmt, triggersMask = true) {
    const el = $(id);
    const out = $(valId);
    const update = (fromUser) => {
      out.textContent = fmt(el.value);
      syncSliderFill(el);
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
    if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT" || e.target.tagName === "TEXTAREA") return;
    if (!$("app-dialog-modal").classList.contains("hidden")) {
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
    if (e.code === "Space") {
      e.preventDefault();
      state.spaceHeld = true;
      canvas.classList.remove("painting");
      canvas.classList.remove("eyedropper");
      brushCursor.classList.add("hidden");
    } else if ((e.ctrlKey || e.metaKey) && lowerKey === "z") {
      e.preventDefault();
      if (e.shiftKey) {
        handleRedo();
      } else {
        handleUndo();
      }
    } else if ((e.ctrlKey || e.metaKey) && lowerKey === "y") {
      e.preventDefault();
      handleRedo();
    } else if (lowerKey === "h") {
      setTool("pan");
    } else if (lowerKey === "i") {
      setTool("eyedropper");
    } else if (lowerKey === "s") {
      runAutoProtect();
    } else if (lowerKey === "p") {
      setTool("protect");
    } else if (lowerKey === "a") {
      setTool("add");
    } else if (lowerKey === "e") {
      setTool("erase");
    } else if (lowerKey === "t") {
      if (state.cleanedImg) setTool("touchup");
    } else if (lowerKey === "r") {
      if (state.cleanedImg) setTool("restore");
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
    if (e.code === "Space") {
      state.spaceHeld = false;
      canvas.classList.toggle("painting", BRUSH_TOOLS.includes(state.tool));
      canvas.classList.toggle("eyedropper", state.tool === "eyedropper");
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
  renderSampleChips();
  syncFloatingContextDock();
  syncFooterDock();
  refreshStatus();
  checkForUpdates();

  // Auto-open photo passed via command line / "Open With -> Gırgır"
  fetch("/api/startup-file")
    .then((r) => (r.ok ? r.json() : null))
    .then((data) => {
      if (data && data.path) {
        openLocalPath(data.path);
      }
    })
    .catch(() => {});

  // Show first-launch AI training privacy & opt-out notice once
  if (!localStorage.getItem("girgir_onboarding_seen")) {
    openWelcomeConsentModal();
  }
})();
