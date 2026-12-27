"""Single-threaded, Pyodide-safe EPUB inspection and optimization pipeline.

Sprint 1 Walking Skeleton:
- inspect_epub: read-only metadata, DRM, .kepub.epub, and structural diagnostics.
- process_epub: pre-flight validation, safe extraction, extract-before-strip OPF
  metadata handling, and atomic MCU-friendly EPUB repackaging.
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
from epubslim.core.metadata import (
    apply_metadata_edits,
    extract_metadata,
    format_output_filename,
    merge_metadata_snapshot,
    parse_opf,
    serialize_opf,
    strip_store_metadata,
)
from epubslim.core.planner import validate_processing_options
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
    validate_archive_safety,
)

_MAX_COVER_PREVIEW_BYTES: int = 5 * 1024 * 1024  # 5 MiB guard for cover base64 preview
_MAX_KEPUB_SCAN_CHAPTERS: int = 3
_MAX_KEPUB_SCAN_BYTES: int = 256 * 1024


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
    """Execute the single-threaded EPUB optimization pipeline (S1 Walking Skeleton)."""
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

            # Step 2: Safe member-by-member extraction (10-25%).
            _emit_progress(progress_callback, "extract", 15, "Extracting EPUB container")
            safe_extract_epub(
                in_path,
                work_dir,
                max_uncompressed_bytes=max_uncompressed_bytes,
                max_entries=max_entries,
            )

            # Step 3: Parse OPF & extract original metadata BEFORE any stripping (25-50%).
            _emit_progress(progress_callback, "metadata", 35, "Extracting and cleaning metadata")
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

            # Step 4: Apply user metadata edits & strip store/Calibre tags.
            if opts.metadata.edits:
                apply_metadata_edits(opf_root, opts.metadata.edits)
            if opts.metadata.clean_store_metadata:
                stats.metadata_items_stripped = strip_store_metadata(opf_root)

            opf_file.write_bytes(serialize_opf(opf_root))

            # Build final metadata snapshot from pre-strip metadata + edits so
            # {series}/{series_index} always resolve even after Calibre tags are stripped.
            final_meta = merge_metadata_snapshot(original_meta, opts.metadata.edits)
            output_filename = format_output_filename(
                final_meta,
                filename_format=opts.metadata.filename_format,
                template=opts.metadata.filename_template,
                original_filename=display_name,
            )

            # Step 12 (Walking Skeleton pass-through): Repackage & commit atomically (85-100%).
            _emit_progress(progress_callback, "package", 85, "Repackaging EPUB archive")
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
