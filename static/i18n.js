// Bilingual i18n dictionary for epubslim Web UI (English default, Italian toggle).

export const DEFAULT_LANG = "en";
export const SUPPORTED_LANGS = ["en", "it"];
const STORAGE_KEY = "epubslim.lang";

export const MESSAGES = {
  en: {
    // Header & status
    app_tagline: "100% local EPUB optimizer for pocket e-ink readers",
    privacy_badge: "100% Local · Zero Uploads",
    lang_label: "Language",
    status_boot_pyodide: "Loading Python runtime (Pyodide)…",
    status_boot_packages: "Loading lxml, Pillow & cssutils…",
    status_boot_modules: "Loading epubslim modules…",
    status_ready: "Ready · Runs offline in your browser",
    status_error: "Runtime error: {error}",

    // Device & presets
    section_config: "Optimization Setup",
    section_device: "Target E-Ink Device",
    section_preset: "Preset",
    device_specs: "{width}×{height} · {kb} KB chapters",
    preset_balanced_label: "Balanced",
    preset_balanced_desc:
      "All-rounder for novels & non-fiction: 8-bit grayscale JPEG, 4.3\" CSS cleanup, font removal, and safe text repair.",
    preset_text_only_label: "Text-Only",
    preset_text_only_desc:
      "Lightweight text mode: strips interior images (keeps cover), 100 KB chapter splits, full CSS/DOM/table cleanup.",
    preset_illustrated_novel_label: "Illustrated Novel",
    preset_illustrated_novel_desc:
      "Auto-selects 2-bit indexed PNG for line-art/diagrams and continuous grayscale JPEG for photos.",
    preset_light_novel_label: "Light Novel / Manga",
    preset_light_novel_desc:
      "Splits landscape double-page spreads in reading order and preserves tables.",
    preset_custom_label: "Custom",
    preset_custom_desc: "Customized options based on your manual adjustments.",
    btn_reset_preset: "Reset to preset defaults",

    // Advanced panel
    advanced_summary: "Advanced Controls (all v1 options)",
    group_images: "Images & Covers",
    group_css: "CSS & Fonts (4.3\" E-Ink)",
    group_dom: "DOM, Tables & Footnotes",
    group_structure: "Structure, Chapters & TOC",
    group_text: "Text Cleanup (Multilingual-Safe)",
    group_metadata: "Metadata & Output Filename",

    // Image options
    opt_image_mode: "Image Mode",
    img_mode_grayscale_jpeg: "8-bit Grayscale JPEG (default)",
    img_mode_indexed_png_auto: "Auto Indexed 2-bit PNG / Grayscale JPEG",
    img_mode_dithered_4level: "Lossless 4-level Dithered PNG",
    img_mode_color_jpeg: "Color Baseline JPEG",
    img_mode_strip_all: "Strip All Images (keep cover)",
    opt_jpeg_quality: "JPEG Quality",
    opt_contrast_boost: "Boost contrast for e-ink",
    opt_contrast_factor: "Contrast Factor",
    opt_skip_small_jpeg: "Keep small baseline JPEGs untouched",
    opt_small_jpeg_kb: "Small JPEG Threshold (KB)",
    opt_unwrap_svg: "Unwrap inline SVG image wrappers",
    opt_remove_orphans: "Remove unreferenced orphan images",
    opt_ln_mode: "Split Light Novel double-page spreads",
    opt_ln_rotate_left: "Rotate landscape spreads counter-clockwise",
    opt_generate_cover: "Generate cover if missing",

    // CSS options
    opt_remove_fonts: "Remove embedded fonts & @font-face",
    opt_strip_font_families: "Strip dangling font-family declarations",
    opt_sanitize_css: "Sanitize CSS for 4.3\" small screens",
    opt_remove_unused_css: "Prune unused CSS selectors",
    opt_strip_colors: "Strip text & background colors",
    opt_normalize_alignment: "Normalize text alignment",
    opt_remove_layout_hacks: "Remove floats, fixed widths & layout hacks",
    opt_strip_inline_styles: "Strip inline style attributes",
    opt_prune_empty_css: "Remove empty stylesheets",

    // DOM options
    opt_repair_xhtml: "Repair malformed HTML to strict UTF-8 XHTML",
    opt_strip_attrs: "Strip unnecessary attributes (keeps dir/lang/ruby)",
    opt_unwrap_spans: "Unwrap redundant nested <span> / <div>",
    opt_clean_kepub: "Clean Kobo .kepub.epub koboSpan wrappers",
    opt_strip_comments: "Strip HTML comments",
    opt_minify_xhtml: "Compact XHTML serialization",
    opt_strip_scripts_media: "Remove scripts, audio, video & SMIL",
    opt_strip_xpgt: "Remove Adobe XPGT page templates",
    opt_linearize_tables: "Linearize wide multi-column tables",
    opt_normalize_footnotes: "Normalize footnote anchors for e-ink",
    opt_chapter_page_breaks: "Insert page breaks before headings (opt-in)",

    // Structure options
    opt_split_chapters: "Split oversized XHTML chapters",
    opt_chapter_max_kb: "Max Chapter Size (KB)",
    opt_chapter_max_kb_placeholder: "Device default ({kb} KB)",
    opt_repair_toc: "Repair broken TOC links",
    opt_sync_toc: "Sync EPUB 2 (toc.ncx) & EPUB 3 (nav.xhtml)",
    opt_normalize_lang: "Normalize dc:language & xml:lang (BCP-47)",
    opt_default_lang: "Fallback Language (BCP-47)",
    opt_default_lang_placeholder: "e.g. en, it, ja (optional)",
    opt_zip_stored_media: "Store pre-compressed images uncompressed (MCU fast)",

    // Text options
    opt_text_enabled: "Enable multilingual-safe text cleanup",
    opt_fix_encoding: "Repair European mojibake (CJK/Cyrillic/RTL safe)",
    opt_fix_whitespace: "Normalize whitespace & control characters",
    opt_fix_ligatures: "Fix OCR ligatures (ﬁ, ﬂ, ﬃ…)",
    opt_normalize_unicode: "Normalize Unicode to NFC",
    opt_typography_warning:
      "Opt-in typography transforms (OFF by default to preserve original language style):",
    opt_normalize_quotes: "Normalize quotation marks (opt-in)",
    opt_fix_punctuation: "Normalize punctuation spacing (opt-in)",

    // Metadata options
    opt_clean_store_meta: "Strip store & Calibre junk metadata",
    opt_filename_format: "Output Filename Format",
    fmt_author_title: "Author - Title",
    fmt_title_author: "Title - Author",
    fmt_title: "Title only",
    fmt_original: "Original filename",
    fmt_custom: "Custom template…",
    opt_filename_template: "Custom Template",
    opt_filename_template_placeholder: "{series} #{series_index} - {title}",
    opt_template_hint: "Click a placeholder to insert:",
    validation_invalid: "Invalid options: {error}",

    // Dropzone & queue
    section_books: "Books Queue",
    dropzone_title: "Drop .epub or .kepub.epub files here",
    dropzone_subtitle: "or click to browse · Max 100 MB per file · Processed locally in RAM",
    btn_browse: "Choose EPUB Files",
    btn_optimize_all: "Optimize All ({count})",
    btn_download_zip: "Download All (.zip)",
    btn_clear_all: "Clear All",
    queue_empty: "No books added yet. Drop one or more EPUBs to inspect and optimize.",
    queue_summary: "{total} book(s) · {ready} ready · {done} optimized",
    batch_progress: "Optimizing {current} / {total}…",
    batch_saved: "Saved {saved} ({pct}%)",
    batch_grew: "+{delta} ({pct}%)",
    err_unsupported_ext: "Skipped \"{name}\": only .epub and .kepub.epub files are supported.",
    err_too_large: "Skipped \"{name}\": exceeds the 100 MB browser limit ({size}).",
    err_zip_failed: "Failed to build ZIP bundle: {error}",

    // Book card
    cover_missing: "No Cover",
    status_inspecting: "Inspecting…",
    status_book_ready: "Ready",
    status_processing: "Optimizing…",
    status_done: "Optimized",
    status_failed: "Failed",
    status_drm: "DRM Blocked",
    btn_optimize: "Optimize",
    btn_reoptimize: "Re-optimize",
    btn_download: "Download .epub",
    btn_download_short: "Download",
    btn_remove: "Remove",

    // View switcher & compact drawer
    view_mode_label: "View mode",
    view_compact: "Compact",
    view_detailed: "Detailed",
    btn_details: "Details",
    btn_hide_details: "Hide",
    drawer_diagnostics: "Diagnostics",
    drawer_metadata: "Metadata",
    compact_no_details_yet: "Inspecting book details…",
    compact_savings: "-{pct}%",
    compact_grew: "+{pct}%",

    // Diagnostics badges
    badge_oversized: "Oversized chapter ({kb} KB > {limit} KB)",
    badge_fonts: "{count} embedded font(s)",
    badge_kepub: ".kepub.epub detected",
    badge_drm: "DRM Protected",
    badge_no_toc: "Missing TOC",
    diag_summary: "{chapters} ch · max {maxKb} KB · {images} img · {fonts} fonts",

    // Metadata edits
    meta_edit_summary: "Edit metadata (optional)",
    meta_title: "Title",
    meta_author: "Author",
    meta_language: "Language",
    meta_series: "Series",
    meta_series_index: "Series #",

    // Report card
    report_heading: "Optimization Report",
    report_saved: "Saved {saved} ({pct}%)",
    report_grew: "+{delta} ({pct}%)",
    report_output_name: "Output file",
    report_warnings: "Warnings",
    report_no_changes: "Archive repackaged cleanly with zero destructive changes needed.",
    stat_images_converted: "Images converted",
    stat_images_skipped: "Small JPEGs kept",
    stat_images_stripped: "Images stripped",
    stat_images_split: "Spreads split",
    stat_orphan_images: "Orphan images removed",
    stat_inline_svgs: "Inline SVGs unwrapped",
    stat_fonts_removed: "Fonts removed",
    stat_css_rules: "CSS rules pruned",
    stat_css_props: "CSS properties pruned",
    stat_css_files: "Empty CSS removed",
    stat_chapters_split: "Chapters split",
    stat_spans_unwrapped: "Spans/divs unwrapped",
    stat_scripts_media: "Scripts/media removed",
    stat_tables_linearized: "Tables linearized",
    stat_footnotes_normalized: "Footnotes normalized",
    stat_toc_status: "TOC status",
    stat_toc_repaired: "TOC links repaired",
    stat_metadata_stripped: "Store metadata stripped",
    stat_cover_generated: "Missing cover generated",
    stat_cover_registered: "Cover registered in OPF",
    stat_text_fixes: "Text fixes (enc/ws/lig/nfc/q/p)",
    stat_zip_stored: "MCU ZIP_STORED media",
    yes: "Yes",
    no: "No",

    // Footer
    footer_note: "epubslim · MIT License · Pure client-side WebAssembly (Pyodide)",
  },

  it: {
    // Header & status
    app_tagline: "Ottimizzatore EPUB 100% locale per lettori e-ink tascabili",
    privacy_badge: "100% Locale · Zero Upload",
    lang_label: "Lingua",
    status_boot_pyodide: "Caricamento runtime Python (Pyodide)…",
    status_boot_packages: "Caricamento lxml, Pillow e cssutils…",
    status_boot_modules: "Caricamento moduli epubslim…",
    status_ready: "Pronto · Esecuzione locale nel browser",
    status_error: "Errore runtime: {error}",

    // Device & presets
    section_config: "Configurazione Ottimizzazione",
    section_device: "Dispositivo E-Ink",
    section_preset: "Preset",
    device_specs: "{width}×{height} · capitoli {kb} KB",
    preset_balanced_label: "Balanced",
    preset_balanced_desc:
      "Profilo predefinito per romanzi e saggi: JPEG 8-bit in scala di grigi, pulizia CSS 4.3\", rimozione font e riparazione testo sicura.",
    preset_text_only_label: "Text-Only",
    preset_text_only_desc:
      "Modalità solo testo leggera: rimuove le immagini interne (mantiene la copertina), capitoli da 100 KB, pulizia completa CSS/DOM/tabelle.",
    preset_illustrated_novel_label: "Illustrated Novel",
    preset_illustrated_novel_desc:
      "Seleziona automaticamente PNG indicizzato 2-bit per diagrammi/disegni e JPEG in scala di grigi per le foto.",
    preset_light_novel_label: "Light Novel / Manga",
    preset_light_novel_desc:
      "Divide le doppie pagine panoramiche in ordine di lettura e preserva le tabelle.",
    preset_custom_label: "Custom",
    preset_custom_desc: "Opzioni personalizzate in base alle tue modifiche manuali.",
    btn_reset_preset: "Ripristina predefiniti del preset",

    // Advanced panel
    advanced_summary: "Controlli Avanzati (tutte le opzioni v1)",
    group_images: "Immagini e Copertine",
    group_css: "CSS e Font (E-Ink 4.3\")",
    group_dom: "DOM, Tabelle e Note",
    group_structure: "Struttura, Capitoli e Indice",
    group_text: "Pulizia Testo (Multilingua)",
    group_metadata: "Metadati e Nome File",

    // Image options
    opt_image_mode: "Modalità Immagini",
    img_mode_grayscale_jpeg: "JPEG Scala di Grigi 8-bit (predefinito)",
    img_mode_indexed_png_auto: "Auto PNG 2-bit Indicizzato / JPEG Grigi",
    img_mode_dithered_4level: "PNG 4 livelli Dithered Lossless",
    img_mode_color_jpeg: "JPEG Baseline a Colori",
    img_mode_strip_all: "Rimuovi Tutte le Immagini (tieni copertina)",
    opt_jpeg_quality: "Qualità JPEG",
    opt_contrast_boost: "Aumenta contrasto per e-ink",
    opt_contrast_factor: "Fattore Contrasto",
    opt_skip_small_jpeg: "Mantieni intatti i piccoli JPEG baseline",
    opt_small_jpeg_kb: "Soglia JPEG Piccoli (KB)",
    opt_unwrap_svg: "Estrai immagini da wrapper SVG inline",
    opt_remove_orphans: "Rimuovi immagini orfane non referenziate",
    opt_ln_mode: "Dividi doppie pagine Light Novel",
    opt_ln_rotate_left: "Ruota doppie pagine in senso antiorario",
    opt_generate_cover: "Genera copertina se assente",

    // CSS options
    opt_remove_fonts: "Rimuovi font incorporati e @font-face",
    opt_strip_font_families: "Rimuovi dichiarazioni font-family orfane",
    opt_sanitize_css: "Pulisci CSS per schermi 4.3\"",
    opt_remove_unused_css: "Elimina selettori CSS inutilizzati",
    opt_strip_colors: "Rimuovi colori testo e sfondo",
    opt_normalize_alignment: "Normalizza allineamento testo",
    opt_remove_layout_hacks: "Rimuovi float, larghezze fisse e layout hack",
    opt_strip_inline_styles: "Rimuovi attributi style inline",
    opt_prune_empty_css: "Rimuovi fogli di stile vuoti",

    // DOM options
    opt_repair_xhtml: "Ripara HTML malformato in XHTML UTF-8 stretto",
    opt_strip_attrs: "Rimuovi attributi inutili (mantiene dir/lang/ruby)",
    opt_unwrap_spans: "Srotola <span> / <div> ridondanti",
    opt_clean_kepub: "Pulisci wrapper koboSpan dei file .kepub.epub",
    opt_strip_comments: "Rimuovi commenti HTML",
    opt_minify_xhtml: "Serializzazione XHTML compatta",
    opt_strip_scripts_media: "Rimuovi script, audio, video e SMIL",
    opt_strip_xpgt: "Rimuovi template Adobe XPGT",
    opt_linearize_tables: "Linearizza tabelle larghe multi-colonna",
    opt_normalize_footnotes: "Normalizza ancore delle note per e-ink",
    opt_chapter_page_breaks: "Inserisci interruzione pagina prima dei titoli (opt-in)",

    // Structure options
    opt_split_chapters: "Dividi capitoli XHTML troppo grandi",
    opt_chapter_max_kb: "Dimensione Max Capitolo (KB)",
    opt_chapter_max_kb_placeholder: "Predefinito dispositivo ({kb} KB)",
    opt_repair_toc: "Ripara collegamenti indice (TOC) rotti",
    opt_sync_toc: "Sincronizza EPUB 2 (toc.ncx) ed EPUB 3 (nav.xhtml)",
    opt_normalize_lang: "Normalizza dc:language e xml:lang (BCP-47)",
    opt_default_lang: "Lingua di Fallback (BCP-47)",
    opt_default_lang_placeholder: "es. it, en, ja (opzionale)",
    opt_zip_stored_media: "Archivia immagini già compresse senza DEFLATE (MCU)",

    // Text options
    opt_text_enabled: "Abilita pulizia testo sicura per tutte le lingue",
    opt_fix_encoding: "Ripara mojibake europeo (sicuro per CJK/Cirillico/RTL)",
    opt_fix_whitespace: "Normalizza spazi e caratteri di controllo",
    opt_fix_ligatures: "Correggi legature OCR (ﬁ, ﬂ, ﬃ…)",
    opt_normalize_unicode: "Normalizza Unicode in NFC",
    opt_typography_warning:
      "Trasformazioni tipografiche opt-in (disattivate di default per preservare lo stile originale):",
    opt_normalize_quotes: "Normalizza virgolette (opt-in)",
    opt_fix_punctuation: "Normalizza spazi punteggiatura (opt-in)",

    // Metadata options
    opt_clean_store_meta: "Rimuovi metadati store e Calibre",
    opt_filename_format: "Formato Nome File Output",
    fmt_author_title: "Autore - Titolo",
    fmt_title_author: "Titolo - Autore",
    fmt_title: "Solo titolo",
    fmt_original: "Nome file originale",
    fmt_custom: "Template personalizzato…",
    opt_filename_template: "Template Personalizzato",
    opt_filename_template_placeholder: "{series} #{series_index} - {title}",
    opt_template_hint: "Clicca un segnaposto per inserirlo:",
    validation_invalid: "Opzioni non valide: {error}",

    // Dropzone & queue
    section_books: "Coda Libri",
    dropzone_title: "Trascina qui i file .epub o .kepub.epub",
    dropzone_subtitle: "oppure clicca per selezionare · Max 100 MB per file · Elaborati localmente in RAM",
    btn_browse: "Scegli File EPUB",
    btn_optimize_all: "Ottimizza Tutti ({count})",
    btn_download_zip: "Scarica Tutti (.zip)",
    btn_clear_all: "Svuota Coda",
    queue_empty: "Nessun libro aggiunto. Trascina uno o più EPUB per ispezionarli e ottimizzarli.",
    queue_summary: "{total} libr{total,plural} · {ready} pronti · {done} ottimizzati",
    batch_progress: "Ottimizzazione {current} / {total}…",
    batch_saved: "Risparmiati {saved} ({pct}%)",
    batch_grew: "+{delta} ({pct}%)",
    err_unsupported_ext: "Ignorato \"{name}\": sono supportati solo file .epub e .kepub.epub.",
    err_too_large: "Ignorato \"{name}\": supera il limite browser di 100 MB ({size}).",
    err_zip_failed: "Errore nella creazione del pacchetto ZIP: {error}",

    // Book card
    cover_missing: "Nessuna Copertina",
    status_inspecting: "Ispezione…",
    status_book_ready: "Pronto",
    status_processing: "Ottimizzazione…",
    status_done: "Ottimizzato",
    status_failed: "Errore",
    status_drm: "Bloccato DRM",
    btn_optimize: "Ottimizza",
    btn_reoptimize: "Ri-ottimizza",
    btn_download: "Scarica .epub",
    btn_download_short: "Scarica",
    btn_remove: "Rimuovi",

    // View switcher & compact drawer
    view_mode_label: "Modalità vista",
    view_compact: "Compatta",
    view_detailed: "Dettagliata",
    btn_details: "Dettagli",
    btn_hide_details: "Chiudi",
    drawer_diagnostics: "Diagnostica",
    drawer_metadata: "Metadati",
    compact_no_details_yet: "Ispezione dettagli libro…",
    compact_savings: "-{pct}%",
    compact_grew: "+{pct}%",

    // Diagnostics badges
    badge_oversized: "Capitolo grande ({kb} KB > {limit} KB)",
    badge_fonts: "{count} font incorporati",
    badge_kepub: "Rilevato .kepub.epub",
    badge_drm: "Protetto da DRM",
    badge_no_toc: "Indice assente",
    diag_summary: "{chapters} cap · max {maxKb} KB · {images} img · {fonts} font",

    // Metadata edits
    meta_edit_summary: "Modifica metadati (opzionale)",
    meta_title: "Titolo",
    meta_author: "Autore",
    meta_language: "Lingua",
    meta_series: "Serie",
    meta_series_index: "N. Serie",

    // Report card
    report_heading: "Report Ottimizzazione",
    report_saved: "Risparmiati {saved} ({pct}%)",
    report_grew: "+{delta} ({pct}%)",
    report_output_name: "File generato",
    report_warnings: "Avvisi",
    report_no_changes: "Archivio ricompresso in modo pulito senza modifiche distruttive.",
    stat_images_converted: "Immagini convertite",
    stat_images_skipped: "Piccoli JPEG mantenuti",
    stat_images_stripped: "Immagini rimosse",
    stat_images_split: "Doppie pagine divise",
    stat_orphan_images: "Immagini orfane rimosse",
    stat_inline_svgs: "SVG inline estratti",
    stat_fonts_removed: "Font rimossi",
    stat_css_rules: "Regole CSS eliminate",
    stat_css_props: "Proprietà CSS eliminate",
    stat_css_files: "CSS vuoti rimossi",
    stat_chapters_split: "Capitoli divisi",
    stat_spans_unwrapped: "Span/div srotolati",
    stat_scripts_media: "Script/media rimossi",
    stat_tables_linearized: "Tabelle linearizzate",
    stat_footnotes_normalized: "Note normalizzate",
    stat_toc_status: "Stato indice (TOC)",
    stat_toc_repaired: "Link indice riparati",
    stat_metadata_stripped: "Metadati store rimossi",
    stat_cover_generated: "Copertina generata",
    stat_cover_registered: "Copertina registrata OPF",
    stat_text_fixes: "Correzioni testo (enc/ws/lig/nfc/q/p)",
    stat_zip_stored: "Media MCU ZIP_STORED",
    yes: "Sì",
    no: "No",

    // Footer
    footer_note: "epubslim · Licenza MIT · 100% client-side WebAssembly (Pyodide)",
  },
};

export function getStoredLanguage() {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved && SUPPORTED_LANGS.includes(saved)) {
      return saved;
    }
  } catch {
    // Ignore storage restriction errors in sandboxed/private browsers.
  }
  return DEFAULT_LANG;
}

export function storeLanguage(lang) {
  if (!SUPPORTED_LANGS.includes(lang)) {
    return;
  }
  try {
    window.localStorage.setItem(STORAGE_KEY, lang);
  } catch {
    // Ignore storage restriction errors.
  }
}

export function translate(lang, key, params = {}) {
  const dict = MESSAGES[lang] || MESSAGES[DEFAULT_LANG];
  const fallback = MESSAGES[DEFAULT_LANG];
  let template = dict[key] ?? fallback[key] ?? key;

  // Lightweight plural helper for Italian "libro/libri"
  template = template.replace(/\{(\w+),plural\}/g, (_, name) => {
    const count = Number(params[name] ?? 0);
    return count === 1 ? "o" : "i";
  });

  return template.replace(/\{(\w+)\}/g, (_, name) =>
    params[name] !== undefined && params[name] !== null ? String(params[name]) : ""
  );
}
