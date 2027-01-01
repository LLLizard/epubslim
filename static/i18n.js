// Multilingual i18n dictionary for epubslim Web UI (English default; IT, ES, FR, DE selectable).

export const DEFAULT_LANG = "en";
export const SUPPORTED_LANGS = ["en", "it", "es", "fr", "de"];
export const LANGUAGE_LABELS = {
  en: "English",
  it: "Italiano",
  es: "Español",
  fr: "Français",
  de: "Deutsch",
};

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
    advanced_summary: "Advanced Controls",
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
    opt_ln_rotate_left: "RTL reading order (right page first)",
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
    queue_summary: "{total} {total,book,books} · {ready} ready · {done} optimized",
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
    badge_fonts: "{count} embedded {count,font,fonts}",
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
    footer_runtime_note:
      "The Python runtime (Pyodide) is fetched once from cdn.jsdelivr.net; your EPUB files stay on your device.",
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
    preset_custom_label: "Personalizzato",
    preset_custom_desc: "Opzioni personalizzate in base alle tue modifiche manuali.",
    btn_reset_preset: "Ripristina predefiniti del preset",

    // Advanced panel
    advanced_summary: "Controlli Avanzati",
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
    opt_ln_rotate_left: "Ordine di lettura RTL (pagina destra prima)",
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
    queue_summary:
      "{total} {total,libro,libri} · {ready} {ready,pronto,pronti} · {done} {done,ottimizzato,ottimizzati}",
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
    badge_fonts: "{count} font {count,incorporato,incorporati}",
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
    stat_cover_registered: "Copertina registrata in OPF",
    stat_text_fixes: "Correzioni testo (enc/ws/lig/nfc/q/p)",
    stat_zip_stored: "Media MCU ZIP_STORED",
    yes: "Sì",
    no: "No",

    // Footer
    footer_note: "epubslim · Licenza MIT · 100% client-side WebAssembly (Pyodide)",
    footer_runtime_note:
      "Il runtime Python (Pyodide) viene scaricato una sola volta da cdn.jsdelivr.net; i tuoi file EPUB restano sul tuo dispositivo.",
  },

  es: {
    // Header & status
    app_tagline: "Optimizador EPUB 100% local para lectores e-ink de bolsillo",
    privacy_badge: "100% Local · Cero Subidas",
    lang_label: "Idioma",
    status_boot_pyodide: "Cargando entorno Python (Pyodide)…",
    status_boot_packages: "Cargando lxml, Pillow y cssutils…",
    status_boot_modules: "Cargando módulos de epubslim…",
    status_ready: "Listo · Funciona sin conexión en tu navegador",
    status_error: "Error del entorno: {error}",

    // Device & presets
    section_config: "Configuración de Optimización",
    section_device: "Dispositivo E-Ink",
    section_preset: "Preajuste",
    device_specs: "{width}×{height} · capítulos de {kb} KB",
    preset_balanced_label: "Balanced",
    preset_balanced_desc:
      "Perfil equilibrado para novelas y ensayo: JPEG en escala de grises de 8 bits, limpieza CSS de 4.3\", eliminación de fuentes y reparación segura de texto.",
    preset_text_only_label: "Text-Only",
    preset_text_only_desc:
      "Modo ligero de solo texto: elimina imágenes internas (conserva la portada), capítulos de 100 KB y limpieza completa de CSS/DOM/tablas.",
    preset_illustrated_novel_label: "Illustrated Novel",
    preset_illustrated_novel_desc:
      "Selecciona automáticamente PNG indexado de 2 bits para diagramas/ilustraciones y JPEG en escala de grises para fotos.",
    preset_light_novel_label: "Light Novel / Manga",
    preset_light_novel_desc:
      "Divide las páginas dobles horizontales en orden de lectura y conserva las tablas.",
    preset_custom_label: "Personalizado",
    preset_custom_desc: "Opciones personalizadas según tus ajustes manuales.",
    btn_reset_preset: "Restablecer valores del preajuste",

    // Advanced panel
    advanced_summary: "Controles Avanzados",
    group_images: "Imágenes y Portadas",
    group_css: "CSS y Fuentes (E-Ink 4.3\")",
    group_dom: "DOM, Tablas y Notas",
    group_structure: "Estructura, Capítulos e Índice",
    group_text: "Limpieza de Texto (Multilingüe)",
    group_metadata: "Metadatos y Nombre de Archivo",

    // Image options
    opt_image_mode: "Modo de Imágenes",
    img_mode_grayscale_jpeg: "JPEG Escala de Grises 8 bits (predeterminado)",
    img_mode_indexed_png_auto: "Auto PNG Indexado 2 bits / JPEG Grises",
    img_mode_dithered_4level: "PNG 4 niveles con Tramado sin Pérdida",
    img_mode_color_jpeg: "JPEG Baseline en Color",
    img_mode_strip_all: "Eliminar Todas las Imágenes (conservar portada)",
    opt_jpeg_quality: "Calidad JPEG",
    opt_contrast_boost: "Aumentar contraste para e-ink",
    opt_contrast_factor: "Factor de Contraste",
    opt_skip_small_jpeg: "Mantener intactos los JPEG baseline pequeños",
    opt_small_jpeg_kb: "Umbral de JPEG Pequeños (KB)",
    opt_unwrap_svg: "Extraer imágenes de envoltorios SVG en línea",
    opt_remove_orphans: "Eliminar imágenes huérfanas sin referencias",
    opt_ln_mode: "Dividir páginas dobles de Light Novel",
    opt_ln_rotate_left: "Orden de lectura RTL (página derecha primero)",
    opt_generate_cover: "Generar portada si falta",

    // CSS options
    opt_remove_fonts: "Eliminar fuentes incrustadas y @font-face",
    opt_strip_font_families: "Eliminar declaraciones font-family huérfanas",
    opt_sanitize_css: "Limpiar CSS para pantallas de 4.3\"",
    opt_remove_unused_css: "Eliminar selectores CSS sin usar",
    opt_strip_colors: "Eliminar colores de texto y fondo",
    opt_normalize_alignment: "Normalizar alineación del texto",
    opt_remove_layout_hacks: "Eliminar floats, anchos fijos y hacks de diseño",
    opt_strip_inline_styles: "Eliminar atributos style en línea",
    opt_prune_empty_css: "Eliminar hojas de estilo vacías",

    // DOM options
    opt_repair_xhtml: "Reparar HTML malformado a XHTML UTF-8 estricto",
    opt_strip_attrs: "Eliminar atributos innecesarios (conserva dir/lang/ruby)",
    opt_unwrap_spans: "Desenvolver <span> / <div> redundantes",
    opt_clean_kepub: "Limpiar envoltorios koboSpan de archivos .kepub.epub",
    opt_strip_comments: "Eliminar comentarios HTML",
    opt_minify_xhtml: "Serialización XHTML compacta",
    opt_strip_scripts_media: "Eliminar scripts, audio, vídeo y SMIL",
    opt_strip_xpgt: "Eliminar plantillas de página Adobe XPGT",
    opt_linearize_tables: "Linealizar tablas anchas multicolumna",
    opt_normalize_footnotes: "Normalizar anclas de notas al pie para e-ink",
    opt_chapter_page_breaks: "Insertar saltos de página antes de títulos (opcional)",

    // Structure options
    opt_split_chapters: "Dividir capítulos XHTML demasiado grandes",
    opt_chapter_max_kb: "Tamaño Máx. de Capítulo (KB)",
    opt_chapter_max_kb_placeholder: "Predeterminado del dispositivo ({kb} KB)",
    opt_repair_toc: "Reparar enlaces rotos del índice (TOC)",
    opt_sync_toc: "Sincronizar EPUB 2 (toc.ncx) y EPUB 3 (nav.xhtml)",
    opt_normalize_lang: "Normalizar dc:language y xml:lang (BCP-47)",
    opt_default_lang: "Idioma de Respaldo (BCP-47)",
    opt_default_lang_placeholder: "ej. es, en, ja (opcional)",
    opt_zip_stored_media: "Guardar imágenes ya comprimidas sin DEFLATE (MCU)",

    // Text options
    opt_text_enabled: "Activar limpieza de texto segura para todos los idiomas",
    opt_fix_encoding: "Reparar mojibake europeo (seguro para CJK/cirílico/RTL)",
    opt_fix_whitespace: "Normalizar espacios y caracteres de control",
    opt_fix_ligatures: "Corregir ligaduras OCR (ﬁ, ﬂ, ﬃ…)",
    opt_normalize_unicode: "Normalizar Unicode a NFC",
    opt_typography_warning:
      "Transformaciones tipográficas opcionales (desactivadas por defecto para preservar el estilo original):",
    opt_normalize_quotes: "Normalizar comillas (opcional)",
    opt_fix_punctuation: "Normalizar espacios de puntuación (opcional)",

    // Metadata options
    opt_clean_store_meta: "Eliminar metadatos de tiendas y Calibre",
    opt_filename_format: "Formato del Nombre de Salida",
    fmt_author_title: "Autor - Título",
    fmt_title_author: "Título - Autor",
    fmt_title: "Solo título",
    fmt_original: "Nombre de archivo original",
    fmt_custom: "Plantilla personalizada…",
    opt_filename_template: "Plantilla Personalizada",
    opt_filename_template_placeholder: "{series} #{series_index} - {title}",
    opt_template_hint: "Haz clic en un marcador para insertarlo:",
    validation_invalid: "Opciones no válidas: {error}",

    // Dropzone & queue
    section_books: "Cola de Libros",
    dropzone_title: "Arrastra aquí archivos .epub o .kepub.epub",
    dropzone_subtitle: "o haz clic para elegir · Máx. 100 MB por archivo · Procesado localmente en RAM",
    btn_browse: "Elegir Archivos EPUB",
    btn_optimize_all: "Optimizar Todos ({count})",
    btn_download_zip: "Descargar Todos (.zip)",
    btn_clear_all: "Vaciar Cola",
    queue_empty: "Aún no hay libros. Arrastra uno o más EPUB para inspeccionarlos y optimizarlos.",
    queue_summary:
      "{total} {total,libro,libros} · {ready} {ready,listo,listos} · {done} {done,optimizado,optimizados}",
    batch_progress: "Optimizando {current} / {total}…",
    batch_saved: "Ahorrados {saved} ({pct}%)",
    batch_grew: "+{delta} ({pct}%)",
    err_unsupported_ext: "Omitido \"{name}\": solo se admiten archivos .epub y .kepub.epub.",
    err_too_large: "Omitido \"{name}\": supera el límite del navegador de 100 MB ({size}).",
    err_zip_failed: "Error al crear el paquete ZIP: {error}",

    // Book card
    cover_missing: "Sin Portada",
    status_inspecting: "Inspeccionando…",
    status_book_ready: "Listo",
    status_processing: "Optimizando…",
    status_done: "Optimizado",
    status_failed: "Error",
    status_drm: "Bloqueado DRM",
    btn_optimize: "Optimizar",
    btn_reoptimize: "Reoptimizar",
    btn_download: "Descargar .epub",
    btn_download_short: "Descargar",
    btn_remove: "Quitar",

    // View switcher & compact drawer
    view_mode_label: "Modo de vista",
    view_compact: "Compacta",
    view_detailed: "Detallada",
    btn_details: "Detalles",
    btn_hide_details: "Ocultar",
    drawer_diagnostics: "Diagnóstico",
    drawer_metadata: "Metadatos",
    compact_no_details_yet: "Inspeccionando detalles del libro…",
    compact_savings: "-{pct}%",
    compact_grew: "+{pct}%",

    // Diagnostics badges
    badge_oversized: "Capítulo grande ({kb} KB > {limit} KB)",
    badge_fonts: "{count} {count,fuente incrustada,fuentes incrustadas}",
    badge_kepub: ".kepub.epub detectado",
    badge_drm: "Protegido con DRM",
    badge_no_toc: "Sin índice (TOC)",
    diag_summary: "{chapters} cap · máx {maxKb} KB · {images} img · {fonts} fuentes",

    // Metadata edits
    meta_edit_summary: "Editar metadatos (opcional)",
    meta_title: "Título",
    meta_author: "Autor",
    meta_language: "Idioma",
    meta_series: "Serie",
    meta_series_index: "N.º de serie",

    // Report card
    report_heading: "Informe de Optimización",
    report_saved: "Ahorrados {saved} ({pct}%)",
    report_grew: "+{delta} ({pct}%)",
    report_output_name: "Archivo generado",
    report_warnings: "Advertencias",
    report_no_changes: "Archivo reempaquetado limpiamente sin cambios destructivos.",
    stat_images_converted: "Imágenes convertidas",
    stat_images_skipped: "JPEG pequeños conservados",
    stat_images_stripped: "Imágenes eliminadas",
    stat_images_split: "Páginas dobles divididas",
    stat_orphan_images: "Imágenes huérfanas eliminadas",
    stat_inline_svgs: "SVG en línea extraídos",
    stat_fonts_removed: "Fuentes eliminadas",
    stat_css_rules: "Reglas CSS eliminadas",
    stat_css_props: "Propiedades CSS eliminadas",
    stat_css_files: "Hojas CSS vacías eliminadas",
    stat_chapters_split: "Capítulos divididos",
    stat_spans_unwrapped: "Span/div desenvueltos",
    stat_scripts_media: "Scripts/medios eliminados",
    stat_tables_linearized: "Tablas linealizadas",
    stat_footnotes_normalized: "Notas normalizadas",
    stat_toc_status: "Estado del índice (TOC)",
    stat_toc_repaired: "Enlaces del índice reparados",
    stat_metadata_stripped: "Metadatos de tienda eliminados",
    stat_cover_generated: "Portada generada",
    stat_cover_registered: "Portada registrada en OPF",
    stat_text_fixes: "Correcciones de texto (enc/ws/lig/nfc/q/p)",
    stat_zip_stored: "Medios MCU ZIP_STORED",
    yes: "Sí",
    no: "No",

    // Footer
    footer_note: "epubslim · Licencia MIT · WebAssembly 100% del lado del cliente (Pyodide)",
    footer_runtime_note:
      "El entorno Python (Pyodide) se descarga una sola vez desde cdn.jsdelivr.net; tus archivos EPUB permanecen en tu dispositivo.",
  },

  fr: {
    // Header & status
    app_tagline: "Optimiseur EPUB 100 % local pour liseuses e-ink de poche",
    privacy_badge: "100 % Local · Zéro Envoi",
    lang_label: "Langue",
    status_boot_pyodide: "Chargement du runtime Python (Pyodide)…",
    status_boot_packages: "Chargement de lxml, Pillow et cssutils…",
    status_boot_modules: "Chargement des modules epubslim…",
    status_ready: "Prêt · Fonctionne hors ligne dans votre navigateur",
    status_error: "Erreur d'exécution : {error}",

    // Device & presets
    section_config: "Configuration d'Optimisation",
    section_device: "Liseuse E-Ink",
    section_preset: "Préréglage",
    device_specs: "{width}×{height} · chapitres {kb} Ko",
    preset_balanced_label: "Balanced",
    preset_balanced_desc:
      "Profil polyvalent pour romans et essais : JPEG niveaux de gris 8 bits, nettoyage CSS 4,3\", suppression des polices et réparation sûre du texte.",
    preset_text_only_label: "Text-Only",
    preset_text_only_desc:
      "Mode texte léger : supprime les images intérieures (conserve la couverture), découpage à 100 Ko, nettoyage complet CSS/DOM/tableaux.",
    preset_illustrated_novel_label: "Illustrated Novel",
    preset_illustrated_novel_desc:
      "Sélectionne automatiquement PNG indexé 2 bits pour schémas/dessins et JPEG niveaux de gris pour les photos.",
    preset_light_novel_label: "Light Novel / Manga",
    preset_light_novel_desc:
      "Découpe les doubles pages panoramiques dans l'ordre de lecture et préserve les tableaux.",
    preset_custom_label: "Personnalisé",
    preset_custom_desc: "Options personnalisées selon vos réglages manuels.",
    btn_reset_preset: "Réinitialiser le préréglage",

    // Advanced panel
    advanced_summary: "Contrôles avancés",
    group_images: "Images et Couvertures",
    group_css: "CSS et Polices (E-Ink 4,3\")",
    group_dom: "DOM, Tableaux et Notes",
    group_structure: "Structure, Chapitres et Sommaire",
    group_text: "Nettoyage du Texte (Multilingue)",
    group_metadata: "Métadonnées et Nom de Fichier",

    // Image options
    opt_image_mode: "Mode d'image",
    img_mode_grayscale_jpeg: "JPEG Niveaux de Gris 8 bits (par défaut)",
    img_mode_indexed_png_auto: "Auto PNG Indexé 2 bits / JPEG Gris",
    img_mode_dithered_4level: "PNG 4 niveaux Tramé sans Perte",
    img_mode_color_jpeg: "JPEG Baseline Couleur",
    img_mode_strip_all: "Supprimer Toutes les Images (garder couverture)",
    opt_jpeg_quality: "Qualité JPEG",
    opt_contrast_boost: "Renforcer le contraste pour e-ink",
    opt_contrast_factor: "Facteur de Contraste",
    opt_skip_small_jpeg: "Conserver les petits JPEG baseline intacts",
    opt_small_jpeg_kb: "Seuil Petits JPEG (Ko)",
    opt_unwrap_svg: "Extraire les images des conteneurs SVG intégrés",
    opt_remove_orphans: "Supprimer les images orphelines non référencées",
    opt_ln_mode: "Découper les doubles pages Light Novel",
    opt_ln_rotate_left: "Sens de lecture RTL (page de droite d'abord)",
    opt_generate_cover: "Générer une couverture si absente",

    // CSS options
    opt_remove_fonts: "Supprimer les polices intégrées et @font-face",
    opt_strip_font_families: "Supprimer les déclarations font-family orphelines",
    opt_sanitize_css: "Nettoyer le CSS pour écrans 4,3\"",
    opt_remove_unused_css: "Supprimer les sélecteurs CSS inutilisés",
    opt_strip_colors: "Supprimer les couleurs de texte et de fond",
    opt_normalize_alignment: "Normaliser l'alignement du texte",
    opt_remove_layout_hacks: "Supprimer floats, largeurs fixes et hacks de mise en page",
    opt_strip_inline_styles: "Supprimer les attributs style en ligne",
    opt_prune_empty_css: "Supprimer les feuilles de style vides",

    // DOM options
    opt_repair_xhtml: "Réparer le HTML malformé en XHTML UTF-8 strict",
    opt_strip_attrs: "Supprimer les attributs inutiles (garde dir/lang/ruby)",
    opt_unwrap_spans: "Désimbriquer les <span> / <div> redondants",
    opt_clean_kepub: "Nettoyer les balises koboSpan des fichiers .kepub.epub",
    opt_strip_comments: "Supprimer les commentaires HTML",
    opt_minify_xhtml: "Sérialisation XHTML compacte",
    opt_strip_scripts_media: "Supprimer scripts, audio, vidéo et SMIL",
    opt_strip_xpgt: "Supprimer les modèles de page Adobe XPGT",
    opt_linearize_tables: "Linéariser les tableaux larges multicolonnes",
    opt_normalize_footnotes: "Normaliser les ancres de notes pour e-ink",
    opt_chapter_page_breaks: "Insérer un saut de page avant les titres (optionnel)",

    // Structure options
    opt_split_chapters: "Découper les chapitres XHTML trop volumineux",
    opt_chapter_max_kb: "Taille Max. Chapitre (Ko)",
    opt_chapter_max_kb_placeholder: "Défaut appareil ({kb} Ko)",
    opt_repair_toc: "Réparer les liens cassés du sommaire (TOC)",
    opt_sync_toc: "Synchroniser EPUB 2 (toc.ncx) et EPUB 3 (nav.xhtml)",
    opt_normalize_lang: "Normaliser dc:language et xml:lang (BCP-47)",
    opt_default_lang: "Langue de Secours (BCP-47)",
    opt_default_lang_placeholder: "ex. fr, en, ja (optionnel)",
    opt_zip_stored_media: "Stocker les images pré-compressées sans DEFLATE (MCU)",

    // Text options
    opt_text_enabled: "Activer le nettoyage de texte sûr pour toutes les langues",
    opt_fix_encoding: "Réparer le mojibake européen (sûr pour CJK/cyrillique/RTL)",
    opt_fix_whitespace: "Normaliser les espaces et caractères de contrôle",
    opt_fix_ligatures: "Corriger les ligatures OCR (ﬁ, ﬂ, ﬃ…)",
    opt_normalize_unicode: "Normaliser Unicode en NFC",
    opt_typography_warning:
      "Transformations typographiques optionnelles (désactivées par défaut pour préserver le style original) :",
    opt_normalize_quotes: "Normaliser les guillemets (optionnel)",
    opt_fix_punctuation: "Normaliser les espaces de ponctuation (optionnel)",

    // Metadata options
    opt_clean_store_meta: "Supprimer les métadonnées boutique et Calibre",
    opt_filename_format: "Format du Nom de Fichier",
    fmt_author_title: "Auteur - Titre",
    fmt_title_author: "Titre - Auteur",
    fmt_title: "Titre uniquement",
    fmt_original: "Nom de fichier original",
    fmt_custom: "Modèle personnalisé…",
    opt_filename_template: "Modèle Personnalisé",
    opt_filename_template_placeholder: "{series} #{series_index} - {title}",
    opt_template_hint: "Cliquez sur une variable pour l'insérer :",
    validation_invalid: "Options invalides : {error}",

    // Dropzone & queue
    section_books: "File d'attente des livres",
    dropzone_title: "Déposez vos fichiers .epub ou .kepub.epub ici",
    dropzone_subtitle: "ou cliquez pour parcourir · Max 100 Mo par fichier · Traitement local en RAM",
    btn_browse: "Choisir des Fichiers EPUB",
    btn_optimize_all: "Tout Optimiser ({count})",
    btn_download_zip: "Tout Télécharger (.zip)",
    btn_clear_all: "Vider la file",
    queue_empty: "Aucun livre ajouté. Déposez un ou plusieurs EPUB pour les inspecter et les optimiser.",
    queue_summary:
      "{total} {total,livre,livres} · {ready} {ready,prêt,prêts} · {done} {done,optimisé,optimisés}",
    batch_progress: "Optimisation {current} / {total}…",
    batch_saved: "Économisé {saved} ({pct} %)",
    batch_grew: "+{delta} ({pct} %)",
    err_unsupported_ext: "Ignoré « {name} » : seuls les fichiers .epub et .kepub.epub sont pris en charge.",
    err_too_large: "Ignoré « {name} » : dépasse la limite du navigateur de 100 Mo ({size}).",
    err_zip_failed: "Échec de la création de l'archive ZIP : {error}",

    // Book card
    cover_missing: "Sans Couverture",
    status_inspecting: "Inspection…",
    status_book_ready: "Prêt",
    status_processing: "Optimisation…",
    status_done: "Optimisé",
    status_failed: "Échec",
    status_drm: "Bloqué DRM",
    btn_optimize: "Optimiser",
    btn_reoptimize: "Réoptimiser",
    btn_download: "Télécharger .epub",
    btn_download_short: "Télécharger",
    btn_remove: "Retirer",

    // View switcher & compact drawer
    view_mode_label: "Mode d'affichage",
    view_compact: "Compact",
    view_detailed: "Détaillé",
    btn_details: "Détails",
    btn_hide_details: "Masquer",
    drawer_diagnostics: "Diagnostics",
    drawer_metadata: "Métadonnées",
    compact_no_details_yet: "Inspection des détails du livre…",
    compact_savings: "-{pct} %",
    compact_grew: "+{pct} %",

    // Diagnostics badges
    badge_oversized: "Chapitre volumineux ({kb} Ko > {limit} Ko)",
    badge_fonts: "{count} {count,police intégrée,polices intégrées}",
    badge_kepub: ".kepub.epub détecté",
    badge_drm: "Protégé par DRM",
    badge_no_toc: "Sommaire absent",
    diag_summary: "{chapters} chap · max {maxKb} Ko · {images} img · {fonts} polices",

    // Metadata edits
    meta_edit_summary: "Modifier les métadonnées (optionnel)",
    meta_title: "Titre",
    meta_author: "Auteur",
    meta_language: "Langue",
    meta_series: "Série",
    meta_series_index: "N° Série",

    // Report card
    report_heading: "Rapport d'Optimisation",
    report_saved: "Économisé {saved} ({pct} %)",
    report_grew: "+{delta} ({pct} %)",
    report_output_name: "Fichier généré",
    report_warnings: "Avertissements",
    report_no_changes: "Archive reconditionnée proprement sans modification destructive.",
    stat_images_converted: "Images converties",
    stat_images_skipped: "Petits JPEG conservés",
    stat_images_stripped: "Images supprimées",
    stat_images_split: "Doubles pages découpées",
    stat_orphan_images: "Images orphelines supprimées",
    stat_inline_svgs: "SVG en ligne extraits",
    stat_fonts_removed: "Polices supprimées",
    stat_css_rules: "Règles CSS supprimées",
    stat_css_props: "Propriétés CSS supprimées",
    stat_css_files: "Feuilles CSS vides supprimées",
    stat_chapters_split: "Chapitres découpés",
    stat_spans_unwrapped: "Span/div désimbriqués",
    stat_scripts_media: "Scripts/médias supprimés",
    stat_tables_linearized: "Tableaux linéarisés",
    stat_footnotes_normalized: "Notes normalisées",
    stat_toc_status: "État du sommaire (TOC)",
    stat_toc_repaired: "Liens du sommaire réparés",
    stat_metadata_stripped: "Métadonnées boutique supprimées",
    stat_cover_generated: "Couverture générée",
    stat_cover_registered: "Couverture enregistrée dans l'OPF",
    stat_text_fixes: "Corrections de texte (enc/ws/lig/nfc/q/p)",
    stat_zip_stored: "Médias MCU ZIP_STORED",
    yes: "Oui",
    no: "Non",

    // Footer
    footer_note: "epubslim · Licence MIT · WebAssembly 100 % côté client (Pyodide)",
    footer_runtime_note:
      "Le runtime Python (Pyodide) est téléchargé une seule fois depuis cdn.jsdelivr.net ; vos fichiers EPUB restent sur votre appareil.",
  },

  de: {
    // Header & status
    app_tagline: "100 % lokaler EPUB-Optimierer für kompakte E-Ink-Reader",
    privacy_badge: "100 % Lokal · Kein Upload",
    lang_label: "Sprache",
    status_boot_pyodide: "Python-Laufzeit wird geladen (Pyodide)…",
    status_boot_packages: "lxml, Pillow & cssutils werden geladen…",
    status_boot_modules: "epubslim-Module werden geladen…",
    status_ready: "Bereit · Läuft offline im Browser",
    status_error: "Laufzeitfehler: {error}",

    // Device & presets
    section_config: "Optimierungseinstellungen",
    section_device: "Ziel-E-Ink-Gerät",
    section_preset: "Vorlage",
    device_specs: "{width}×{height} · {kb}-KB-Kapitel",
    preset_balanced_label: "Balanced",
    preset_balanced_desc:
      "Allround-Profil für Romane & Sachbücher: 8-Bit-Graustufen-JPEG, 4,3\"-CSS-Bereinigung, Entfernung eingebetteter Schriften und sichere Textkorrektur.",
    preset_text_only_label: "Text-Only",
    preset_text_only_desc:
      "Schlanker Textmodus: entfernt Innenbilder (behält Cover), 100-KB-Kapiteltrennung, vollständige CSS/DOM/Tabellen-Bereinigung.",
    preset_illustrated_novel_label: "Illustrated Novel",
    preset_illustrated_novel_desc:
      "Wählt automatisch 2-Bit-PNG für Zeichnungen/Diagramme und Graustufen-JPEG für Fotos.",
    preset_light_novel_label: "Light Novel / Manga",
    preset_light_novel_desc:
      "Teilt Doppelseiten im Querformat in Lesereihenfolge und behält Tabellen bei.",
    preset_custom_label: "Benutzerdefiniert",
    preset_custom_desc: "Benutzerdefinierte Optionen basierend auf deinen manuellen Anpassungen.",
    btn_reset_preset: "Auf Vorlage zurücksetzen",

    // Advanced panel
    advanced_summary: "Erweiterte Einstellungen",
    group_images: "Bilder & Cover",
    group_css: "CSS & Schriften (4,3\" E-Ink)",
    group_dom: "DOM, Tabellen & Fußnoten",
    group_structure: "Struktur, Kapitel & Inhaltsverzeichnis",
    group_text: "Textbereinigung (Mehrsprachig)",
    group_metadata: "Metadaten & Dateiname",

    // Image options
    opt_image_mode: "Bildmodus",
    img_mode_grayscale_jpeg: "8-Bit-Graustufen-JPEG (Standard)",
    img_mode_indexed_png_auto: "Auto 2-Bit-PNG indiziert / Graustufen-JPEG",
    img_mode_dithered_4level: "Verlustfreies 4-Stufen-Dithering-PNG",
    img_mode_color_jpeg: "Farb-Baseline-JPEG",
    img_mode_strip_all: "Alle Bilder entfernen (Cover behalten)",
    opt_jpeg_quality: "JPEG-Qualität",
    opt_contrast_boost: "Kontrast für E-Ink erhöhen",
    opt_contrast_factor: "Kontrastfaktor",
    opt_skip_small_jpeg: "Kleine Baseline-JPEGs unverändert lassen",
    opt_small_jpeg_kb: "Schwellenwert kleine JPEGs (KB)",
    opt_unwrap_svg: "Bilder aus Inline-SVG-Wrappern extrahieren",
    opt_remove_orphans: "Verwaiste, nicht referenzierte Bilder entfernen",
    opt_ln_mode: "Light-Novel-Doppelseiten teilen",
    opt_ln_rotate_left: "RTL-Leserichtung (rechte Seite zuerst)",
    opt_generate_cover: "Fehlendes Cover erzeugen",

    // CSS options
    opt_remove_fonts: "Eingebettete Schriften & @font-face entfernen",
    opt_strip_font_families: "Verwaiste font-family-Angaben entfernen",
    opt_sanitize_css: "CSS für 4,3\"-Displays bereinigen",
    opt_remove_unused_css: "Ungenutzte CSS-Selektoren entfernen",
    opt_strip_colors: "Text- & Hintergrundfarben entfernen",
    opt_normalize_alignment: "Textausrichtung normalisieren",
    opt_remove_layout_hacks: "Floats, feste Breiten & Layout-Hacks entfernen",
    opt_strip_inline_styles: "Inline-style-Attribute entfernen",
    opt_prune_empty_css: "Leere Stylesheets entfernen",

    // DOM options
    opt_repair_xhtml: "Fehlerhaftes HTML zu striktem UTF-8-XHTML reparieren",
    opt_strip_attrs: "Unnötige Attribute entfernen (behält dir/lang/ruby)",
    opt_unwrap_spans: "Redundante <span> / <div> auflösen",
    opt_clean_kepub: "koboSpan-Wrapper aus .kepub.epub-Dateien bereinigen",
    opt_strip_comments: "HTML-Kommentare entfernen",
    opt_minify_xhtml: "Kompakte XHTML-Serialisierung",
    opt_strip_scripts_media: "Skripte, Audio, Video & SMIL entfernen",
    opt_strip_xpgt: "Adobe-XPGT-Seitenvorlagen entfernen",
    opt_linearize_tables: "Breite mehrspaltige Tabellen linearisieren",
    opt_normalize_footnotes: "Fußnoten-Anker für E-Ink normalisieren",
    opt_chapter_page_breaks: "Seitenumbruch vor Überschriften einfügen (optional)",

    // Structure options
    opt_split_chapters: "Übergroße XHTML-Kapitel aufteilen",
    opt_chapter_max_kb: "Max. Kapitelgröße (KB)",
    opt_chapter_max_kb_placeholder: "Gerätestandard ({kb} KB)",
    opt_repair_toc: "Defekte TOC-Links reparieren",
    opt_sync_toc: "EPUB 2 (toc.ncx) & EPUB 3 (nav.xhtml) synchronisieren",
    opt_normalize_lang: "dc:language & xml:lang normalisieren (BCP-47)",
    opt_default_lang: "Fallback-Sprache (BCP-47)",
    opt_default_lang_placeholder: "z. B. de, en, ja (optional)",
    opt_zip_stored_media: "Vorkomprimierte Bilder ohne DEFLATE speichern (MCU)",

    // Text options
    opt_text_enabled: "Sichere mehrsprachige Textbereinigung aktivieren",
    opt_fix_encoding: "Europäisches Mojibake reparieren (sicher für CJK/Kyrillisch/RTL)",
    opt_fix_whitespace: "Leerzeichen & Steuerzeichen normalisieren",
    opt_fix_ligatures: "OCR-Ligaturen korrigieren (ﬁ, ﬂ, ﬃ…)",
    opt_normalize_unicode: "Unicode nach NFC normalisieren",
    opt_typography_warning:
      "Optionale Typografie-Anpassungen (standardmäßig AUS, um den Originalstil zu bewahren):",
    opt_normalize_quotes: "Anführungszeichen normalisieren (optional)",
    opt_fix_punctuation: "Satzzeichen-Abstände normalisieren (optional)",

    // Metadata options
    opt_clean_store_meta: "Store- & Calibre-Metadaten entfernen",
    opt_filename_format: "Ausgabe-Dateinamenformat",
    fmt_author_title: "Autor - Titel",
    fmt_title_author: "Titel - Autor",
    fmt_title: "Nur Titel",
    fmt_original: "Original-Dateiname",
    fmt_custom: "Eigene Vorlage…",
    opt_filename_template: "Eigene Vorlage",
    opt_filename_template_placeholder: "{series} #{series_index} - {title}",
    opt_template_hint: "Platzhalter zum Einfügen anklicken:",
    validation_invalid: "Ungültige Optionen: {error}",

    // Dropzone & queue
    section_books: "Bücher-Warteschlange",
    dropzone_title: ".epub- oder .kepub.epub-Dateien hier ablegen",
    dropzone_subtitle: "oder zum Auswählen klicken · Max. 100 MB pro Datei · Lokal im RAM verarbeitet",
    btn_browse: "EPUB-Dateien auswählen",
    btn_optimize_all: "Alle optimieren ({count})",
    btn_download_zip: "Alle herunterladen (.zip)",
    btn_clear_all: "Liste leeren",
    queue_empty: "Noch keine Bücher hinzugefügt. Ziehe eine oder mehrere EPUB-Dateien hierher.",
    queue_summary: "{total} {total,Buch,Bücher} · {ready} bereit · {done} optimiert",
    batch_progress: "Optimiere {current} / {total}…",
    batch_saved: "{saved} gespart ({pct}%)",
    batch_grew: "+{delta} ({pct}%)",
    err_unsupported_ext: "„{name}“ übersprungen: Nur .epub- und .kepub.epub-Dateien werden unterstützt.",
    err_too_large: "„{name}“ übersprungen: Überschreitet das Browser-Limit von 100 MB ({size}).",
    err_zip_failed: "ZIP-Archiv konnte nicht erstellt werden: {error}",

    // Book card
    cover_missing: "Kein Cover",
    status_inspecting: "Prüfe…",
    status_book_ready: "Bereit",
    status_processing: "Optimiere…",
    status_done: "Optimiert",
    status_failed: "Fehlgeschlagen",
    status_drm: "DRM-gesperrt",
    btn_optimize: "Optimieren",
    btn_reoptimize: "Neu optimieren",
    btn_download: ".epub herunterladen",
    btn_download_short: "Herunterladen",
    btn_remove: "Entfernen",

    // View switcher & compact drawer
    view_mode_label: "Ansichtsmodus",
    view_compact: "Kompakt",
    view_detailed: "Detailliert",
    btn_details: "Details",
    btn_hide_details: "Ausblenden",
    drawer_diagnostics: "Diagnose",
    drawer_metadata: "Metadaten",
    compact_no_details_yet: "Buchdetails werden geprüft…",
    compact_savings: "-{pct}%",
    compact_grew: "+{pct}%",

    // Diagnostics badges
    badge_oversized: "Übergroßes Kapitel ({kb} KB > {limit} KB)",
    badge_fonts: "{count} eingebettete {count,Schriftart,Schriftarten}",
    badge_kepub: ".kepub.epub erkannt",
    badge_drm: "DRM-geschützt",
    badge_no_toc: "Kein Inhaltsverzeichnis",
    diag_summary: "{chapters} Kap. · max. {maxKb} KB · {images} Bilder · {fonts} Schriften",

    // Metadata edits
    meta_edit_summary: "Metadaten bearbeiten (optional)",
    meta_title: "Titel",
    meta_author: "Autor",
    meta_language: "Sprache",
    meta_series: "Reihe",
    meta_series_index: "Reihe #",

    // Report card
    report_heading: "Optimierungsbericht",
    report_saved: "{saved} gespart ({pct}%)",
    report_grew: "+{delta} ({pct}%)",
    report_output_name: "Ausgabedatei",
    report_warnings: "Warnungen",
    report_no_changes: "Archiv sauber neu gepackt, keine destruktiven Änderungen nötig.",
    stat_images_converted: "Bilder konvertiert",
    stat_images_skipped: "Kleine JPEGs behalten",
    stat_images_stripped: "Bilder entfernt",
    stat_images_split: "Doppelseiten geteilt",
    stat_orphan_images: "Verwaiste Bilder entfernt",
    stat_inline_svgs: "Inline-SVGs extrahiert",
    stat_fonts_removed: "Schriften entfernt",
    stat_css_rules: "CSS-Regeln entfernt",
    stat_css_props: "CSS-Eigenschaften entfernt",
    stat_css_files: "Leere CSS-Dateien entfernt",
    stat_chapters_split: "Kapitel geteilt",
    stat_spans_unwrapped: "Spans/Divs aufgelöst",
    stat_scripts_media: "Skripte/Medien entfernt",
    stat_tables_linearized: "Tabellen linearisiert",
    stat_footnotes_normalized: "Fußnoten normalisiert",
    stat_toc_status: "TOC-Status",
    stat_toc_repaired: "TOC-Links repariert",
    stat_metadata_stripped: "Store-Metadaten entfernt",
    stat_cover_generated: "Fehlendes Cover erzeugt",
    stat_cover_registered: "Cover in OPF registriert",
    stat_text_fixes: "Textkorrekturen (enc/ws/lig/nfc/q/p)",
    stat_zip_stored: "MCU-Medien (ZIP_STORED)",
    yes: "Ja",
    no: "Nein",

    // Footer
    footer_note: "epubslim · MIT-Lizenz · Reines clientseitiges WebAssembly (Pyodide)",
    footer_runtime_note:
      "Die Python-Laufzeit (Pyodide) wird einmalig von cdn.jsdelivr.net geladen; deine EPUB-Dateien bleiben lokal auf deinem Gerät.",
  },
};

export function translate(lang, key, params = {}) {
  const dict = MESSAGES[lang] || MESSAGES[DEFAULT_LANG];
  const fallback = MESSAGES[DEFAULT_LANG];
  let template = dict[key] ?? fallback[key] ?? key;

  // Lightweight plural helper: "{var,singular,plural}"
  template = template.replace(/\{(\w+),([^,}]+),([^}]+)\}/g, (_, name, singular, plural) => {
    const count = Number(params[name] ?? 0);
    return count === 1 ? singular : plural;
  });

  return template.replace(/\{(\w+)\}/g, (_, name) =>
    params[name] !== undefined && params[name] !== null ? String(params[name]) : ""
  );
}
