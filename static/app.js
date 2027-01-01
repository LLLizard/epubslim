// Client-side controller for epubslim Web UI (pure ES module, zero external frameworks).

import { DEFAULT_LANG, SUPPORTED_LANGS, translate } from "./i18n.js";

const DEFAULT_MAX_FILE_SIZE = 100 * 1024 * 1024; // 100 MiB fallback prior to worker init

const FALLBACK_PROFILES = {
  default_device: "x4_classic",
  default_preset: "balanced",
  devices: [
    { id: "x4_classic", label: "Xteink X4 Classic", width: 480, height: 800, default_chapter_max_kb: 120 },
    { id: "x4", label: "Xteink X4", width: 480, height: 800, default_chapter_max_kb: 100 },
    { id: "x3", label: "Xteink X3", width: 528, height: 792, default_chapter_max_kb: 100 },
  ],
  presets: [
    { id: "balanced", label: "Balanced" },
    { id: "text_only", label: "Text-Only" },
    { id: "illustrated_novel", label: "Illustrated Novel" },
    { id: "light_novel", label: "Light Novel / Manga" },
    { id: "custom", label: "Custom" },
  ],
};

const state = {
  lang: DEFAULT_LANG, // in-memory only ("en" default), zero storage writes
  runtimeReady: false,
  runtimePhase: "pyodide",
  runtimeError: "",
  maxFileSize: DEFAULT_MAX_FILE_SIZE,
  profiles: FALLBACK_PROFILES,
  device: "x4_classic",
  preset: "balanced",
  optionsValid: true,
  optionsError: "",
  viewMode: "compact", // in-memory only ("compact" | "detailed"), zero storage writes
  isBatchRunning: false,
  batchProgress: { current: 0, total: 0 },
  books: [],
  nextBookSeq: 1,
};

// Worker RPC management
let worker = null;
let rpcSeq = 1;
const pendingRpc = new Map();

const dom = {
  runtimePill: document.getElementById("runtime-pill"),
  runtimeStatusText: document.getElementById("runtime-status-text"),
  langSelect: document.getElementById("lang-select"),
  deviceSelector: document.getElementById("device-selector"),
  presetSelector: document.getElementById("preset-selector"),
  presetDescription: document.getElementById("preset-description"),
  btnResetPreset: document.getElementById("btn-reset-preset"),
  validationBanner: document.getElementById("options-validation-banner"),
  advancedPanel: document.getElementById("advanced-panel"),
  textSuboptions: document.getElementById("text-suboptions"),
  customTemplateBlock: document.getElementById("custom-template-block"),
  dropzone: document.getElementById("dropzone"),
  fileInput: document.getElementById("file-input"),
  btnBrowse: document.getElementById("btn-browse"),
  uploadAlerts: document.getElementById("upload-alerts"),
  batchBar: document.getElementById("batch-bar"),
  queueSummary: document.getElementById("queue-summary"),
  batchProgress: document.getElementById("batch-progress"),
  batchSavings: document.getElementById("batch-savings"),
  btnOptimizeAll: document.getElementById("btn-optimize-all"),
  btnDownloadZip: document.getElementById("btn-download-zip"),
  btnClearAll: document.getElementById("btn-clear-all"),
  queueEmpty: document.getElementById("queue-empty"),
  booksList: document.getElementById("books-list"),
  viewModeSwitch: document.getElementById("view-mode-switch"),
  viewCompact: document.getElementById("view-compact"),
  viewDetailed: document.getElementById("view-detailed"),

  // Advanced option inputs
  optImagesMode: document.getElementById("opt-images-mode"),
  optImagesJpegQuality: document.getElementById("opt-images-jpeg-quality"),
  valJpegQuality: document.getElementById("val-jpeg-quality"),
  optImagesContrastBoost: document.getElementById("opt-images-contrast-boost"),
  optImagesContrastFactor: document.getElementById("opt-images-contrast-factor"),
  valContrastFactor: document.getElementById("val-contrast-factor"),
  optImagesSkipSmall: document.getElementById("opt-images-skip-small"),
  optImagesSmallKb: document.getElementById("opt-images-small-kb"),
  optImagesUnwrapSvg: document.getElementById("opt-images-unwrap-svg"),
  optImagesRemoveOrphans: document.getElementById("opt-images-remove-orphans"),
  optImagesLnMode: document.getElementById("opt-images-ln-mode"),
  optImagesLnRotateLeft: document.getElementById("opt-images-ln-rotate-left"),
  optImagesGenerateCover: document.getElementById("opt-images-generate-cover"),

  optCssRemoveFonts: document.getElementById("opt-css-remove-fonts"),
  optCssStripFontFamilies: document.getElementById("opt-css-strip-font-families"),
  optCssSanitize: document.getElementById("opt-css-sanitize"),
  optCssRemoveUnused: document.getElementById("opt-css-remove-unused"),
  optCssStripColors: document.getElementById("opt-css-strip-colors"),
  optCssNormalizeAlign: document.getElementById("opt-css-normalize-align"),
  optCssRemoveLayoutHacks: document.getElementById("opt-css-remove-layout-hacks"),
  optCssStripInline: document.getElementById("opt-css-strip-inline"),
  optCssPruneEmpty: document.getElementById("opt-css-prune-empty"),

  optDomRepairXhtml: document.getElementById("opt-dom-repair-xhtml"),
  optDomStripAttrs: document.getElementById("opt-dom-strip-attrs"),
  optDomUnwrapSpans: document.getElementById("opt-dom-unwrap-spans"),
  optDomCleanKepub: document.getElementById("opt-dom-clean-kepub"),
  optDomStripComments: document.getElementById("opt-dom-strip-comments"),
  optDomMinify: document.getElementById("opt-dom-minify"),
  optDomStripScripts: document.getElementById("opt-dom-strip-scripts"),
  optDomStripXpgt: document.getElementById("opt-dom-strip-xpgt"),
  optDomLinearizeTables: document.getElementById("opt-dom-linearize-tables"),
  optDomNormalizeFootnotes: document.getElementById("opt-dom-normalize-footnotes"),
  optDomPageBreaks: document.getElementById("opt-dom-page-breaks"),

  optStructSplitChapters: document.getElementById("opt-struct-split-chapters"),
  optStructChapterMaxKb: document.getElementById("opt-struct-chapter-max-kb"),
  optStructRepairToc: document.getElementById("opt-struct-repair-toc"),
  optStructSyncToc: document.getElementById("opt-struct-sync-toc"),
  optStructNormalizeLang: document.getElementById("opt-struct-normalize-lang"),
  optStructDefaultLang: document.getElementById("opt-struct-default-lang"),
  optStructZipStored: document.getElementById("opt-struct-zip-stored"),

  optTextEnabled: document.getElementById("opt-text-enabled"),
  optTextFixEncoding: document.getElementById("opt-text-fix-encoding"),
  optTextFixWhitespace: document.getElementById("opt-text-fix-whitespace"),
  optTextFixLigatures: document.getElementById("opt-text-fix-ligatures"),
  optTextNormalizeUnicode: document.getElementById("opt-text-normalize-unicode"),
  optTextNormalizeQuotes: document.getElementById("opt-text-normalize-quotes"),
  optTextFixPunctuation: document.getElementById("opt-text-fix-punctuation"),

  optMetaCleanStore: document.getElementById("opt-meta-clean-store"),
  optMetaFilenameFormat: document.getElementById("opt-meta-filename-format"),
  optMetaFilenameTemplate: document.getElementById("opt-meta-filename-template"),
};

function t(key, params = {}) {
  return translate(state.lang, key, params);
}

function formatBytes(bytes) {
  const value = Math.max(0, Number(bytes) || 0);
  if (value < 1024) {
    return `${value} B`;
  }
  if (value < 1024 * 1024) {
    return `${(value / 1024).toFixed(1)} KB`;
  }
  return `${(value / (1024 * 1024)).toFixed(2)} MB`;
}

function isSupportedFilename(filename) {
  const lower = String(filename || "").toLowerCase();
  return lower.endsWith(".epub") || lower.endsWith(".kepub.epub");
}

function detectCoverDataUri(base64Str) {
  if (typeof base64Str !== "string" || base64Str.length < 16) {
    return null;
  }
  const compact = base64Str.replace(/\s+/g, "");
  if (!/^[A-Za-z0-9+/=]+$/.test(compact)) {
    return null;
  }
  let mime = "image/jpeg";
  if (compact.startsWith("iVBOR")) {
    mime = "image/png";
  } else if (compact.startsWith("UklGR")) {
    mime = "image/webp";
  } else if (compact.startsWith("R0lGO")) {
    mime = "image/gif";
  } else if (compact.startsWith("PHN2Zy") || compact.startsWith("PD94bWw")) {
    mime = "image/svg+xml";
  }
  return `data:${mime};base64,${compact}`;
}

function getActiveDeviceProfile() {
  return (
    state.profiles.devices.find((d) => d.id === state.device) ||
    state.profiles.devices[0] ||
    FALLBACK_PROFILES.devices[0]
  );
}

function getEffectiveChapterLimitKb() {
  const raw = dom.optStructChapterMaxKb.value.trim();
  if (raw !== "") {
    const parsed = Number.parseInt(raw, 10);
    if (Number.isFinite(parsed) && parsed >= 10) {
      return parsed;
    }
  }
  return getActiveDeviceProfile().default_chapter_max_kb || 120;
}

function callWorker(type, payload = {}, transfer = []) {
  return new Promise((resolve, reject) => {
    if (!worker) {
      reject(new Error("Worker is not initialized."));
      return;
    }
    const id = rpcSeq++;
    pendingRpc.set(id, { resolve, reject });
    worker.postMessage({ id, type, payload }, transfer);
  });
}

function setupWorker() {
  worker = new Worker("./static/worker.js");

  worker.addEventListener("message", (event) => {
    const msg = event.data ?? {};
    if (msg.type === "boot_status") {
      state.runtimePhase = msg.phase || "pyodide";
      renderRuntimeStatus();
      return;
    }
    if (msg.type === "progress") {
      const book = state.books.find((item) => item.id === msg.bookId);
      if (book && msg.event) {
        book.progress = {
          percent: Number(msg.event.percent) || 0,
          message: String(msg.event.message || ""),
          step_id: String(msg.event.step_id || ""),
        };
        updateBookProgressDom(book);
      }
      return;
    }

    const entry = pendingRpc.get(msg.id);
    if (!entry) {
      return;
    }
    pendingRpc.delete(msg.id);
    if (msg.ok) {
      entry.resolve(msg.data);
    } else {
      entry.reject(new Error(msg.error || "Worker RPC failed"));
    }
  });

  worker.addEventListener("error", (err) => {
    const message = err.message || "Web Worker crashed";
    state.runtimeReady = false;
    state.runtimeError = message;
    const crashError = new Error(message);
    for (const entry of pendingRpc.values()) {
      entry.reject(crashError);
    }
    pendingRpc.clear();
    renderRuntimeStatus();
  });
}

function renderRuntimeStatus() {
  if (!dom.runtimePill || !dom.runtimeStatusText) {
    return;
  }
  if (state.runtimeError) {
    dom.runtimePill.dataset.state = "error";
    dom.runtimeStatusText.textContent = t("status_error", { error: state.runtimeError });
  } else if (state.runtimeReady) {
    dom.runtimePill.dataset.state = "ready";
    dom.runtimeStatusText.textContent = t("status_ready");
  } else {
    dom.runtimePill.dataset.state = "loading";
    const keyMap = {
      pyodide: "status_boot_pyodide",
      packages: "status_boot_packages",
      modules: "status_boot_modules",
    };
    dom.runtimeStatusText.textContent = t(keyMap[state.runtimePhase] || "status_boot_pyodide");
  }
}

function applyStaticTranslations() {
  document.documentElement.lang = state.lang;

  if (dom.langSelect) {
    dom.langSelect.value = state.lang;
    dom.langSelect.setAttribute("aria-label", t("lang_label"));
  }

  for (const el of document.querySelectorAll("[data-i18n]")) {
    const key = el.getAttribute("data-i18n");
    if (key) {
      el.textContent = t(key);
    }
  }

  dom.optStructDefaultLang.placeholder = t("opt_default_lang_placeholder");
  dom.optMetaFilenameTemplate.placeholder = t("opt_filename_template_placeholder");
  if (dom.viewModeSwitch) {
    dom.viewModeSwitch.setAttribute("aria-label", t("view_mode_label"));
  }
  updateChapterPlaceholder();
  renderRuntimeStatus();
  renderDeviceSelector();
  renderPresetSelector();
  renderViewSwitch();
  renderValidationBanner();
  renderQueue();
}

function renderViewSwitch() {
  const isCompact = state.viewMode === "compact";
  dom.viewCompact.classList.toggle("is-active", isCompact);
  dom.viewCompact.setAttribute("aria-pressed", String(isCompact));
  dom.viewDetailed.classList.toggle("is-active", !isCompact);
  dom.viewDetailed.setAttribute("aria-pressed", String(!isCompact));
  dom.booksList.dataset.view = state.viewMode;
}

function setViewMode(mode) {
  if (mode !== "compact" && mode !== "detailed") {
    return;
  }
  if (state.viewMode === mode) {
    return;
  }
  state.viewMode = mode;
  renderViewSwitch();
  renderQueue();
}

function updateChapterPlaceholder() {
  const dev = getActiveDeviceProfile();
  dom.optStructChapterMaxKb.placeholder = t("opt_chapter_max_kb_placeholder", {
    kb: dev.default_chapter_max_kb,
  });
}

function renderDeviceSelector() {
  dom.deviceSelector.textContent = "";
  for (const device of state.profiles.devices) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `choice-card${state.device === device.id ? " is-selected" : ""}`;
    btn.setAttribute("role", "radio");
    btn.setAttribute("aria-checked", String(state.device === device.id));
    btn.dataset.deviceId = device.id;

    const title = document.createElement("span");
    title.className = "choice-title";
    title.textContent = device.label;

    const sub = document.createElement("span");
    sub.className = "choice-sub";
    sub.textContent = t("device_specs", {
      width: device.width,
      height: device.height,
      kb: device.default_chapter_max_kb,
    });

    btn.append(title, sub);
    btn.addEventListener("click", () => {
      state.device = device.id;
      renderDeviceSelector();
      updateChapterPlaceholder();
      renderQueue(); // Update oversized chapter badges dynamically
      void validateCurrentOptions();
    });
    dom.deviceSelector.appendChild(btn);
  }
}

function renderPresetSelector() {
  dom.presetSelector.textContent = "";
  for (const preset of state.profiles.presets) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `preset-pill${state.preset === preset.id ? " is-selected" : ""}`;
    btn.setAttribute("role", "radio");
    btn.setAttribute("aria-checked", String(state.preset === preset.id));
    btn.dataset.presetId = preset.id;
    btn.textContent = t(`preset_${preset.id}_label`);

    btn.addEventListener("click", () => {
      state.preset = preset.id;
      applyPresetToControls(preset.id);
      renderPresetSelector();
      renderQueue();
      void validateCurrentOptions();
    });
    dom.presetSelector.appendChild(btn);
  }

  dom.presetDescription.textContent = t(`preset_${state.preset}_desc`);
}

function applyPresetToControls(presetId) {
  const found = state.profiles.presets.find((item) => item.id === presetId);
  if (!found || !found.options) {
    return;
  }
  const opts = found.options;

  // Images
  dom.optImagesMode.value = opts.images.mode;
  dom.optImagesJpegQuality.value = String(opts.images.jpeg_quality);
  dom.valJpegQuality.textContent = String(opts.images.jpeg_quality);
  dom.optImagesContrastBoost.checked = Boolean(opts.images.contrast_boost);
  dom.optImagesContrastFactor.value = String(opts.images.contrast_factor);
  dom.valContrastFactor.textContent = Number(opts.images.contrast_factor).toFixed(2);
  dom.optImagesSkipSmall.checked = Boolean(opts.images.skip_small_baseline_jpeg);
  dom.optImagesSmallKb.value = String(opts.images.small_jpeg_max_kb);
  dom.optImagesUnwrapSvg.checked = Boolean(opts.images.rasterize_inline_svg);
  dom.optImagesRemoveOrphans.checked = Boolean(opts.images.remove_orphan_images);
  dom.optImagesLnMode.checked = Boolean(opts.images.light_novel_mode);
  dom.optImagesLnRotateLeft.checked = Boolean(opts.images.light_novel_rotate_left);
  dom.optImagesGenerateCover.checked = Boolean(opts.images.generate_missing_cover);

  // CSS
  dom.optCssRemoveFonts.checked = Boolean(opts.css.remove_embedded_fonts);
  dom.optCssStripFontFamilies.checked = Boolean(opts.css.strip_dangling_font_families);
  dom.optCssSanitize.checked = Boolean(opts.css.sanitize_for_small_screen);
  dom.optCssRemoveUnused.checked = Boolean(opts.css.remove_unused_css);
  dom.optCssStripColors.checked = Boolean(opts.css.strip_colors);
  dom.optCssNormalizeAlign.checked = Boolean(opts.css.normalize_alignment);
  dom.optCssRemoveLayoutHacks.checked = Boolean(opts.css.remove_layout_hacks);
  dom.optCssStripInline.checked = Boolean(opts.css.strip_inline_styles);
  dom.optCssPruneEmpty.checked = Boolean(opts.css.prune_empty_stylesheets);

  // DOM
  dom.optDomRepairXhtml.checked = Boolean(opts.dom.repair_xhtml);
  dom.optDomStripAttrs.checked = Boolean(opts.dom.strip_unnecessary_attrs);
  dom.optDomUnwrapSpans.checked = Boolean(opts.dom.unwrap_redundant_spans);
  dom.optDomCleanKepub.checked = Boolean(opts.dom.clean_kepub_spans);
  dom.optDomStripComments.checked = Boolean(opts.dom.strip_comments);
  dom.optDomMinify.checked = Boolean(opts.dom.minify_xhtml);
  dom.optDomStripScripts.checked = Boolean(opts.dom.strip_scripts_and_media);
  dom.optDomStripXpgt.checked = Boolean(opts.dom.strip_adobe_xpgt);
  dom.optDomLinearizeTables.checked = Boolean(opts.dom.linearize_tables);
  dom.optDomNormalizeFootnotes.checked = Boolean(opts.dom.normalize_footnotes);
  dom.optDomPageBreaks.checked = Boolean(opts.dom.chapter_page_breaks);

  // Structure
  dom.optStructSplitChapters.checked = Boolean(opts.structure.split_large_chapters);
  dom.optStructChapterMaxKb.value =
    opts.structure.chapter_max_kb !== null && opts.structure.chapter_max_kb !== undefined
      ? String(opts.structure.chapter_max_kb)
      : "";
  dom.optStructRepairToc.checked = Boolean(opts.structure.repair_broken_toc);
  dom.optStructSyncToc.checked = Boolean(opts.structure.sync_toc_epub2_and_epub3);
  dom.optStructNormalizeLang.checked = Boolean(opts.structure.normalize_language);
  dom.optStructDefaultLang.value = opts.structure.default_language || "";
  dom.optStructZipStored.checked = Boolean(opts.structure.store_compressed_media_uncompressed);

  // Text
  dom.optTextEnabled.checked = Boolean(opts.text.enabled);
  dom.optTextFixEncoding.checked = Boolean(opts.text.fix_encoding);
  dom.optTextFixWhitespace.checked = Boolean(opts.text.fix_whitespace);
  dom.optTextFixLigatures.checked = Boolean(opts.text.fix_ocr_ligatures);
  dom.optTextNormalizeUnicode.checked = Boolean(opts.text.normalize_unicode);
  dom.optTextNormalizeQuotes.checked = Boolean(opts.text.normalize_quotes);
  dom.optTextFixPunctuation.checked = Boolean(opts.text.fix_punctuation);

  // Metadata
  dom.optMetaCleanStore.checked = Boolean(opts.metadata.clean_store_metadata);
  dom.optMetaFilenameFormat.value = opts.metadata.filename_format;
  dom.optMetaFilenameTemplate.value = opts.metadata.filename_template || "";

  syncDependentControls();
}

function syncDependentControls() {
  dom.optImagesContrastFactor.disabled = !dom.optImagesContrastBoost.checked;
  dom.optImagesSmallKb.disabled = !dom.optImagesSkipSmall.checked;
  dom.optImagesLnRotateLeft.disabled = !dom.optImagesLnMode.checked;
  dom.optStructChapterMaxKb.disabled = !dom.optStructSplitChapters.checked;
  const textDisabled = !dom.optTextEnabled.checked;
  dom.textSuboptions.classList.toggle("is-disabled", textDisabled);
  for (const input of dom.textSuboptions.querySelectorAll("input")) {
    input.disabled = textDisabled;
  }
  dom.customTemplateBlock.hidden = dom.optMetaFilenameFormat.value !== "custom";
}

function buildParamsFromControls(metadataEdits = {}) {
  const rawMaxKb = dom.optStructChapterMaxKb.value.trim();
  const parsedMaxKb = rawMaxKb === "" ? null : Number.parseInt(rawMaxKb, 10);
  const smallKb = Number.parseInt(dom.optImagesSmallKb.value, 10);
  const defaultLang = dom.optStructDefaultLang.value.trim();

  return {
    device: state.device,
    preset: state.preset,
    images: {
      mode: dom.optImagesMode.value,
      jpeg_quality: Number.parseInt(dom.optImagesJpegQuality.value, 10),
      contrast_boost: dom.optImagesContrastBoost.checked,
      contrast_factor: Number.parseFloat(dom.optImagesContrastFactor.value),
      skip_small_baseline_jpeg: dom.optImagesSkipSmall.checked,
      small_jpeg_max_kb: Number.isFinite(smallKb) ? smallKb : 40,
      rasterize_inline_svg: dom.optImagesUnwrapSvg.checked,
      remove_orphan_images: dom.optImagesRemoveOrphans.checked,
      light_novel_mode: dom.optImagesLnMode.checked,
      light_novel_rotate_left: dom.optImagesLnRotateLeft.checked,
      generate_missing_cover: dom.optImagesGenerateCover.checked,
    },
    css: {
      remove_embedded_fonts: dom.optCssRemoveFonts.checked,
      strip_dangling_font_families: dom.optCssStripFontFamilies.checked,
      sanitize_for_small_screen: dom.optCssSanitize.checked,
      remove_unused_css: dom.optCssRemoveUnused.checked,
      strip_colors: dom.optCssStripColors.checked,
      normalize_alignment: dom.optCssNormalizeAlign.checked,
      remove_layout_hacks: dom.optCssRemoveLayoutHacks.checked,
      strip_inline_styles: dom.optCssStripInline.checked,
      prune_empty_stylesheets: dom.optCssPruneEmpty.checked,
    },
    dom: {
      repair_xhtml: dom.optDomRepairXhtml.checked,
      strip_unnecessary_attrs: dom.optDomStripAttrs.checked,
      unwrap_redundant_spans: dom.optDomUnwrapSpans.checked,
      clean_kepub_spans: dom.optDomCleanKepub.checked,
      strip_comments: dom.optDomStripComments.checked,
      minify_xhtml: dom.optDomMinify.checked,
      strip_scripts_and_media: dom.optDomStripScripts.checked,
      strip_adobe_xpgt: dom.optDomStripXpgt.checked,
      linearize_tables: dom.optDomLinearizeTables.checked,
      normalize_footnotes: dom.optDomNormalizeFootnotes.checked,
      chapter_page_breaks: dom.optDomPageBreaks.checked,
    },
    structure: {
      split_large_chapters: dom.optStructSplitChapters.checked,
      chapter_max_kb: parsedMaxKb,
      repair_broken_toc: dom.optStructRepairToc.checked,
      sync_toc_epub2_and_epub3: dom.optStructSyncToc.checked,
      normalize_language: dom.optStructNormalizeLang.checked,
      default_language: defaultLang === "" ? null : defaultLang,
      store_compressed_media_uncompressed: dom.optStructZipStored.checked,
    },
    text: {
      enabled: dom.optTextEnabled.checked,
      fix_encoding: dom.optTextFixEncoding.checked,
      fix_whitespace: dom.optTextFixWhitespace.checked,
      fix_ocr_ligatures: dom.optTextFixLigatures.checked,
      normalize_unicode: dom.optTextNormalizeUnicode.checked,
      normalize_quotes: dom.optTextNormalizeQuotes.checked,
      fix_punctuation: dom.optTextFixPunctuation.checked,
    },
    metadata: {
      clean_store_metadata: dom.optMetaCleanStore.checked,
      filename_format: dom.optMetaFilenameFormat.value,
      filename_template: dom.optMetaFilenameTemplate.value,
      edits: metadataEdits,
    },
  };
}

function renderValidationBanner() {
  if (state.optionsValid) {
    dom.validationBanner.hidden = true;
    dom.validationBanner.textContent = "";
  } else {
    dom.validationBanner.hidden = false;
    dom.validationBanner.textContent = t("validation_invalid", { error: state.optionsError });
  }
  updateBatchControls();
}

let validationTimer = null;
async function validateCurrentOptions(paramsOverride = null) {
  if (!state.runtimeReady) {
    return true;
  }
  try {
    const params = paramsOverride ?? buildParamsFromControls();
    const res = await callWorker("validate", { params });
    state.optionsValid = Boolean(res.valid);
    state.optionsError = res.error || "";
  } catch (err) {
    state.optionsValid = false;
    state.optionsError = err instanceof Error ? err.message : String(err);
  }
  renderValidationBanner();
  return state.optionsValid;
}

function scheduleValidation() {
  if (validationTimer) {
    clearTimeout(validationTimer);
  }
  validationTimer = setTimeout(() => {
    void validateCurrentOptions();
  }, 150);
}

function markCustomPresetOnManualEdit() {
  if (state.preset !== "custom") {
    state.preset = "custom";
    renderPresetSelector();
  }
  syncDependentControls();
  renderQueue();
  scheduleValidation();
}

function showUploadAlert(message) {
  const el = document.createElement("div");
  el.className = "alert alert-error";
  el.textContent = message;
  dom.uploadAlerts.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 8000);
}

function clearBookBlobUrl(book) {
  if (book.downloadUrl) {
    URL.revokeObjectURL(book.downloadUrl);
    book.downloadUrl = null;
  }
}

async function addFiles(fileList) {
  const files = Array.from(fileList || []);
  if (files.length === 0) {
    return;
  }

  for (const file of files) {
    if (!isSupportedFilename(file.name)) {
      showUploadAlert(t("err_unsupported_ext", { name: file.name }));
      continue;
    }
    if (file.size > state.maxFileSize) {
      showUploadAlert(t("err_too_large", { name: file.name, size: formatBytes(file.size) }));
      continue;
    }

    const book = {
      id: `book-${state.nextBookSeq++}`,
      file,
      filename: file.name,
      fileSize: file.size,
      status: "inspecting", // inspecting | ready | processing | done | error | drm
      inspection: null,
      edits: {},
      metaExpanded: false,
      detailsExpanded: false,
      progress: { percent: 0, message: "", step_id: "" },
      report: null,
      outputBytes: null,
      downloadUrl: null,
      errorMessage: "",
    };

    state.books.push(book);
    renderQueue();
    void inspectBook(book);
  }
}

async function inspectBook(book) {
  try {
    const buffer = await book.file.arrayBuffer();
    const bytes = new Uint8Array(buffer);
    const inspected = await callWorker(
      "inspect",
      {
        bookId: book.id,
        filename: book.filename,
        bytes,
      },
      [bytes.buffer]
    );

    if (!state.books.includes(book)) {
      return;
    }

    book.inspection = inspected;
    if (inspected.has_drm || inspected.error_code === "DRM_PROTECTED") {
      book.status = "drm";
      book.errorMessage = inspected.error_message || t("badge_drm");
    } else if (inspected.error_code && inspected.error_code !== "OK") {
      book.status = "error";
      book.errorMessage = inspected.error_message || inspected.error_code;
    } else {
      book.status = "ready";
      book.errorMessage = "";
    }
  } catch (err) {
    book.status = "error";
    book.errorMessage = err instanceof Error ? err.message : String(err);
  }
  renderQueue();
}

function collectBookEdits(book) {
  const meta = book.inspection?.metadata || {};
  const cleaned = {};
  for (const key of ["title", "author", "language", "series", "series_index"]) {
    if (!(key in book.edits)) {
      continue;
    }
    const editedVal = String(book.edits[key] ?? "").trim();
    const originalVal = String(meta[key] ?? "").trim();
    if (editedVal !== originalVal && editedVal !== "") {
      cleaned[key] = editedVal;
    }
  }
  return cleaned;
}

async function optimizeSingleBook(book, { skipValidation = false, baseParams = null } = {}) {
  if (!state.runtimeReady || book.status === "drm" || book.status === "inspecting") {
    return;
  }
  if (!skipValidation) {
    const valid = await validateCurrentOptions();
    if (!valid) {
      return;
    }
  }

  clearBookBlobUrl(book);
  book.outputBytes = null;
  book.report = null;
  book.errorMessage = "";
  book.status = "processing";
  book.progress = { percent: 2, message: t("status_processing"), step_id: "start" };
  renderQueue();

  try {
    const buffer = await book.file.arrayBuffer();
    const bytes = new Uint8Array(buffer);
    const edits = collectBookEdits(book);
    const params = baseParams
      ? { ...baseParams, metadata: { ...baseParams.metadata, edits } }
      : buildParamsFromControls(edits);

    const { report, outputBytes } = await callWorker(
      "process",
      {
        bookId: book.id,
        filename: book.filename,
        params,
        bytes,
      },
      [bytes.buffer]
    );

    if (!state.books.includes(book)) {
      return;
    }

    book.report = report;
    if (report && report.success && outputBytes) {
      book.status = "done";
      book.outputBytes = outputBytes;
      book.progress = { percent: 100, message: t("status_done"), step_id: "complete" };
      const blob = new Blob([outputBytes], { type: "application/epub+zip" });
      book.downloadUrl = URL.createObjectURL(blob);
    } else {
      book.status = report?.error_code === "DRM_PROTECTED" ? "drm" : "error";
      book.errorMessage = report?.error_message || report?.error_code || "Optimization failed";
    }
  } catch (err) {
    book.status = "error";
    book.errorMessage = err instanceof Error ? err.message : String(err);
  }
  renderQueue();
}

async function optimizeAllBooks() {
  if (state.isBatchRunning || !state.runtimeReady) {
    return;
  }
  const baseParams = buildParamsFromControls();
  const valid = await validateCurrentOptions(baseParams);
  if (!valid) {
    return;
  }

  const targets = state.books.filter(
    (b) => b.status === "ready" || b.status === "done" || b.status === "error"
  );
  if (targets.length === 0) {
    return;
  }

  state.isBatchRunning = true;
  let completedInBatch = 0;
  state.batchProgress = { current: 1, total: targets.length };
  updateBatchControls();
  try {
    for (let i = 0; i < targets.length; i++) {
      const book = targets[i];
      if (!state.books.includes(book)) {
        continue;
      }
      let remainingInQueue = 0;
      for (let j = i; j < targets.length; j++) {
        if (state.books.includes(targets[j])) {
          remainingInQueue++;
        }
      }
      state.batchProgress = {
        current: completedInBatch + 1,
        total: completedInBatch + remainingInQueue,
      };
      updateBatchControls();
      await optimizeSingleBook(book, { skipValidation: true, baseParams });
      completedInBatch++;
    }
  } finally {
    state.isBatchRunning = false;
    state.batchProgress = { current: 0, total: 0 };
    updateBatchControls();
  }
}

function triggerBrowserDownload(url, filename) {
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
}

async function downloadAllAsZip() {
  const completed = state.books.filter((b) => b.status === "done" && b.outputBytes);
  if (completed.length === 0) {
    return;
  }

  dom.btnDownloadZip.disabled = true;
  try {
    const items = completed.map((b) => {
      const copy = new Uint8Array(b.outputBytes.byteLength);
      copy.set(b.outputBytes);
      return {
        filename: b.report?.output_filename || b.filename,
        bytes: copy,
      };
    });
    const transfer = items.map((item) => item.bytes.buffer);
    const { zipBytes } = await callWorker("build_zip", { items }, transfer);
    const blob = new Blob([zipBytes], { type: "application/zip" });
    const url = URL.createObjectURL(blob);
    triggerBrowserDownload(url, "epubslim-optimized.zip");
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch (err) {
    showUploadAlert(
      t("err_zip_failed", { error: err instanceof Error ? err.message : String(err) })
    );
  } finally {
    updateBatchControls();
  }
}

async function removeBook(bookId) {
  const idx = state.books.findIndex((b) => b.id === bookId);
  if (idx < 0) {
    return;
  }
  const [removed] = state.books.splice(idx, 1);
  clearBookBlobUrl(removed);
  removed.outputBytes = null;
  renderQueue();
  try {
    await callWorker("cleanup", { bookId });
  } catch {
    // Worker scratch already cleaned up.
  }
}

async function clearAllBooks() {
  for (const book of state.books) {
    clearBookBlobUrl(book);
    book.outputBytes = null;
  }
  state.books = [];
  renderQueue();
  try {
    await callWorker("cleanup", {});
  } catch {
    // Ignore cleanup errors if worker is still booting.
  }
}

function computeAggregateSavings(books) {
  let count = 0;
  let totalOriginal = 0;
  let totalOptimized = 0;
  for (const book of books) {
    if (
      book.status === "done" &&
      book.outputBytes &&
      book.report &&
      Number(book.report.original_size) > 0 &&
      Number.isFinite(Number(book.report.optimized_size))
    ) {
      count++;
      totalOriginal += Number(book.report.original_size);
      totalOptimized += Number(book.report.optimized_size);
    }
  }
  if (count === 0 || totalOriginal <= 0) {
    return null;
  }
  const delta = totalOriginal - totalOptimized;
  const pct = ((Math.abs(delta) / totalOriginal) * 100).toFixed(1);
  return { count, totalOriginal, totalOptimized, delta, pct };
}

function updateBatchControls() {
  const total = state.books.length;
  const readyCount = state.books.filter(
    (b) => b.status === "ready" || b.status === "done" || b.status === "error"
  ).length;
  const doneCount = state.books.filter((b) => b.status === "done" && b.outputBytes).length;

  dom.batchBar.hidden = total === 0;
  dom.queueEmpty.hidden = total > 0;
  dom.queueSummary.textContent = t("queue_summary", {
    total,
    ready: readyCount,
    done: doneCount,
  });

  if (state.isBatchRunning && state.batchProgress.total > 0) {
    dom.batchProgress.hidden = false;
    dom.batchProgress.textContent = t("batch_progress", {
      current: state.batchProgress.current,
      total: state.batchProgress.total,
    });
  } else {
    dom.batchProgress.hidden = true;
    dom.batchProgress.textContent = "";
  }

  const aggregate = computeAggregateSavings(state.books);
  if (aggregate) {
    const isSaved = aggregate.delta >= 0;
    dom.batchSavings.hidden = false;
    dom.batchSavings.dataset.saved = String(isSaved);
    dom.batchSavings.textContent = isSaved
      ? t("batch_saved", { saved: formatBytes(aggregate.delta), pct: aggregate.pct })
      : t("batch_grew", { delta: formatBytes(-aggregate.delta), pct: aggregate.pct });
  } else {
    dom.batchSavings.hidden = true;
    dom.batchSavings.textContent = "";
    delete dom.batchSavings.dataset.saved;
  }

  const isAnyProcessing = state.books.some((b) => b.status === "processing");
  const isBusy = state.isBatchRunning || isAnyProcessing;

  dom.btnOptimizeAll.textContent = t("btn_optimize_all", { count: readyCount });
  dom.btnOptimizeAll.disabled =
    !state.runtimeReady || !state.optionsValid || isBusy || readyCount === 0;

  dom.btnDownloadZip.hidden = doneCount < 2;
  dom.btnDownloadZip.disabled = !state.runtimeReady || isBusy || doneCount < 2;
  dom.btnClearAll.disabled = isBusy || total === 0;
}

function updateBookProgressDom(book) {
  const card = dom.booksList.querySelector(`[data-book-id="${book.id}"]`);
  if (!card) {
    return;
  }
  const fill = card.querySelector(".progress-fill");
  const msg = card.querySelector(".progress-msg");
  const pct = card.querySelector(".progress-pct");
  if (fill) {
    fill.style.width = `${Math.min(100, Math.max(0, book.progress.percent))}%`;
  }
  if (msg) {
    msg.textContent = book.progress.message;
  }
  if (pct) {
    pct.textContent = `${book.progress.percent}%`;
  }
}

const STATUS_KEY_MAP = {
  inspecting: "status_inspecting",
  ready: "status_book_ready",
  processing: "status_processing",
  done: "status_done",
  error: "status_failed",
  drm: "status_drm",
};

function createDiagBadge(text, variant) {
  const span = document.createElement("span");
  span.className = `diag-badge diag-${variant}`;
  span.textContent = text;
  return span;
}

function createStatusBadge(status) {
  const badge = document.createElement("span");
  badge.className = "book-status-badge";
  badge.dataset.status = status;
  badge.textContent = t(STATUS_KEY_MAP[status] || "status_book_ready");
  return badge;
}

function formatCompactSavings(report) {
  const delta = report.original_size - report.optimized_size;
  const pct =
    report.original_size > 0
      ? ((Math.abs(delta) / report.original_size) * 100).toFixed(1)
      : "0.0";
  const pctText = delta >= 0 ? t("compact_savings", { pct }) : t("compact_grew", { pct });
  return {
    text: `${formatBytes(report.original_size)} → ${formatBytes(report.optimized_size)} (${pctText})`,
    saved: delta >= 0,
  };
}

function buildCoverBox(book, isMini = false) {
  const meta = book.inspection?.metadata || {};
  const coverBox = document.createElement("div");
  coverBox.className = isMini ? "cover-box cover-box-mini" : "cover-box";
  const coverUri = detectCoverDataUri(meta.cover_data_b64);
  if (coverUri) {
    const img = document.createElement("img");
    img.src = coverUri;
    img.alt = meta.title || book.filename;
    coverBox.appendChild(img);
  } else {
    coverBox.textContent = t("cover_missing");
  }
  return coverBox;
}

function buildDiagBadges(book, { essentialOnly = false } = {}) {
  if (!book.inspection) {
    return null;
  }
  const diag = book.inspection.diagnostics || {};
  const badgesRow = document.createElement("div");
  badgesRow.className = essentialOnly ? "badges-row badges-row-compact" : "badges-row";

  if (book.inspection.has_drm) {
    badgesRow.appendChild(createDiagBadge(t("badge_drm"), "error"));
  }
  if (book.inspection.is_kepub) {
    badgesRow.appendChild(createDiagBadge(t("badge_kepub"), "teal"));
  }
  const limitKb = getEffectiveChapterLimitKb();
  if (diag.max_chapter_kb > limitKb) {
    badgesRow.appendChild(
      createDiagBadge(
        t("badge_oversized", { kb: Math.round(diag.max_chapter_kb), limit: limitKb }),
        "warn"
      )
    );
  }
  if (diag.font_count > 0) {
    badgesRow.appendChild(createDiagBadge(t("badge_fonts", { count: diag.font_count }), "info"));
  }
  if (!book.inspection.has_drm && !diag.has_toc_ncx && !diag.has_nav_xhtml) {
    badgesRow.appendChild(createDiagBadge(t("badge_no_toc"), "warn"));
  }
  if (!essentialOnly && !book.inspection.has_drm && book.inspection.error_code === "OK") {
    badgesRow.appendChild(
      createDiagBadge(
        t("diag_summary", {
          chapters: diag.chapter_count || 0,
          maxKb: Number(diag.max_chapter_kb || 0).toFixed(1),
          images: diag.image_count || 0,
          fonts: diag.font_count || 0,
        }),
        "neutral"
      )
    );
  }

  return badgesRow.childElementCount > 0 ? badgesRow : null;
}

function buildMetadataFieldsGrid(book, { onTitleChange, onAuthorChange } = {}) {
  const meta = book.inspection?.metadata || {};
  const grid = document.createElement("div");
  grid.className = "meta-grid";

  const fields = [
    ["title", "meta_title"],
    ["author", "meta_author"],
    ["language", "meta_language"],
    ["series", "meta_series"],
    ["series_index", "meta_series_index"],
  ];

  for (const [key, labelKey] of fields) {
    const lbl = document.createElement("label");
    lbl.textContent = t(labelKey);
    const input = document.createElement("input");
    input.type = "text";
    input.value = key in book.edits ? book.edits[key] : meta[key] || "";
    input.disabled = book.status === "processing";
    input.addEventListener("input", () => {
      book.edits[key] = input.value;
      if (key === "title" && onTitleChange) {
        onTitleChange(input.value.trim() || meta.title || book.filename);
      }
      if (key === "author" && onAuthorChange) {
        onAuthorChange(input.value.trim() || meta.author || "");
      }
    });
    lbl.appendChild(input);
    grid.appendChild(lbl);
  }

  return grid;
}

function buildProgressBlock(book, { compact = false } = {}) {
  const progressWrap = document.createElement("div");
  progressWrap.className = compact ? "progress-wrap progress-wrap-compact" : "progress-wrap";

  const track = document.createElement("div");
  track.className = "progress-track";
  const fill = document.createElement("div");
  fill.className = "progress-fill";
  fill.style.width = `${book.progress.percent}%`;
  track.appendChild(fill);

  const metaRow = document.createElement("div");
  metaRow.className = "progress-meta";
  const msgSpan = document.createElement("span");
  msgSpan.className = "progress-msg";
  msgSpan.textContent = book.progress.message;
  const pctSpan = document.createElement("span");
  pctSpan.className = "progress-pct";
  pctSpan.textContent = `${book.progress.percent}%`;
  metaRow.append(msgSpan, pctSpan);

  progressWrap.append(track, metaRow);
  return progressWrap;
}

function buildReportCard(book) {
  const report = book.report;
  const stats = report.stats || {};
  const tf = stats.text_fixes || {};

  const card = document.createElement("div");
  card.className = "report-card";

  const header = document.createElement("div");
  header.className = "report-header";

  const heading = document.createElement("h4");
  heading.className = "report-title";
  heading.textContent = t("report_heading");

  const delta = report.original_size - report.optimized_size;
  const pct =
    report.original_size > 0
      ? ((Math.abs(delta) / report.original_size) * 100).toFixed(1)
      : "0.0";
  const savingsText =
    delta >= 0
      ? t("report_saved", { saved: formatBytes(delta), pct })
      : t("report_grew", { delta: formatBytes(-delta), pct });

  const sizes = document.createElement("span");
  sizes.className = "report-sizes";
  sizes.textContent = `${formatBytes(report.original_size)} → ${formatBytes(report.optimized_size)} · ${savingsText}`;

  header.append(heading, sizes);
  card.appendChild(header);

  if (report.output_filename) {
    const outP = document.createElement("p");
    outP.className = "report-output";
    const labelSpan = document.createElement("span");
    labelSpan.textContent = `${t("report_output_name")}: `;
    const code = document.createElement("code");
    code.textContent = report.output_filename;
    outP.append(labelSpan, code);
    card.appendChild(outP);
  }

  const totalTextFixes =
    (tf.encoding_fixes || 0) +
    (tf.whitespace_fixes || 0) +
    (tf.ligature_fixes || 0) +
    (tf.unicode_normalizations || 0) +
    (tf.quote_fixes || 0) +
    (tf.punctuation_fixes || 0);

  const statRows = [
    ["stat_images_converted", stats.images_converted],
    ["stat_images_skipped", stats.images_skipped],
    ["stat_images_stripped", stats.images_stripped],
    ["stat_images_split", stats.images_split],
    ["stat_orphan_images", stats.orphan_images_removed],
    ["stat_inline_svgs", stats.inline_svgs_processed],
    ["stat_fonts_removed", stats.fonts_removed],
    ["stat_css_rules", stats.css_rules_pruned],
    ["stat_css_props", stats.css_properties_pruned],
    ["stat_css_files", stats.css_files_pruned],
    ["stat_chapters_split", stats.chapters_split],
    ["stat_spans_unwrapped", stats.spans_unwrapped],
    ["stat_scripts_media", stats.scripts_media_removed],
    ["stat_tables_linearized", stats.tables_linearized],
    ["stat_footnotes_normalized", stats.footnotes_normalized],
    ["stat_toc_repaired", stats.toc_repaired_links],
    ["stat_metadata_stripped", stats.metadata_items_stripped],
    ["stat_zip_stored", stats.zip_stored_media_count],
  ].filter(([, value]) => Number(value) > 0);

  if (stats.toc_status && stats.toc_status !== "unchanged") {
    statRows.push(["stat_toc_status", stats.toc_status]);
  }
  if (stats.cover_generated) {
    statRows.push(["stat_cover_generated", t("yes")]);
  }
  if (stats.cover_registered) {
    statRows.push(["stat_cover_registered", t("yes")]);
  }
  if (totalTextFixes > 0) {
    statRows.push([
      "stat_text_fixes",
      `${tf.encoding_fixes || 0}/${tf.whitespace_fixes || 0}/${tf.ligature_fixes || 0}/${tf.unicode_normalizations || 0}/${tf.quote_fixes || 0}/${tf.punctuation_fixes || 0}`,
    ]);
  }

  if (statRows.length > 0) {
    const grid = document.createElement("div");
    grid.className = "stats-grid";
    for (const [labelKey, value] of statRows) {
      const item = document.createElement("div");
      item.className = "stat-item";
      const lbl = document.createElement("span");
      lbl.className = "stat-label";
      lbl.textContent = t(labelKey);
      const val = document.createElement("span");
      val.className = "stat-val";
      val.textContent = String(value);
      item.append(lbl, val);
      grid.appendChild(item);
    }
    card.appendChild(grid);
  } else {
    const note = document.createElement("p");
    note.className = "report-output";
    note.textContent = t("report_no_changes");
    card.appendChild(note);
  }

  if (Array.isArray(report.warnings) && report.warnings.length > 0) {
    const warnBox = document.createElement("div");
    warnBox.className = "warnings-box";
    const title = document.createElement("strong");
    title.textContent = t("report_warnings");
    const ul = document.createElement("ul");
    for (const w of report.warnings) {
      const li = document.createElement("li");
      li.textContent = String(w);
      ul.appendChild(li);
    }
    warnBox.append(title, ul);
    card.appendChild(warnBox);
  }

  return card;
}

function buildCompactDrawer(book, { onTitleChange, onAuthorChange } = {}) {
  const drawer = document.createElement("div");
  drawer.className = "compact-drawer";

  if (!book.inspection && book.status === "inspecting") {
    const hint = document.createElement("p");
    hint.className = "drawer-hint";
    hint.textContent = t("compact_no_details_yet");
    drawer.appendChild(hint);
    return drawer;
  }

  if ((book.status === "error" || book.status === "drm") && book.errorMessage) {
    const errDiv = document.createElement("div");
    errDiv.className = "alert alert-error";
    errDiv.textContent = book.errorMessage;
    drawer.appendChild(errDiv);
  }

  const fullBadges = buildDiagBadges(book, { essentialOnly: false });
  if (fullBadges) {
    const diagSec = document.createElement("div");
    diagSec.className = "drawer-section";
    const diagTitle = document.createElement("h4");
    diagTitle.className = "drawer-section-title";
    diagTitle.textContent = t("drawer_diagnostics");
    diagSec.append(diagTitle, fullBadges);
    drawer.appendChild(diagSec);
  }

  if (book.inspection && !book.inspection.has_drm && book.inspection.error_code === "OK") {
    const metaSec = document.createElement("div");
    metaSec.className = "drawer-section";
    const metaTitle = document.createElement("h4");
    metaTitle.className = "drawer-section-title";
    metaTitle.textContent = t("drawer_metadata");
    metaSec.append(metaTitle, buildMetadataFieldsGrid(book, { onTitleChange, onAuthorChange }));
    drawer.appendChild(metaSec);
  }

  if (book.status === "done" && book.report) {
    drawer.appendChild(buildReportCard(book));
  }

  return drawer;
}

function buildCompactBookItem(book) {
  const item = document.createElement("article");
  item.className = "book-item-compact";
  item.dataset.bookId = book.id;
  item.dataset.expanded = String(Boolean(book.detailsExpanded));

  const meta = book.inspection?.metadata || {};
  const row = document.createElement("div");
  row.className = "compact-row";

  // 1. Mini cover
  row.appendChild(buildCoverBox(book, true));

  // 2. Title, author, savings & essential badges
  const main = document.createElement("div");
  main.className = "compact-main";

  const titleLine = document.createElement("div");
  titleLine.className = "compact-title-line";

  const titleText = book.edits.title || meta.title || book.filename;
  const titleEl = document.createElement("h3");
  titleEl.className = "compact-title";
  titleEl.textContent = titleText;
  titleEl.title = titleText;
  titleLine.appendChild(titleEl);

  if (book.status === "done" && book.report) {
    const savings = formatCompactSavings(book.report);
    const savingsEl = document.createElement("span");
    savingsEl.className = "compact-savings";
    savingsEl.dataset.saved = String(savings.saved);
    savingsEl.textContent = savings.text;
    titleLine.appendChild(savingsEl);
  }

  const metaLine = document.createElement("div");
  metaLine.className = "compact-meta-line";

  const subEl = document.createElement("span");
  subEl.className = "compact-subtitle";
  const formatCompactSub = (authorVal) => {
    const base = authorVal ? `${authorVal} · ${book.filename}` : book.filename;
    return book.status === "done" && book.report ? base : `${base} · ${formatBytes(book.fileSize)}`;
  };
  const initialAuthor = book.edits.author || meta.author || "";
  subEl.textContent = formatCompactSub(initialAuthor);
  subEl.title = subEl.textContent;
  metaLine.appendChild(subEl);

  const essentialBadges = buildDiagBadges(book, { essentialOnly: true });
  if (essentialBadges) {
    metaLine.appendChild(essentialBadges);
  }

  main.append(titleLine, metaLine);
  row.appendChild(main);

  // 3. Inline status or live progress
  const statusCol = document.createElement("div");
  statusCol.className = "compact-status";
  if (book.status === "processing") {
    statusCol.appendChild(buildProgressBlock(book, { compact: true }));
  } else {
    const statusBadge = createStatusBadge(book.status);
    if ((book.status === "error" || book.status === "drm") && book.errorMessage) {
      statusBadge.title = book.errorMessage;
    }
    statusCol.appendChild(statusBadge);
  }
  row.appendChild(statusCol);

  // 4. Quick actions + Details drawer toggle
  const actionsCol = document.createElement("div");
  actionsCol.className = "compact-actions";

  if (book.status !== "drm" && book.status !== "inspecting") {
    const optBtn = document.createElement("button");
    optBtn.type = "button";
    optBtn.className = "btn btn-primary btn-sm";
    optBtn.textContent = book.status === "done" ? t("btn_reoptimize") : t("btn_optimize");
    optBtn.disabled =
      !state.runtimeReady ||
      !state.optionsValid ||
      state.isBatchRunning ||
      book.status === "processing";
    optBtn.addEventListener("click", () => {
      void optimizeSingleBook(book);
    });
    actionsCol.appendChild(optBtn);
  }

  if (book.status === "done" && book.downloadUrl) {
    const dlBtn = document.createElement("button");
    dlBtn.type = "button";
    dlBtn.className = "btn btn-secondary btn-sm";
    dlBtn.textContent = t("btn_download_short");
    dlBtn.title = t("btn_download");
    dlBtn.addEventListener("click", () => {
      triggerBrowserDownload(book.downloadUrl, book.report?.output_filename || book.filename);
    });
    actionsCol.appendChild(dlBtn);
  }

  const detailsBtn = document.createElement("button");
  detailsBtn.type = "button";
  detailsBtn.className = "btn btn-ghost btn-sm btn-details-toggle";
  detailsBtn.setAttribute("aria-expanded", String(Boolean(book.detailsExpanded)));
  detailsBtn.textContent = book.detailsExpanded ? t("btn_hide_details") : t("btn_details");
  detailsBtn.addEventListener("click", () => {
    book.detailsExpanded = !book.detailsExpanded;
    const replacement = buildCompactBookItem(book);
    item.replaceWith(replacement);
    const nextToggle = replacement.querySelector(".btn-details-toggle");
    if (nextToggle) {
      nextToggle.focus();
    }
  });
  actionsCol.appendChild(detailsBtn);

  const rmBtn = document.createElement("button");
  rmBtn.type = "button";
  rmBtn.className = "btn btn-ghost btn-sm";
  rmBtn.textContent = t("btn_remove");
  rmBtn.disabled = book.status === "processing";
  rmBtn.addEventListener("click", () => {
    void removeBook(book.id);
  });
  actionsCol.appendChild(rmBtn);

  row.appendChild(actionsCol);
  item.appendChild(row);

  if (book.detailsExpanded) {
    item.appendChild(
      buildCompactDrawer(book, {
        onTitleChange: (nextTitle) => {
          titleEl.textContent = nextTitle;
          titleEl.title = nextTitle;
        },
        onAuthorChange: (nextAuthor) => {
          subEl.textContent = formatCompactSub(nextAuthor);
          subEl.title = subEl.textContent;
        },
      })
    );
  }

  return item;
}

function buildDetailedBookCard(book) {
  const card = document.createElement("article");
  card.className = "book-card";
  card.dataset.bookId = book.id;

  const meta = book.inspection?.metadata || {};

  // Top row: cover + main metadata & badges
  const top = document.createElement("div");
  top.className = "book-top";

  const coverBox = buildCoverBox(book, false);

  const main = document.createElement("div");
  main.className = "book-main";

  const headerRow = document.createElement("div");
  headerRow.className = "book-header-row";

  const titleWrap = document.createElement("div");
  const titleEl = document.createElement("h3");
  titleEl.className = "book-title";
  titleEl.textContent = book.edits.title || meta.title || book.filename;

  const subEl = document.createElement("p");
  subEl.className = "book-subtitle";
  const formatDetailedSub = (authorVal) =>
    authorVal
      ? `${authorVal} · ${book.filename} · ${formatBytes(book.fileSize)}`
      : `${book.filename} · ${formatBytes(book.fileSize)}`;
  subEl.textContent = formatDetailedSub(book.edits.author || meta.author || "");
  titleWrap.append(titleEl, subEl);

  headerRow.append(titleWrap, createStatusBadge(book.status));
  main.appendChild(headerRow);

  // Diagnostics badges
  const badgesRow = buildDiagBadges(book, { essentialOnly: false });
  if (badgesRow) {
    main.appendChild(badgesRow);
  }

  top.append(coverBox, main);
  card.appendChild(top);

  // Metadata edits (when inspectable and not DRM-blocked)
  if (book.inspection && !book.inspection.has_drm && book.inspection.error_code === "OK") {
    const details = document.createElement("details");
    details.className = "meta-details";
    details.open = Boolean(book.metaExpanded);
    details.addEventListener("toggle", () => {
      book.metaExpanded = details.open;
    });
    const summary = document.createElement("summary");
    summary.textContent = t("meta_edit_summary");
    details.appendChild(summary);
    details.appendChild(
      buildMetadataFieldsGrid(book, {
        onTitleChange: (nextTitle) => {
          titleEl.textContent = nextTitle;
        },
        onAuthorChange: (nextAuthor) => {
          subEl.textContent = formatDetailedSub(nextAuthor);
        },
      })
    );
    card.appendChild(details);
  }

  // Progress bar when processing
  if (book.status === "processing") {
    card.appendChild(buildProgressBlock(book, { compact: false }));
  }

  // Error message
  if ((book.status === "error" || book.status === "drm") && book.errorMessage) {
    const errDiv = document.createElement("div");
    errDiv.className = "alert alert-error";
    errDiv.textContent = book.errorMessage;
    card.appendChild(errDiv);
  }

  // Report card on success
  if (book.status === "done" && book.report) {
    card.appendChild(buildReportCard(book));
  }

  // Action buttons
  const actionsRow = document.createElement("div");
  actionsRow.className = "book-actions";

  const leftActions = document.createElement("div");
  leftActions.className = "book-actions-left";

  if (book.status !== "drm" && book.status !== "inspecting") {
    const optBtn = document.createElement("button");
    optBtn.type = "button";
    optBtn.className = "btn btn-primary btn-sm";
    optBtn.textContent = book.status === "done" ? t("btn_reoptimize") : t("btn_optimize");
    optBtn.disabled =
      !state.runtimeReady ||
      !state.optionsValid ||
      state.isBatchRunning ||
      book.status === "processing";
    optBtn.addEventListener("click", () => {
      void optimizeSingleBook(book);
    });
    leftActions.appendChild(optBtn);
  }

  if (book.status === "done" && book.downloadUrl) {
    const dlBtn = document.createElement("button");
    dlBtn.type = "button";
    dlBtn.className = "btn btn-secondary btn-sm";
    dlBtn.textContent = t("btn_download");
    dlBtn.addEventListener("click", () => {
      triggerBrowserDownload(book.downloadUrl, book.report?.output_filename || book.filename);
    });
    leftActions.appendChild(dlBtn);
  }

  const rmBtn = document.createElement("button");
  rmBtn.type = "button";
  rmBtn.className = "btn btn-ghost btn-sm";
  rmBtn.textContent = t("btn_remove");
  rmBtn.disabled = book.status === "processing";
  rmBtn.addEventListener("click", () => {
    void removeBook(book.id);
  });

  actionsRow.append(leftActions, rmBtn);
  card.appendChild(actionsRow);

  return card;
}

function renderQueue() {
  dom.booksList.dataset.view = state.viewMode;
  dom.booksList.textContent = "";
  const isCompact = state.viewMode === "compact";
  for (const book of state.books) {
    dom.booksList.appendChild(
      isCompact ? buildCompactBookItem(book) : buildDetailedBookCard(book)
    );
  }
  updateBatchControls();
}

function bindEvents() {
  dom.langSelect.addEventListener("change", () => {
    const next = dom.langSelect.value;
    state.lang = SUPPORTED_LANGS.includes(next) ? next : DEFAULT_LANG;
    applyStaticTranslations();
  });

  dom.viewCompact.addEventListener("click", () => {
    setViewMode("compact");
  });

  dom.viewDetailed.addEventListener("click", () => {
    setViewMode("detailed");
  });

  dom.btnResetPreset.addEventListener("click", () => {
    const targetPreset = state.preset === "custom" ? "balanced" : state.preset;
    state.preset = targetPreset;
    applyPresetToControls(targetPreset);
    renderPresetSelector();
    renderQueue();
    void validateCurrentOptions();
  });

  // Live range outputs
  dom.optImagesJpegQuality.addEventListener("input", () => {
    dom.valJpegQuality.textContent = dom.optImagesJpegQuality.value;
    markCustomPresetOnManualEdit();
  });

  dom.optImagesContrastFactor.addEventListener("input", () => {
    dom.valContrastFactor.textContent = Number(dom.optImagesContrastFactor.value).toFixed(2);
    markCustomPresetOnManualEdit();
  });

  // All remaining advanced controls switch preset to Custom when tweaked
  const trackedInputs = dom.advancedPanel.querySelectorAll("input, select");
  for (const input of trackedInputs) {
    if (input === dom.optImagesJpegQuality || input === dom.optImagesContrastFactor) {
      continue;
    }
    const eventName =
      input.tagName === "SELECT" || input.type === "checkbox" ? "change" : "input";
    input.addEventListener(eventName, markCustomPresetOnManualEdit);
  }

  // Template placeholder chips
  for (const chip of document.querySelectorAll(".chip-btn")) {
    chip.addEventListener("click", () => {
      const token = chip.getAttribute("data-placeholder") || "";
      const input = dom.optMetaFilenameTemplate;
      const start = input.selectionStart ?? input.value.length;
      const end = input.selectionEnd ?? input.value.length;
      input.value = input.value.slice(0, start) + token + input.value.slice(end);
      input.focus();
      input.setSelectionRange(start + token.length, start + token.length);
      markCustomPresetOnManualEdit();
    });
  }

  // Dropzone & file input
  dom.btnBrowse.addEventListener("click", (e) => {
    e.stopPropagation();
    dom.fileInput.click();
  });

  dom.dropzone.addEventListener("click", () => {
    dom.fileInput.click();
  });

  dom.fileInput.addEventListener("change", () => {
    void addFiles(dom.fileInput.files);
    dom.fileInput.value = "";
  });

  dom.dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dom.dropzone.classList.add("is-dragover");
  });

  dom.dropzone.addEventListener("dragleave", () => {
    dom.dropzone.classList.remove("is-dragover");
  });

  dom.dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dom.dropzone.classList.remove("is-dragover");
    if (e.dataTransfer?.files) {
      void addFiles(e.dataTransfer.files);
    }
  });

  // Batch actions
  dom.btnOptimizeAll.addEventListener("click", () => {
    void optimizeAllBooks();
  });

  dom.btnDownloadZip.addEventListener("click", () => {
    void downloadAllAsZip();
  });

  dom.btnClearAll.addEventListener("click", () => {
    void clearAllBooks();
  });
}

async function bootstrap() {
  bindEvents();
  syncDependentControls();
  applyStaticTranslations();
  setupWorker();

  try {
    const initData = await callWorker("init", {});
    if (initData.profiles) {
      state.profiles = initData.profiles;
      state.device = initData.profiles.default_device || "x4_classic";
      state.preset = initData.profiles.default_preset || "balanced";
    }
    if (typeof initData.maxFileSize === "number" && initData.maxFileSize > 0) {
      state.maxFileSize = initData.maxFileSize;
    }
    state.runtimeReady = true;
    state.runtimeError = "";
    applyPresetToControls(state.preset);
    applyStaticTranslations();
    await validateCurrentOptions();
  } catch (err) {
    state.runtimeReady = false;
    state.runtimeError = err instanceof Error ? err.message : String(err);
    renderRuntimeStatus();
  }
}

void bootstrap();
