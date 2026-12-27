"""Single-threaded, Pyodide-safe EPUB inspection and optimization pipeline.

Executes canonical pre-flight validation, safe extraction, extract-before-strip OPF
metadata handling, script/media/XPGT pruning, XXE-safe XHTML repair & DOM cleanup
(including wide-table linearization and footnote anchor hoisting), multilingual text
cleanup, 4.3-inch CSS & font sanitization, and atomic repackaging.
"""

from __future__ import annotations

import base64
import posixpath
import tempfile
import urllib.parse
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path

from lxml import etree

from epubslim.core.contracts import (
    BookDiagnostics,
    BookMetadata,
    ContractValidationError,
    ErrorCode,
    InspectionResult,
    OptimizationReport,
    OptimizationStats,
    ProcessingOptions,
    ProgressEvent,
)
from epubslim.core.css_cleaner import (
    collect_declared_font_families,
    collect_document_usage,
    prune_opf_fonts,
    prune_opf_stylesheets,
    prune_xhtml_stylesheet_links,
    sanitize_inline_styles,
    sanitize_stylesheet,
)
from epubslim.core.dom_cleaner import (
    SCRIPT_MEDIA_EXTS,
    clean_dom,
    collect_css_classes,
    collect_referenced_ids,
    prune_opf_scripts_and_media,
    unwrap_empty_spans,
)
from epubslim.core.metadata import (
    apply_metadata_edits,
    extract_metadata,
    format_output_filename,
    merge_metadata_snapshot,
    normalize_opf_language,
    parse_opf,
    serialize_opf,
    strip_store_metadata,
)
from epubslim.core.planner import validate_processing_options
from epubslim.core.tables_footnotes import linearize_tables, normalize_footnotes
from epubslim.core.text_cleaner import clean_xhtml_text, propagate_xhtml_language
from epubslim.core.xhtml import parse_xhtml, serialize_xhtml
from epubslim.engine.container import (
    DEFAULT_MAX_ENTRIES,
    DEFAULT_MAX_UNCOMPRESSED_BYTES,
    FONT_EXTS,
    RASTER_MEDIA_EXTS,
    ContainerError,
    check_drm,
    is_kepub_filename,
    is_supported_epub_filename,
    locate_opf_path,
    locate_opf_path_in_zip,
    repackage_epub_atomic,
    safe_extract_epub,
    validate_archive_member_path,
    validate_archive_safety,
)

_MAX_COVER_PREVIEW_BYTES: int = 5 * 1024 * 1024  # 5 MiB guard for cover base64 preview
_MAX_KEPUB_SCAN_CHAPTERS: int = 3
_MAX_KEPUB_SCAN_BYTES: int = 256 * 1024
_XHTML_EXTS: frozenset[str] = frozenset({".xhtml", ".html", ".htm"})


def _safe_xml_parser(*, recover: bool = True) -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        recover=recover,
    )


def _prune_extracted_script_media_xpgt(
    work_dir: Path,
    opf_rel: str,
    opf_root: etree._Element,
    *,
    strip_scripts_and_media: bool,
    strip_adobe_xpgt: bool,
) -> int:
    prune_res = prune_opf_scripts_and_media(
        opf_root,
        strip_scripts_and_media=strip_scripts_and_media,
        strip_adobe_xpgt=strip_adobe_xpgt,
    )
    removed_files: set[Path] = set()
    for href in prune_res.removed_hrefs:
        rel_posix = _resolve_opf_relative(opf_rel, href)
        try:
            target = validate_archive_member_path(rel_posix, work_dir)
        except ContainerError:
            continue
        if target.is_file():
            target.unlink()
            removed_files.add(target)

    extra_removed = 0
    for file_path in sorted(work_dir.rglob("*")):
        if not file_path.is_file() or file_path in removed_files:
            continue
        ext = file_path.suffix.lower()
        if (strip_adobe_xpgt and ext == ".xpgt") or (
            strip_scripts_and_media and ext in SCRIPT_MEDIA_EXTS
        ):
            file_path.unlink()
            extra_removed += 1

    return prune_res.removed_count + extra_removed


def _prune_encryption_xml_fonts(work_dir: Path, removed_arc_paths: set[str]) -> None:
    default_enc = work_dir / "META-INF" / "encryption.xml"
    if default_enc.is_file():
        enc_path: Path | None = default_enc
    else:
        enc_path = next(
            (
                file_path
                for file_path in sorted(work_dir.rglob("*"))
                if file_path.is_file()
                and file_path.relative_to(work_dir).as_posix().lower() == "meta-inf/encryption.xml"
            ),
            None,
        )
    if enc_path is None:
        return

    try:
        root = etree.fromstring(enc_path.read_bytes(), parser=_safe_xml_parser(recover=True))
    except (etree.XMLSyntaxError, OSError):
        return
    if root is None:
        return

    normalized_removed = {posixpath.normpath(p).lower() for p in removed_arc_paths}
    changed = False

    for enc_node in list(root):
        if _local_name(enc_node.tag) != "EncryptedData":
            continue
        cipher_refs = [el for el in enc_node.iter() if _local_name(el.tag) == "CipherReference"]
        if not cipher_refs:
            continue
        all_removed_fonts = True
        for ref in cipher_refs:
            uri = urllib.parse.unquote((ref.get("URI") or "").strip())
            norm_uri = posixpath.normpath(uri).lower() if uri else ""
            _, ext = posixpath.splitext(norm_uri)
            if norm_uri not in normalized_removed and ext not in FONT_EXTS:
                all_removed_fonts = False
                break
        if all_removed_fonts:
            root.remove(enc_node)
            changed = True

    if not changed:
        return

    remaining = [el for el in root.iter() if _local_name(el.tag) == "EncryptedData"]
    if not remaining:
        enc_path.unlink(missing_ok=True)
    else:
        enc_bytes: bytes = etree.tostring(
            root,
            encoding="utf-8",
            xml_declaration=True,
            method="xml",
            pretty_print=False,
        )
        enc_path.write_bytes(enc_bytes)


def _prune_extracted_fonts(
    work_dir: Path,
    opf_rel: str,
    opf_root: etree._Element,
) -> int:
    prune_res = prune_opf_fonts(opf_root)
    removed_files: set[Path] = set()
    removed_arc_paths: set[str] = set()

    for href in prune_res.removed_hrefs:
        rel_posix = _resolve_opf_relative(opf_rel, href)
        removed_arc_paths.add(rel_posix)
        try:
            target = validate_archive_member_path(rel_posix, work_dir)
        except ContainerError:
            continue
        if target.is_file():
            target.unlink()
            removed_files.add(target)

    extra_removed = 0
    for file_path in sorted(work_dir.rglob("*")):
        if not file_path.is_file() or file_path in removed_files:
            continue
        if file_path.suffix.lower() in FONT_EXTS:
            removed_arc_paths.add(file_path.relative_to(work_dir).as_posix())
            file_path.unlink()
            extra_removed += 1

    if removed_arc_paths or prune_res.removed_count > 0:
        _prune_encryption_xml_fonts(work_dir, removed_arc_paths)

    return prune_res.removed_count + extra_removed


def _collect_spine_paths(opf_rel: str, opf_root: etree._Element) -> set[str]:
    manifest_by_id: dict[str, str] = {}
    for el in opf_root.iter():
        if _local_name(el.tag) != "item":
            continue
        item_id = (el.get("id") or "").strip()
        href = (el.get("href") or "").strip()
        if item_id and href:
            manifest_by_id[item_id] = _resolve_opf_relative(opf_rel, href)

    spine_paths: set[str] = set()
    for el in opf_root.iter():
        if _local_name(el.tag) != "itemref":
            continue
        idref = (el.get("idref") or "").strip()
        if idref in manifest_by_id:
            spine_paths.add(manifest_by_id[idref])
    return spine_paths


def _process_xhtml_documents(
    work_dir: Path,
    opf_rel: str,
    opf_root: etree._Element,
    opts: ProcessingOptions,
    stats: OptimizationStats,
    warnings: list[str],
    *,
    normalized_language: str | None = None,
    progress_callback: Callable[[ProgressEvent], None] | None = None,
) -> None:
    spine_paths = _collect_spine_paths(opf_rel, opf_root)
    xhtml_entries: list[tuple[str, Path, bool, bool]] = []
    seen_paths: set[str] = set()
    css_entries: list[tuple[str, str, Path]] = []
    seen_css_paths: set[str] = set()
    css_texts: list[str] = []
    ncx_docs: list[etree._Element] = []

    for el in opf_root.iter():
        if _local_name(el.tag) != "item":
            continue
        href = (el.get("href") or "").strip()
        if not href:
            continue
        media_type = (el.get("media-type") or "").strip().lower()
        props = set((el.get("properties") or "").split())
        rel_posix = _resolve_opf_relative(opf_rel, href)
        try:
            target = validate_archive_member_path(rel_posix, work_dir)
        except ContainerError:
            continue
        if not target.is_file():
            continue

        _, ext = posixpath.splitext(rel_posix.lower())
        if media_type == "application/xhtml+xml" or ext in _XHTML_EXTS:
            if rel_posix not in seen_paths:
                seen_paths.add(rel_posix)
                xhtml_entries.append((rel_posix, target, "nav" in props, rel_posix in spine_paths))
        elif media_type == "text/css" or ext == ".css":
            if rel_posix not in seen_css_paths:
                seen_css_paths.add(rel_posix)
                css_entries.append((href, rel_posix, target))
                css_texts.append(target.read_text(encoding="utf-8", errors="replace"))
        elif media_type == "application/x-dtbncx+xml" or ext == ".ncx":
            try:
                ncx_root = etree.fromstring(
                    target.read_bytes(),
                    parser=_safe_xml_parser(recover=True),
                )
                if ncx_root is not None:
                    ncx_docs.append(ncx_root)
            except etree.XMLSyntaxError:
                pass

    used_css_classes = collect_css_classes(css_texts)

    parsed_docs: list[tuple[str, Path, bool, bool, etree._Element]] = []
    for rel_posix, target, is_nav, is_spine in xhtml_entries:
        try:
            doc = parse_xhtml(target.read_bytes(), repair=opts.dom.repair_xhtml)
        except ValueError as exc:
            warnings.append(f"Skipped XHTML cleanup for {rel_posix}: {exc}")
            continue
        parsed_docs.append((rel_posix, target, is_nav, is_spine, doc))

    referenced_ids = collect_referenced_ids([doc for _, _, _, _, doc in parsed_docs] + ncx_docs)

    # Step 6: Repair XHTML, clean DOM, linearize tables, hoist footnotes & xml:lang (25-40%).
    _emit_progress(progress_callback, "clean_dom", 40, "Repairing XHTML and cleaning DOM")
    for _, _, is_nav, is_spine, doc in parsed_docs:
        dom_res = clean_dom(
            doc,
            opts.dom,
            referenced_ids=referenced_ids,
            used_css_classes=used_css_classes,
            is_nav=is_nav,
        )
        stats.spans_unwrapped += dom_res.spans_unwrapped
        stats.scripts_media_removed += dom_res.scripts_media_removed
        if not is_nav:
            if opts.dom.linearize_tables:
                tbl_res = linearize_tables(doc)
                stats.tables_linearized += tbl_res.tables_linearized + tbl_res.tables_unwrapped
            if opts.dom.normalize_footnotes:
                fn_res = normalize_footnotes(doc, referenced_ids=referenced_ids)
                stats.footnotes_normalized += fn_res.footnotes_normalized
        if opts.structure.normalize_language and is_spine and normalized_language:
            propagate_xhtml_language(doc, normalized_language)

    # Step 7: Multilingual text cleanup (40-50%).
    _emit_progress(
        progress_callback, "text_cleanup", 50, "Cleaning text and multilingual typography"
    )
    if opts.text.enabled:
        for _, _, _, _, doc in parsed_docs:
            text_delta = clean_xhtml_text(doc, opts.text)
            stats.text_fixes.encoding_fixes += text_delta.encoding_fixes
            stats.text_fixes.whitespace_fixes += text_delta.whitespace_fixes
            stats.text_fixes.ligature_fixes += text_delta.ligature_fixes
            stats.text_fixes.punctuation_fixes += text_delta.punctuation_fixes
            stats.text_fixes.quote_fixes += text_delta.quote_fixes
            stats.text_fixes.unicode_normalizations += text_delta.unicode_normalizations

    # Step 9: Remove embedded fonts & sanitize CSS / inline styles (70-80%).
    _emit_progress(
        progress_callback, "sanitize_css", 75, "Removing embedded fonts and sanitizing CSS"
    )
    if opts.css.remove_embedded_fonts:
        stats.fonts_removed += _prune_extracted_fonts(work_dir, opf_rel, opf_root)

    usage = collect_document_usage([doc for _, _, _, _, doc in parsed_docs])
    empty_opf_hrefs: list[str] = []
    removed_css_paths: set[str] = set()

    external_css_loaded: list[tuple[str, str, Path, str]] = [
        (raw_href, rel_posix, css_target, css_target.read_text(encoding="utf-8", errors="replace"))
        for raw_href, rel_posix, css_target in css_entries
    ]
    shared_font_families: frozenset[str] = (
        frozenset()
        if opts.css.remove_embedded_fonts
        else collect_declared_font_families([text for _, _, _, text in external_css_loaded])
    )

    for raw_href, rel_posix, css_target, raw_css in external_css_loaded:
        css_res = sanitize_stylesheet(
            raw_css,
            opts.css,
            usage=usage,
            declared_font_families=shared_font_families,
        )
        stats.css_rules_pruned += css_res.rules_pruned
        stats.css_properties_pruned += css_res.properties_pruned
        if css_res.is_empty and opts.css.prune_empty_stylesheets:
            css_target.unlink(missing_ok=True)
            empty_opf_hrefs.append(raw_href)
            removed_css_paths.add(rel_posix)
            stats.css_files_pruned += 1
        else:
            css_target.write_bytes(css_res.css_text.encode("utf-8"))

    if empty_opf_hrefs:
        prune_opf_stylesheets(opf_root, empty_opf_hrefs)

    for rel_posix, target, _, _, doc in parsed_docs:
        if removed_css_paths:
            prune_xhtml_stylesheet_links(doc, rel_posix, removed_css_paths)
        inline_res = sanitize_inline_styles(
            doc,
            opts.css,
            usage=usage,
            declared_font_families=shared_font_families,
        )
        stats.css_properties_pruned += inline_res.properties_pruned
        stats.css_rules_pruned += inline_res.rules_pruned
        if inline_res.attrs_removed > 0 and opts.dom.unwrap_redundant_spans:
            stats.spans_unwrapped += unwrap_empty_spans(doc)
        target.write_bytes(serialize_xhtml(doc, minify=opts.dom.minify_xhtml))


def _local_name(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _resolve_opf_relative(opf_path: str, href: str) -> str:
    unquoted = urllib.parse.unquote(href).strip()
    opf_dir = posixpath.dirname(opf_path)
    joined = posixpath.join(opf_dir, unquoted) if opf_dir else unquoted
    return posixpath.normpath(joined)


def _emit_progress(
    callback: Callable[[ProgressEvent], None] | None,
    step_id: str,
    percent: int,
    message: str,
) -> None:
    if callback is not None:
        callback(ProgressEvent(step_id=step_id, percent=percent, message=message))


def _compute_diagnostics_and_kepub(
    zf: zipfile.ZipFile,
    opf_path: str,
    opf_root: etree._Element,
) -> tuple[BookDiagnostics, bool]:
    info_by_name = {info.filename: info for info in zf.infolist()}

    manifest_items: dict[str, tuple[str, str, set[str]]] = {}
    for el in opf_root.iter():
        if _local_name(el.tag) != "item":
            continue
        item_id = (el.get("id") or "").strip()
        href = (el.get("href") or "").strip()
        media_type = (el.get("media-type") or "").strip().lower()
        props = set((el.get("properties") or "").split())
        if item_id and href:
            manifest_items[item_id] = (_resolve_opf_relative(opf_path, href), media_type, props)

    spine_paths: list[str] = []
    for el in opf_root.iter():
        if _local_name(el.tag) != "itemref":
            continue
        idref = (el.get("idref") or "").strip()
        if idref in manifest_items:
            spine_paths.append(manifest_items[idref][0])

    max_chapter_bytes = 0
    for ch_path in spine_paths:
        info = info_by_name.get(ch_path)
        if info is not None and info.file_size > max_chapter_bytes:
            max_chapter_bytes = info.file_size

    image_count = 0
    font_count = 0
    has_toc_ncx = False
    has_nav_xhtml = False

    for resolved_path, media_type, props in manifest_items.values():
        _, ext = posixpath.splitext(resolved_path.lower())
        if media_type.startswith("image/") or ext in RASTER_MEDIA_EXTS:
            image_count += 1
        if (
            media_type.startswith("font/")
            or "font" in media_type
            or ext in FONT_EXTS
            or media_type in {"application/vnd.ms-opentype", "application/font-woff"}
        ):
            font_count += 1
        if media_type == "application/x-dtbncx+xml" and resolved_path in info_by_name:
            has_toc_ncx = True
        if "nav" in props and resolved_path in info_by_name:
            has_nav_xhtml = True

    kepub_detected = False
    for el in opf_root.iter():
        if _local_name(el.tag) == "meta":
            name = (el.get("name") or "").lower()
            prop = (el.get("property") or "").lower()
            if name.startswith("kobo:") or prop.startswith("kobo:"):
                kepub_detected = True
                break

    if not kepub_detected:
        for ch_path in spine_paths[:_MAX_KEPUB_SCAN_CHAPTERS]:
            info = info_by_name.get(ch_path)
            if info is None or info.file_size > _MAX_KEPUB_SCAN_BYTES:
                continue
            try:
                raw = zf.read(ch_path)
            except (zipfile.BadZipFile, zlib.error, KeyError):
                continue
            if b"koboSpan" in raw:
                kepub_detected = True
                break

    diagnostics = BookDiagnostics(
        chapter_count=len(spine_paths),
        max_chapter_kb=round(max_chapter_bytes / 1024.0, 2),
        image_count=image_count,
        font_count=font_count,
        has_toc_ncx=has_toc_ncx,
        has_nav_xhtml=has_nav_xhtml,
    )
    return diagnostics, kepub_detected


def inspect_epub(
    input_path: str | Path,
    *,
    filename: str | None = None,
    include_cover_b64: bool = False,
    max_uncompressed_bytes: int = DEFAULT_MAX_UNCOMPRESSED_BYTES,
    max_entries: int = DEFAULT_MAX_ENTRIES,
) -> InspectionResult:
    """Inspect an EPUB archive read-only and return structured metadata and diagnostics."""
    path = Path(input_path)
    display_name = filename if filename is not None else path.name

    try:
        file_size = path.stat().st_size
    except OSError as exc:
        return InspectionResult(
            filename=display_name,
            file_size=0,
            is_kepub=is_kepub_filename(display_name),
            error_code=ErrorCode.IO_ERROR,
            error_message=f"Unable to access input file: {exc}",
        )

    is_kepub = is_kepub_filename(display_name)
    if not is_supported_epub_filename(display_name):
        return InspectionResult(
            filename=display_name,
            file_size=file_size,
            is_kepub=is_kepub,
            error_code=ErrorCode.UNSUPPORTED_FORMAT,
            error_message="Unsupported file format (expected .epub or .kepub.epub)",
        )

    try:
        with zipfile.ZipFile(path, "r") as zf:
            validate_archive_safety(
                zf,
                Path("epubslim-inspect-sandbox"),
                max_uncompressed_bytes=max_uncompressed_bytes,
                max_entries=max_entries,
            )
            has_drm = check_drm(zf)
            opf_path = locate_opf_path_in_zip(zf)
            opf_bytes = zf.read(opf_path)
            opf_root = parse_opf(opf_bytes)
            metadata = extract_metadata(opf_root)
            diagnostics, kepub_content = _compute_diagnostics_and_kepub(zf, opf_path, opf_root)
            is_kepub = is_kepub or kepub_content

            if include_cover_b64 and not has_drm and metadata.cover_href:
                cover_arc = _resolve_opf_relative(opf_path, metadata.cover_href)
                info_map = {info.filename: info for info in zf.infolist()}
                cover_info = info_map.get(cover_arc)
                if cover_info is not None and 0 < cover_info.file_size <= _MAX_COVER_PREVIEW_BYTES:
                    cover_bytes = zf.read(cover_arc)
                    metadata.cover_data_b64 = base64.b64encode(cover_bytes).decode("ascii")

            if has_drm:
                return InspectionResult(
                    filename=display_name,
                    file_size=file_size,
                    is_kepub=is_kepub,
                    has_drm=True,
                    metadata=metadata,
                    diagnostics=diagnostics,
                    error_code=ErrorCode.DRM_PROTECTED,
                    error_message="EPUB is protected by DRM and cannot be processed",
                )

            return InspectionResult(
                filename=display_name,
                file_size=file_size,
                is_kepub=is_kepub,
                has_drm=False,
                metadata=metadata,
                diagnostics=diagnostics,
                error_code=ErrorCode.OK,
                error_message=None,
            )
    except ContainerError as exc:
        return InspectionResult(
            filename=display_name,
            file_size=file_size,
            is_kepub=is_kepub,
            error_code=exc.error_code,
            error_message=exc.message,
        )
    except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, ValueError) as exc:
        return InspectionResult(
            filename=display_name,
            file_size=file_size,
            is_kepub=is_kepub,
            error_code=ErrorCode.CORRUPT_ARCHIVE,
            error_message=f"Corrupt or unreadable EPUB archive: {exc}",
        )
    except OSError as exc:
        return InspectionResult(
            filename=display_name,
            file_size=file_size,
            is_kepub=is_kepub,
            error_code=ErrorCode.IO_ERROR,
            error_message=f"I/O error reading EPUB: {exc}",
        )


def process_epub(
    input_path: str | Path,
    output_path: str | Path,
    options: ProcessingOptions | None = None,
    progress_callback: Callable[[ProgressEvent], None] | None = None,
    *,
    max_uncompressed_bytes: int = DEFAULT_MAX_UNCOMPRESSED_BYTES,
    max_entries: int = DEFAULT_MAX_ENTRIES,
) -> OptimizationReport:
    """Execute the single-threaded, Pyodide-safe EPUB optimization pipeline.

    Runs pre-flight/DRM validation, safe extraction, extract-before-strip OPF metadata &
    BCP-47 language handling, script/media/XPGT pruning, XHTML recovery & DOM/table/footnote
    cleanup, multilingual text cleanup, 4.3-inch CSS & font sanitization, and atomic repackaging.
    """
    opts = options if options is not None else ProcessingOptions()
    in_path = Path(input_path)
    out_path = Path(output_path)

    try:
        validate_processing_options(opts)
    except ContractValidationError as exc:
        return OptimizationReport(
            success=False,
            error_code=ErrorCode.INVALID_OPTIONS,
            error_message=str(exc),
        )

    display_name = opts.original_filename or in_path.name
    if not is_supported_epub_filename(display_name):
        return OptimizationReport(
            success=False,
            error_code=ErrorCode.UNSUPPORTED_FORMAT,
            error_message="Unsupported file format (expected .epub or .kepub.epub)",
        )

    try:
        original_size = in_path.stat().st_size
    except OSError as exc:
        return OptimizationReport(
            success=False,
            error_code=ErrorCode.IO_ERROR,
            error_message=f"Unable to read input EPUB: {exc}",
        )

    if in_path.resolve() == out_path.resolve():
        return OptimizationReport(
            success=False,
            error_code=ErrorCode.OUTPUT_COLLISION,
            error_message="Refusing to overwrite input EPUB file in place",
            original_size=original_size,
        )

    stats = OptimizationStats()
    warnings: list[str] = []

    try:
        # Step 1: Pre-flight validation & DRM check (0-10%).
        _emit_progress(progress_callback, "preflight", 5, "Validating archive and checking DRM")
        try:
            with zipfile.ZipFile(in_path, "r") as zf:
                validate_archive_safety(
                    zf,
                    Path("epubslim-preflight-sandbox"),
                    max_uncompressed_bytes=max_uncompressed_bytes,
                    max_entries=max_entries,
                )
                if check_drm(zf):
                    return OptimizationReport(
                        success=False,
                        error_code=ErrorCode.DRM_PROTECTED,
                        error_message="EPUB is protected by DRM and cannot be processed",
                        original_size=original_size,
                    )
        except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error) as exc:
            return OptimizationReport(
                success=False,
                error_code=ErrorCode.CORRUPT_ARCHIVE,
                error_message=f"Invalid EPUB ZIP archive: {exc}",
                original_size=original_size,
            )

        with tempfile.TemporaryDirectory(prefix="epubslim-work-") as tmp_dir_str:
            work_dir = Path(tmp_dir_str)

            # Step 2: Safe member-by-member extraction (5-10%).
            _emit_progress(progress_callback, "extract", 10, "Extracting EPUB container")
            safe_extract_epub(
                in_path,
                work_dir,
                max_uncompressed_bytes=max_uncompressed_bytes,
                max_entries=max_entries,
            )

            # Step 3: Parse OPF & extract original metadata BEFORE any stripping (10-15%).
            _emit_progress(progress_callback, "metadata", 15, "Extracting and cleaning metadata")
            opf_rel = locate_opf_path(work_dir)
            opf_file = work_dir / Path(*opf_rel.split("/"))
            try:
                opf_root = parse_opf(opf_file.read_bytes())
            except ValueError as exc:
                return OptimizationReport(
                    success=False,
                    error_code=ErrorCode.MISSING_OPF,
                    error_message=f"Invalid OPF XML: {exc}",
                    original_size=original_size,
                )

            original_meta: BookMetadata = extract_metadata(opf_root)

            # Step 4: Apply user metadata edits, normalize dc:language & strip store tags (15-20%).
            if opts.metadata.edits:
                apply_metadata_edits(opf_root, opts.metadata.edits)
            normalized_language: str | None = None
            if opts.structure.normalize_language:
                normalized_language = normalize_opf_language(
                    opf_root,
                    default_language=opts.structure.default_language,
                )
            if opts.metadata.clean_store_metadata:
                stats.metadata_items_stripped = strip_store_metadata(opf_root)

            # Step 5: Prune scripts, audio/video, SMIL, Adobe XPGT & OS artifacts (20-25%).
            _emit_progress(
                progress_callback,
                "prune_media",
                25,
                "Pruning scripts, media overlays, and proprietary templates",
            )
            if opts.dom.strip_scripts_and_media or opts.dom.strip_adobe_xpgt:
                stats.scripts_media_removed += _prune_extracted_script_media_xpgt(
                    work_dir,
                    opf_rel,
                    opf_root,
                    strip_scripts_and_media=opts.dom.strip_scripts_and_media,
                    strip_adobe_xpgt=opts.dom.strip_adobe_xpgt,
                )

            # Steps 6, 7 & 9: Repair XHTML, clean DOM, clean text & sanitize CSS/fonts (25-80%).
            _process_xhtml_documents(
                work_dir,
                opf_rel,
                opf_root,
                opts,
                stats,
                warnings,
                normalized_language=normalized_language,
                progress_callback=progress_callback,
            )

            opf_file.write_bytes(serialize_opf(opf_root))

            # Build final metadata snapshot from pre-strip metadata + edits so
            # {series}/{series_index} always resolve even after Calibre tags are stripped.
            final_meta = merge_metadata_snapshot(original_meta, opts.metadata.edits)
            if normalized_language is not None:
                final_meta.language = normalized_language
            output_filename = format_output_filename(
                final_meta,
                filename_format=opts.metadata.filename_format,
                template=opts.metadata.filename_template,
                original_filename=display_name,
            )

            # Step 12: Compact serialize & repackage EPUB atomically (94-100%).
            _emit_progress(progress_callback, "package", 94, "Repackaging EPUB archive")
            stats.zip_stored_media_count = repackage_epub_atomic(
                work_dir,
                out_path,
                store_compressed_media_uncompressed=(
                    opts.structure.store_compressed_media_uncompressed
                ),
            )

        optimized_size = out_path.stat().st_size
        _emit_progress(progress_callback, "done", 100, "Optimization complete")
        return OptimizationReport(
            success=True,
            error_code=ErrorCode.OK,
            error_message=None,
            original_size=original_size,
            optimized_size=optimized_size,
            output_filename=output_filename,
            stats=stats,
            warnings=warnings,
        )
    except ContainerError as exc:
        return OptimizationReport(
            success=False,
            error_code=exc.error_code,
            error_message=exc.message,
            original_size=original_size,
        )
    except KeyboardInterrupt:
        return OptimizationReport(
            success=False,
            error_code=ErrorCode.CANCELLED,
            error_message="Processing cancelled by user",
            original_size=original_size,
        )
    except OSError as exc:
        return OptimizationReport(
            success=False,
            error_code=ErrorCode.IO_ERROR,
            error_message=f"I/O error during EPUB processing: {exc}",
            original_size=original_size,
        )


__all__ = [
    "inspect_epub",
    "process_epub",
]
