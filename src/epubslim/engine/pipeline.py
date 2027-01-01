"""Single-threaded, Pyodide-safe EPUB inspection and optimization pipeline.

Executes the canonical 12-step pipeline:
1. Pre-flight validation & DRM detection
2. Safe member-by-member container extraction
3. OPF parsing & extract-before-strip metadata snapshot
4. Metadata edits, BCP-47 language normalization & store-tag stripping
5. Scripts, media overlays, Adobe XPGT & OS artifact pruning
6. XXE-safe XHTML repair, DOM cleanup, table linearization & footnote hoisting
7. Multilingual text cleanup
8. E-ink image, inline SVG, Light Novel spread & cover optimization
9. Embedded font removal & 4.3-inch CSS / inline style sanitization
10. Oversized chapter splitting & cross-file #fragment link rewriting
11. Broken-link TOC repair & bidirectional EPUB 2 (NCX) + EPUB 3 (NAV) sync
12. Compact serialization & atomic MCU-friendly EPUB repackaging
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
from PIL import Image, UnidentifiedImageError

from epubslim.core.chapter_splitter import (
    ChapterSplitResult,
    rewrite_ncx_split_links,
    rewrite_xhtml_split_links,
    split_xhtml_chapter,
    update_opf_for_split_chapters,
)
from epubslim.core.contracts import (
    BookDiagnostics,
    BookMetadata,
    ContractValidationError,
    ErrorCode,
    ImageMode,
    InspectionResult,
    OptimizationReport,
    OptimizationStats,
    ProcessingOptions,
    ProgressEvent,
)
from epubslim.core.css_cleaner import (
    InlineStyleCache,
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
from epubslim.core.image_processor import (
    IMAGE_ASSET_EXTS,
    RASTER_IMAGE_EXTS,
    collect_document_asset_refs,
    collect_xhtml_img_refs,
    find_orphan_image_paths,
    generate_cover_image,
    process_image_bytes,
    process_inline_svgs,
    register_cover_in_opf,
    register_split_images_in_opf,
    rewrite_css_image_hrefs,
    rewrite_xhtml_image_hrefs,
    rewrite_xhtml_split_images,
    split_landscape_spread_bytes,
    strip_interior_images,
    update_opf_image_manifest,
)
from epubslim.core.metadata import (
    apply_metadata_edits,
    collect_opf_manifest_paths,
    extract_metadata,
    find_cover_id,
    format_output_filename,
    merge_metadata_snapshot,
    normalize_opf_language,
    parse_opf,
    serialize_opf,
    strip_store_metadata,
)
from epubslim.core.planner import validate_processing_options
from epubslim.core.profiles import effective_chapter_max_kb, get_device_profile
from epubslim.core.tables_footnotes import linearize_tables, normalize_footnotes
from epubslim.core.text_cleaner import clean_xhtml_text, propagate_xhtml_language
from epubslim.core.toc_sync import (
    DEFAULT_TOC_TITLE,
    DEFAULT_TOC_UID,
    TocNode,
    TocRepairResult,
    build_toc_from_spine_headings,
    decode_toc_nodes,
    parse_nav_toc,
    parse_ncx_toc,
    register_toc_in_opf,
    render_nav_xhtml,
    render_toc_ncx,
    repair_toc_tree,
    select_richest_toc,
)
from epubslim.core.xhtml import XML_NS, parse_xhtml, serialize_xhtml
from epubslim.engine.container import (
    DEFAULT_MAX_ENTRIES,
    DEFAULT_MAX_UNCOMPRESSED_BYTES,
    FONT_EXTS,
    RASTER_MEDIA_EXTS,
    ContainerError,
    check_drm,
    is_kepub_filename,
    is_os_junk_path,
    is_supported_epub_filename,
    locate_opf_path,
    locate_opf_path_in_zip,
    repackage_epub_atomic,
    safe_extract_zip,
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
    work_files: dict[str, Path],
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
    removed_arcs: set[str] = set()
    for href in prune_res.removed_hrefs:
        rel_posix = _resolve_opf_relative(opf_rel, href)
        target = work_files.pop(rel_posix, None)
        if target is not None:
            target.unlink(missing_ok=True)
            removed_arcs.add(rel_posix)

    extra_removed = 0
    for arc_rel in sorted(work_files):
        if arc_rel in removed_arcs:
            continue
        file_path = work_files[arc_rel]
        ext = file_path.suffix.lower()
        if (strip_adobe_xpgt and ext == ".xpgt") or (
            strip_scripts_and_media and ext in SCRIPT_MEDIA_EXTS
        ):
            file_path.unlink(missing_ok=True)
            del work_files[arc_rel]
            extra_removed += 1

    return prune_res.removed_count + extra_removed


def _prune_encryption_xml_fonts(work_files: dict[str, Path], removed_arc_paths: set[str]) -> None:
    enc_arc: str | None = "META-INF/encryption.xml"
    enc_path = work_files.get("META-INF/encryption.xml")
    if enc_path is None:
        enc_arc = next(
            (arc for arc in sorted(work_files) if arc.lower() == "meta-inf/encryption.xml"),
            None,
        )
        enc_path = work_files.get(enc_arc) if enc_arc is not None else None
    if enc_path is None or enc_arc is None:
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
        work_files.pop(enc_arc, None)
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
    work_files: dict[str, Path],
    opf_rel: str,
    opf_root: etree._Element,
) -> int:
    prune_res = prune_opf_fonts(opf_root)
    removed_arc_paths: set[str] = set()

    for href in prune_res.removed_hrefs:
        rel_posix = _resolve_opf_relative(opf_rel, href)
        removed_arc_paths.add(rel_posix)
        target = work_files.pop(rel_posix, None)
        if target is not None:
            target.unlink(missing_ok=True)

    extra_removed = 0
    for arc_rel in sorted(work_files):
        if arc_rel in removed_arc_paths:
            continue
        file_path = work_files[arc_rel]
        if file_path.suffix.lower() in FONT_EXTS:
            removed_arc_paths.add(arc_rel)
            file_path.unlink(missing_ok=True)
            del work_files[arc_rel]
            extra_removed += 1

    if removed_arc_paths or prune_res.removed_count > 0:
        _prune_encryption_xml_fonts(work_files, removed_arc_paths)

    return prune_res.removed_count + extra_removed


def _collect_spine_paths(opf_rel: str, opf_root: etree._Element) -> set[str]:
    return set(_collect_ordered_spine_paths(opf_rel, opf_root))


def _collect_ordered_spine_paths(opf_rel: str, opf_root: etree._Element) -> list[str]:
    manifest_by_id: dict[str, str] = {}
    for el in opf_root.iter():
        if _local_name(el.tag) != "item":
            continue
        item_id = (el.get("id") or "").strip()
        href = (el.get("href") or "").strip()
        if item_id and href:
            manifest_by_id[item_id] = _resolve_opf_relative(opf_rel, href)

    spine_paths: list[str] = []
    for el in opf_root.iter():
        if _local_name(el.tag) != "itemref":
            continue
        idref = (el.get("idref") or "").strip()
        if idref in manifest_by_id:
            spine_paths.append(manifest_by_id[idref])
    return spine_paths


def _extract_opf_uid(opf_root: etree._Element) -> str:
    for el in opf_root.iter():
        if _local_name(el.tag) == "identifier":
            text = "".join(el.itertext()).strip()
            if text:
                return text
    return DEFAULT_TOC_UID


def _detect_book_direction(
    opf_root: etree._Element,
    spine_docs: list[tuple[str, etree._Element]],
) -> str | None:
    for el in opf_root.iter():
        if _local_name(el.tag) == "spine":
            ppd = (el.get("page-progression-direction") or "").strip().lower()
            if ppd in {"rtl", "ltr"}:
                return ppd
            break
    for _, doc in spine_docs:
        doc_dir = (doc.get("dir") or "").strip().lower()
        if doc_dir in {"rtl", "ltr"}:
            return doc_dir
    return None


def _collect_doc_element_ids(doc: etree._Element) -> frozenset[str]:
    xml_id_key = f"{{{XML_NS}}}id"
    ids: set[str] = set()
    for el in doc.iter():
        if not isinstance(el.tag, str):
            continue
        raw_id = (el.get("id") or "").strip()
        if raw_id:
            ids.add(raw_id)
        xml_id = (el.get(xml_id_key) or "").strip()
        if xml_id:
            ids.add(xml_id)
    return frozenset(ids)


def _allocate_opf_sibling_path(
    work_dir: Path,
    opf_rel: str,
    preferred_name: str,
    fallback_prefix: str,
    ext: str,
    occupied_lower: set[str],
) -> tuple[str, Path]:
    idx = 0
    while True:
        filename = preferred_name if idx == 0 else f"{fallback_prefix}_{idx}{ext}"
        idx += 1
        arc_path = _resolve_opf_relative(opf_rel, filename)
        if arc_path.lower() in occupied_lower:
            continue
        target = validate_archive_member_path(arc_path, work_dir)
        if not target.exists():
            return arc_path, target


def _sync_and_repair_toc(
    work_dir: Path,
    work_files: dict[str, Path],
    opf_rel: str,
    opf_root: etree._Element,
    final_docs: list[tuple[str, Path, etree._Element, str | None]],
    ncx_entries: list[tuple[str, Path, etree._Element]],
    split_first_chunk: dict[str, str],
    id_to_chunk: dict[tuple[str, str], str],
    opts: ProcessingOptions,
    book_meta: BookMetadata,
    stats: OptimizationStats,
    warnings: list[str],
    *,
    normalized_language: str | None = None,
    progress_callback: Callable[[ProgressEvent], None] | None = None,
) -> None:
    _emit_progress(progress_callback, "sync_toc", 90, "Repairing and synchronizing TOC")
    if not opts.structure.repair_broken_toc and not opts.structure.sync_toc_epub2_and_epub3:
        stats.toc_status = "unchanged"
        _emit_progress(progress_callback, "sync_toc", 94, "Skipped TOC repair and synchronization")
        return

    # Locate declared NCX and NAV manifest entries (even if the backing file was missing).
    declared_ncx_arc: str | None = None
    declared_nav_arc: str | None = None
    for el in opf_root.iter():
        if _local_name(el.tag) != "item":
            continue
        href = (el.get("href") or "").strip()
        if not href:
            continue
        media_type = (el.get("media-type") or "").strip().lower()
        props = set((el.get("properties") or "").split())
        rel_posix = _resolve_opf_relative(opf_rel, href)
        if declared_ncx_arc is None and (
            media_type == "application/x-dtbncx+xml" or rel_posix.lower().endswith(".ncx")
        ):
            declared_ncx_arc = rel_posix
        if declared_nav_arc is None and "nav" in props:
            declared_nav_arc = rel_posix

    doc_by_arc: dict[str, tuple[int, Path, etree._Element]] = {
        arc: (idx, path, doc) for idx, (arc, path, doc, _) in enumerate(final_docs)
    }
    doc_ids: dict[str, frozenset[str]] = {
        arc: _collect_doc_element_ids(doc) for arc, _, doc, _ in final_docs
    }

    ordered_spine_paths = _collect_ordered_spine_paths(opf_rel, opf_root)
    valid_spine_paths = {p for p in ordered_spine_paths if p in doc_ids}
    spine_docs_for_headings: list[tuple[str, etree._Element]] = [
        (arc, doc_by_arc[arc][2])
        for arc in ordered_spine_paths
        if arc in doc_by_arc and arc != declared_nav_arc
    ]

    existing_ncx_arc: str | None = None
    existing_ncx_path: Path | None = None
    existing_ncx_root: etree._Element | None = None
    if ncx_entries:
        existing_ncx_arc, existing_ncx_path, existing_ncx_root = ncx_entries[0]

    existing_nav_idx: int | None = None
    existing_nav_arc: str | None = None
    existing_nav_path: Path | None = None
    existing_nav_doc: etree._Element | None = None
    if declared_nav_arc is not None and declared_nav_arc in doc_by_arc:
        existing_nav_idx, existing_nav_path, existing_nav_doc = doc_by_arc[declared_nav_arc]
        existing_nav_arc = declared_nav_arc

    raw_nav_nodes: tuple[TocNode, ...] = (
        parse_nav_toc(existing_nav_doc, existing_nav_arc)
        if existing_nav_doc is not None and existing_nav_arc is not None
        else ()
    )
    raw_ncx_nodes: tuple[TocNode, ...] = (
        parse_ncx_toc(existing_ncx_root, existing_ncx_arc)
        if existing_ncx_root is not None and existing_ncx_arc is not None
        else ()
    )

    if opts.structure.repair_broken_toc:
        nav_repair = repair_toc_tree(
            raw_nav_nodes,
            doc_ids,
            valid_paths=valid_spine_paths,
            split_first_chunk=split_first_chunk,
            id_to_chunk=id_to_chunk,
        )
        ncx_repair = repair_toc_tree(
            raw_ncx_nodes,
            doc_ids,
            valid_paths=valid_spine_paths,
            split_first_chunk=split_first_chunk,
            id_to_chunk=id_to_chunk,
        )
    else:
        nav_repair = TocRepairResult(nodes=decode_toc_nodes(raw_nav_nodes))
        ncx_repair = TocRepairResult(nodes=decode_toc_nodes(raw_ncx_nodes))

    toc_title = (book_meta.title or "").strip() or DEFAULT_TOC_TITLE
    toc_uid = _extract_opf_uid(opf_root)
    toc_lang = normalized_language or book_meta.language
    toc_dir = _detect_book_direction(opf_root, spine_docs_for_headings)

    occupied_lower: set[str] = {arc.lower() for arc in work_files}
    occupied_lower.update(arc.lower() for arc, _, _, _ in final_docs)

    if opts.structure.sync_toc_epub2_and_epub3:
        chosen_nodes, source_kind = select_richest_toc(
            nav_repair.nodes,
            ncx_repair.nodes,
            spine_docs_for_headings,
        )

        # Record warnings & repair counts from the active source without double-counting
        # identical errors present in both nav.xhtml and toc.ncx.
        if source_kind == "nav":
            active_repair = nav_repair
        elif source_kind == "ncx":
            active_repair = ncx_repair
        elif existing_nav_doc is not None:
            active_repair = nav_repair
        elif existing_ncx_root is not None:
            active_repair = ncx_repair
        else:
            active_repair = TocRepairResult(nodes=())

        stats.toc_repaired_links += active_repair.repaired_links + active_repair.dropped_links
        warnings.extend(active_repair.warnings)

        # Resolve target toc.ncx path.
        if existing_ncx_arc is not None and existing_ncx_path is not None:
            target_ncx_arc, target_ncx_path = existing_ncx_arc, existing_ncx_path
        elif declared_ncx_arc is not None:
            try:
                target_ncx_path = validate_archive_member_path(declared_ncx_arc, work_dir)
                target_ncx_arc = declared_ncx_arc
            except ContainerError:
                target_ncx_arc, target_ncx_path = _allocate_opf_sibling_path(
                    work_dir, opf_rel, "toc.ncx", "epubslim_toc", ".ncx", occupied_lower
                )
        else:
            target_ncx_arc, target_ncx_path = _allocate_opf_sibling_path(
                work_dir, opf_rel, "toc.ncx", "epubslim_toc", ".ncx", occupied_lower
            )
        occupied_lower.add(target_ncx_arc.lower())

        # Resolve target nav.xhtml path.
        if existing_nav_arc is not None and existing_nav_path is not None:
            target_nav_arc, target_nav_path = existing_nav_arc, existing_nav_path
        elif declared_nav_arc is not None:
            try:
                target_nav_path = validate_archive_member_path(declared_nav_arc, work_dir)
                target_nav_arc = declared_nav_arc
            except ContainerError:
                target_nav_arc, target_nav_path = _allocate_opf_sibling_path(
                    work_dir, opf_rel, "nav.xhtml", "epubslim_nav", ".xhtml", occupied_lower
                )
        else:
            target_nav_arc, target_nav_path = _allocate_opf_sibling_path(
                work_dir, opf_rel, "nav.xhtml", "epubslim_nav", ".xhtml", occupied_lower
            )
        occupied_lower.add(target_nav_arc.lower())

        # Render & write toc.ncx.
        ncx_bytes = render_toc_ncx(
            chosen_nodes,
            target_ncx_arc,
            title=toc_title,
            uid=toc_uid,
        )
        target_ncx_path.parent.mkdir(parents=True, exist_ok=True)
        target_ncx_path.write_bytes(ncx_bytes)
        work_files[target_ncx_arc] = target_ncx_path

        # Render & stage nav.xhtml (serialized cleanly in final_docs write pass).
        rendered_nav_doc = render_nav_xhtml(
            chosen_nodes,
            target_nav_arc,
            title=toc_title,
            language=toc_lang,
            direction=toc_dir,
            existing_nav_doc=existing_nav_doc,
        )
        target_nav_path.parent.mkdir(parents=True, exist_ok=True)
        work_files[target_nav_arc] = target_nav_path
        if existing_nav_idx is not None:
            orig_arc = final_docs[existing_nav_idx][3]
            final_docs[existing_nav_idx] = (
                target_nav_arc,
                target_nav_path,
                rendered_nav_doc,
                orig_arc,
            )
        else:
            final_docs.append((target_nav_arc, target_nav_path, rendered_nav_doc, None))

        register_toc_in_opf(
            opf_root,
            opf_rel,
            ncx_arc_path=target_ncx_arc,
            nav_arc_path=target_nav_arc,
        )
        stats.toc_status = "rebuilt" if source_kind == "rebuilt" else "synced"
    else:
        # Repair-only mode: fix existing toc.ncx / nav.xhtml in place without generating the other.
        any_changed = False
        rebuilt_any = False

        if existing_nav_doc is not None and existing_nav_arc is not None:
            nav_fixes = nav_repair.repaired_links + nav_repair.dropped_links
            if nav_fixes > 0 or not nav_repair.nodes:
                nodes_to_write = nav_repair.nodes
                if not nodes_to_write:
                    nodes_to_write = build_toc_from_spine_headings(spine_docs_for_headings)
                    rebuilt_any = True
                rendered_nav_doc = render_nav_xhtml(
                    nodes_to_write,
                    existing_nav_arc,
                    title=toc_title,
                    language=toc_lang,
                    direction=toc_dir,
                    existing_nav_doc=existing_nav_doc,
                )
                if existing_nav_idx is not None and existing_nav_path is not None:
                    orig_arc = final_docs[existing_nav_idx][3]
                    final_docs[existing_nav_idx] = (
                        existing_nav_arc,
                        existing_nav_path,
                        rendered_nav_doc,
                        orig_arc,
                    )
                stats.toc_repaired_links += nav_fixes
                warnings.extend(nav_repair.warnings)
                any_changed = True

        if existing_ncx_root is not None and existing_ncx_arc is not None:
            ncx_fixes = ncx_repair.repaired_links + ncx_repair.dropped_links
            if ncx_fixes > 0 or not ncx_repair.nodes:
                nodes_to_write = ncx_repair.nodes
                if not nodes_to_write:
                    nodes_to_write = build_toc_from_spine_headings(spine_docs_for_headings)
                    rebuilt_any = True
                if existing_ncx_path is not None:
                    ncx_bytes = render_toc_ncx(
                        nodes_to_write,
                        existing_ncx_arc,
                        title=toc_title,
                        uid=toc_uid,
                    )
                    existing_ncx_path.write_bytes(ncx_bytes)
                if existing_nav_doc is None:
                    stats.toc_repaired_links += ncx_fixes
                    warnings.extend(ncx_repair.warnings)
                any_changed = True

        if rebuilt_any:
            stats.toc_status = "rebuilt"
        elif any_changed:
            stats.toc_status = "repaired"
        else:
            stats.toc_status = "valid"

    _emit_progress(progress_callback, "sync_toc", 94, "Finished TOC repair and synchronization")


def _find_existing_cover_arc_path(
    work_files: dict[str, Path],
    opf_rel: str,
    opf_root: etree._Element,
) -> str | None:
    cover_id = find_cover_id(opf_root)
    if not cover_id:
        return None

    for el in opf_root.iter():
        if _local_name(el.tag) != "item":
            continue
        if (el.get("id") or "").strip() != cover_id:
            continue
        href = (el.get("href") or "").strip()
        if not href:
            return None
        rel_posix = _resolve_opf_relative(opf_rel, href)
        if rel_posix in work_files:
            return rel_posix
        return None
    return None


def _allocate_image_arc_path(
    stem: str,
    target_ext: str,
    occupied_lower: set[str],
    *,
    current_arc: str,
) -> str:
    candidate = f"{stem}{target_ext}"
    if candidate.lower() == current_arc.lower() or candidate.lower() not in occupied_lower:
        return candidate

    suffix = 1
    while True:
        alt = f"{stem}_{suffix}{target_ext}"
        if alt.lower() not in occupied_lower:
            return alt
        suffix += 1


def _allocate_cover_opf_href(
    work_dir: Path,
    opf_rel: str,
    occupied_lower: set[str],
) -> tuple[str, str, Path]:
    candidates = ["images/cover.jpg", "images/epubslim_cover.jpg"]
    suffix = 2
    idx = 0
    while True:
        opf_href = (
            candidates[idx] if idx < len(candidates) else f"images/epubslim_cover_{suffix}.jpg"
        )
        if idx >= len(candidates):
            suffix += 1
        idx += 1
        arc_path = _resolve_opf_relative(opf_rel, opf_href)
        if arc_path.lower() in occupied_lower:
            continue
        target = validate_archive_member_path(arc_path, work_dir)
        if not target.exists():
            return opf_href, arc_path, target


def _collect_work_dir_image_assets(
    work_files: dict[str, Path],
    opf_rel: str,
    opf_root: etree._Element,
) -> tuple[dict[str, tuple[Path, bool]], set[str]]:
    """Inventory all image assets declared in OPF manifest or present in work_files."""
    image_assets: dict[str, tuple[Path, bool]] = {}
    missing_manifest_images: set[str] = set()

    for el in opf_root.iter():
        if _local_name(el.tag) != "item":
            continue
        href = (el.get("href") or "").strip()
        if not href:
            continue
        media_type = (el.get("media-type") or "").strip().lower()
        rel_posix = _resolve_opf_relative(opf_rel, href)
        _, ext = posixpath.splitext(rel_posix.lower())
        is_svg = media_type == "image/svg+xml" or ext == ".svg"
        is_image = media_type.startswith("image/") or ext in IMAGE_ASSET_EXTS
        if not is_image:
            continue
        target = work_files.get(rel_posix)
        if target is not None:
            image_assets[rel_posix] = (target, not is_svg)
        else:
            missing_manifest_images.add(rel_posix)

    for arc_rel in sorted(work_files):
        if is_os_junk_path(arc_rel) or arc_rel.lower().startswith("meta-inf/"):
            continue
        file_path = work_files[arc_rel]
        ext = file_path.suffix.lower()
        if ext in IMAGE_ASSET_EXTS and arc_rel not in image_assets:
            image_assets[arc_rel] = (file_path, ext in RASTER_IMAGE_EXTS)

    return image_assets, missing_manifest_images


def _process_images_and_covers(
    work_dir: Path,
    work_files: dict[str, Path],
    opf_rel: str,
    opf_root: etree._Element,
    parsed_docs: list[tuple[str, Path, bool, bool, etree._Element]],
    css_contents: dict[str, str],
    referenced_ids: set[str],
    opts: ProcessingOptions,
    cover_meta: BookMetadata,
    stats: OptimizationStats,
    warnings: list[str],
    *,
    progress_callback: Callable[[ProgressEvent], None] | None = None,
) -> dict[str, str]:
    _emit_progress(
        progress_callback, "process_images", 55, "Processing images, inline SVGs, and covers"
    )
    profile = get_device_profile(opts.device)
    cover_arc_path = _find_existing_cover_arc_path(work_files, opf_rel, opf_root)

    # 1. Unwrap single-image inline <svg> wrappers across all chapters & check vector SVGs.
    run_svg_unwrap = opts.images.rasterize_inline_svg or opts.images.mode is ImageMode.STRIP_ALL
    if run_svg_unwrap:
        for rel_posix, _, _, _, doc in parsed_docs:
            svg_res = process_inline_svgs(doc, rasterize_inline_svg=True)
            stats.inline_svgs_processed += svg_res.svgs_processed
            if svg_res.complex_svg_count > 0 and opts.images.mode is not ImageMode.STRIP_ALL:
                warnings.append(
                    f"Preserved {svg_res.complex_svg_count} complex inline vector <svg> block(s) "
                    f"in {rel_posix} (native vector rasterization unavailable in Pyodide)"
                )

    # 2. Inventory all image assets in OPF manifest and on disk.
    image_assets, missing_manifest_images = _collect_work_dir_image_assets(
        work_files, opf_rel, opf_root
    )

    removed_arc_paths: set[str] = set()
    cover_lower = cover_arc_path.lower() if cover_arc_path is not None else None

    # 3. Strip interior images (strip_all) OR remove unreferenced orphan images.
    if opts.images.mode is ImageMode.STRIP_ALL:
        for rel_posix, _, _, _, doc in parsed_docs:
            strip_interior_images(
                doc,
                rel_posix,
                cover_arc_path=cover_arc_path,
                referenced_ids=referenced_ids,
            )
        for arc_path in sorted(image_assets):
            if cover_lower is not None and arc_path.lower() == cover_lower:
                continue
            disk_path, _ = image_assets[arc_path]
            disk_path.unlink(missing_ok=True)
            work_files.pop(arc_path, None)
            removed_arc_paths.add(arc_path)
            stats.images_stripped += 1
        for missing_arc in sorted(missing_manifest_images):
            if cover_lower is not None and missing_arc.lower() == cover_lower:
                continue
            removed_arc_paths.add(missing_arc)
    elif opts.images.remove_orphan_images:
        xhtml_docs = [(rel_posix, doc) for rel_posix, _, _, _, doc in parsed_docs]
        css_docs = list(css_contents.items())
        orphan_paths = find_orphan_image_paths(
            image_assets.keys(),
            xhtml_docs,
            css_docs,
            cover_arc_path=cover_arc_path,
        )
        for arc_path in orphan_paths:
            disk_path, _ = image_assets[arc_path]
            disk_path.unlink(missing_ok=True)
            work_files.pop(arc_path, None)
            removed_arc_paths.add(arc_path)
            stats.orphan_images_removed += 1

    # 4. Track occupied archive paths for deterministic collision-free extension remapping.
    occupied_lower: set[str] = {arc.lower() for arc in work_files}

    img_referenced_lower: set[str] = set()
    if opts.images.light_novel_mode and opts.images.mode is not ImageMode.STRIP_ALL:
        for rel_posix, _, _, _, doc in parsed_docs:
            img_referenced_lower.update(p.lower() for p in collect_xhtml_img_refs(doc, rel_posix))

    opf_remap: dict[str, tuple[str, str]] = {}
    href_remap: dict[str, str] = {}
    split_opf_entries: dict[str, tuple[tuple[str, str], tuple[str, str]]] = {}
    split_xhtml_map: dict[str, tuple[str, str]] = {}
    css_fallback_remap: dict[str, str] = {}
    processed_image_status: dict[str, str] = {}

    for arc_path in sorted(image_assets):
        if arc_path in removed_arc_paths:
            continue
        disk_path, is_raster = image_assets[arc_path]
        if not is_raster:
            continue

        is_cover = cover_lower is not None and arc_path.lower() == cover_lower
        stem, cur_ext = posixpath.splitext(arc_path)
        try:
            raw_bytes = disk_path.read_bytes()
            if (
                opts.images.light_novel_mode
                and not is_cover
                and opts.images.mode is not ImageMode.STRIP_ALL
                and arc_path.lower() in img_referenced_lower
            ):
                split_res = split_landscape_spread_bytes(
                    raw_bytes,
                    opts.images,
                    profile,
                    is_cover=False,
                )
                if split_res is not None:
                    part1_arc = _allocate_image_arc_path(
                        f"{stem}_part1",
                        split_res.part1.extension,
                        occupied_lower,
                        current_arc="",
                    )
                    occupied_lower.add(part1_arc.lower())
                    part2_arc = _allocate_image_arc_path(
                        f"{stem}_part2",
                        split_res.part2.extension,
                        occupied_lower,
                        current_arc="",
                    )
                    occupied_lower.add(part2_arc.lower())

                    part1_path = validate_archive_member_path(part1_arc, work_dir)
                    part2_path = validate_archive_member_path(part2_arc, work_dir)
                    part1_path.parent.mkdir(parents=True, exist_ok=True)
                    part2_path.parent.mkdir(parents=True, exist_ok=True)
                    part1_path.write_bytes(split_res.part1.data)
                    part2_path.write_bytes(split_res.part2.data)

                    disk_path.unlink(missing_ok=True)
                    work_files.pop(arc_path, None)
                    work_files[part1_arc] = part1_path
                    work_files[part2_arc] = part2_path
                    occupied_lower.discard(arc_path.lower())

                    split_opf_entries[arc_path] = (
                        (part1_arc, split_res.part1.media_type),
                        (part2_arc, split_res.part2.media_type),
                    )
                    split_xhtml_map[arc_path] = (part1_arc, part2_arc)
                    css_fallback_remap[arc_path] = part1_arc
                    stats.images_split += 1
                    continue

            img_res = process_image_bytes(raw_bytes, opts.images, profile, is_cover=is_cover)
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
            warnings.append(f"Skipped image optimization for {arc_path}: {exc}")
            continue

        if img_res.skipped:
            stats.images_skipped += 1
            processed_image_status[arc_path] = "skipped"
            continue

        if cur_ext.lower() == img_res.extension:
            target_arc = arc_path
            target_path = disk_path
        else:
            target_arc = _allocate_image_arc_path(
                stem,
                img_res.extension,
                occupied_lower,
                current_arc=arc_path,
            )
            target_path = validate_archive_member_path(target_arc, work_dir)
            target_path.parent.mkdir(parents=True, exist_ok=True)

        target_path.write_bytes(img_res.data)
        if target_arc != arc_path:
            disk_path.unlink(missing_ok=True)
            work_files.pop(arc_path, None)
            work_files[target_arc] = target_path
            occupied_lower.discard(arc_path.lower())
            occupied_lower.add(target_arc.lower())
            href_remap[arc_path] = target_arc
            if is_cover:
                cover_arc_path = target_arc
                cover_lower = target_arc.lower()

        opf_remap[arc_path] = (target_arc, img_res.media_type)
        stats.images_converted += 1
        processed_image_status[target_arc] = "converted"

    # 5. Rewrite remapped and split hrefs across OPF, XHTML, and in-memory CSS.
    if split_opf_entries:
        register_split_images_in_opf(opf_root, opf_rel, split_opf_entries)
    if opf_remap or removed_arc_paths:
        update_opf_image_manifest(opf_root, opf_rel, opf_remap, removed_arc_paths)
    if split_xhtml_map:
        for rel_posix, _, _, _, doc in parsed_docs:
            rewrite_xhtml_split_images(doc, rel_posix, split_xhtml_map)
    if href_remap:
        for rel_posix, _, _, _, doc in parsed_docs:
            rewrite_xhtml_image_hrefs(doc, rel_posix, href_remap)
    merged_css_remap = {**css_fallback_remap, **href_remap}
    if merged_css_remap:
        for css_rel, raw_css in list(css_contents.items()):
            updated_css, changed = rewrite_css_image_hrefs(raw_css, css_rel, merged_css_remap)
            if changed > 0:
                css_contents[css_rel] = updated_css

    # 6. Generate and register a missing cover (EPUB 2 + EPUB 3) when enabled.
    if cover_arc_path is None and opts.images.generate_missing_cover:
        cover_bytes = generate_cover_image(
            cover_meta.title,
            cover_meta.author,
            profile,
            jpeg_quality=opts.images.jpeg_quality,
        )
        cover_opf_href, cover_arc, cover_target = _allocate_cover_opf_href(
            work_dir, opf_rel, occupied_lower
        )
        cover_target.parent.mkdir(parents=True, exist_ok=True)
        cover_target.write_bytes(cover_bytes)
        work_files[cover_arc] = cover_target
        occupied_lower.add(cover_arc.lower())
        reg = register_cover_in_opf(opf_root, cover_opf_href, media_type="image/jpeg")
        stats.cover_generated = True
        stats.cover_registered = reg.registered

    _emit_progress(progress_callback, "process_images", 70, "Finished image and cover optimization")
    return processed_image_status


def _prune_post_css_orphan_images(
    work_files: dict[str, Path],
    opf_rel: str,
    opf_root: etree._Element,
    parsed_docs: list[tuple[str, Path, bool, bool, etree._Element]],
    css_contents: dict[str, str],
    processed_image_status: dict[str, str],
    stats: OptimizationStats,
) -> None:
    """Remove images that became unreferenced after Step 9 CSS / inline style sanitization."""
    cover_arc_path = _find_existing_cover_arc_path(work_files, opf_rel, opf_root)
    image_assets, missing_manifest_images = _collect_work_dir_image_assets(
        work_files, opf_rel, opf_root
    )
    if not image_assets and not missing_manifest_images:
        return

    xhtml_docs = [(rel_posix, doc) for rel_posix, _, _, _, doc in parsed_docs]
    remaining_css_docs = list(css_contents.items())

    orphan_paths = find_orphan_image_paths(
        image_assets.keys(),
        xhtml_docs,
        remaining_css_docs,
        cover_arc_path=cover_arc_path,
    )
    missing_orphans = find_orphan_image_paths(
        missing_manifest_images,
        xhtml_docs,
        remaining_css_docs,
        cover_arc_path=cover_arc_path,
    )
    if not orphan_paths and not missing_orphans:
        return

    status_lower = {posixpath.normpath(k).lower(): v for k, v in processed_image_status.items()}
    for arc_path in orphan_paths:
        disk_path, _ = image_assets[arc_path]
        disk_path.unlink(missing_ok=True)
        work_files.pop(arc_path, None)
        prev_status = processed_image_status.get(arc_path) or status_lower.get(
            posixpath.normpath(arc_path).lower()
        )
        if prev_status == "converted" and stats.images_converted > 0:
            stats.images_converted -= 1
        elif prev_status == "skipped" and stats.images_skipped > 0:
            stats.images_skipped -= 1
        stats.orphan_images_removed += 1

    update_opf_image_manifest(
        opf_root,
        opf_rel,
        {},
        set(orphan_paths) | set(missing_orphans),
    )


def _process_xhtml_documents(
    work_dir: Path,
    work_files: dict[str, Path],
    opf_rel: str,
    opf_root: etree._Element,
    opts: ProcessingOptions,
    cover_meta: BookMetadata,
    stats: OptimizationStats,
    warnings: list[str],
    *,
    normalized_language: str | None = None,
    progress_callback: Callable[[ProgressEvent], None] | None = None,
) -> frozenset[str]:
    spine_paths = _collect_spine_paths(opf_rel, opf_root)
    xhtml_entries: list[tuple[str, Path, bool, bool]] = []
    seen_paths: set[str] = set()
    css_entries: list[tuple[str, str, Path]] = []
    css_contents: dict[str, str] = {}
    ncx_entries: list[tuple[str, Path, etree._Element]] = []
    seen_ncx_paths: set[str] = set()

    for el in opf_root.iter():
        if _local_name(el.tag) != "item":
            continue
        href = (el.get("href") or "").strip()
        if not href:
            continue
        media_type = (el.get("media-type") or "").strip().lower()
        props = set((el.get("properties") or "").split())
        rel_posix = _resolve_opf_relative(opf_rel, href)
        target = work_files.get(rel_posix)
        if target is None:
            continue

        _, ext = posixpath.splitext(rel_posix.lower())
        if media_type == "application/xhtml+xml" or ext in _XHTML_EXTS:
            if rel_posix not in seen_paths:
                seen_paths.add(rel_posix)
                xhtml_entries.append((rel_posix, target, "nav" in props, rel_posix in spine_paths))
        elif media_type == "text/css" or ext == ".css":
            if rel_posix not in css_contents:
                css_entries.append((href, rel_posix, target))
                css_contents[rel_posix] = target.read_text(encoding="utf-8", errors="replace")
        elif (
            media_type == "application/x-dtbncx+xml" or ext == ".ncx"
        ) and rel_posix not in seen_ncx_paths:
            try:
                ncx_root = etree.fromstring(
                    target.read_bytes(),
                    parser=_safe_xml_parser(recover=True),
                )
                if ncx_root is not None:
                    seen_ncx_paths.add(rel_posix)
                    ncx_entries.append((rel_posix, target, ncx_root))
            except etree.XMLSyntaxError:
                pass

    used_css_classes = collect_css_classes(list(css_contents.values()))

    parsed_docs: list[tuple[str, Path, bool, bool, etree._Element]] = []
    for rel_posix, target, is_nav, is_spine in xhtml_entries:
        try:
            doc = parse_xhtml(target.read_bytes(), repair=opts.dom.repair_xhtml)
        except ValueError as exc:
            warnings.append(f"Skipped XHTML cleanup for {rel_posix}: {exc}")
            continue
        parsed_docs.append((rel_posix, target, is_nav, is_spine, doc))

    referenced_ids = collect_referenced_ids(
        [doc for _, _, _, _, doc in parsed_docs] + [ncx_root for _, _, ncx_root in ncx_entries]
    )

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

    # Step 8: Process images, inline SVGs & covers (50-70%).
    processed_image_status = _process_images_and_covers(
        work_dir,
        work_files,
        opf_rel,
        opf_root,
        parsed_docs,
        css_contents,
        referenced_ids,
        opts,
        cover_meta,
        stats,
        warnings,
        progress_callback=progress_callback,
    )

    # Step 9: Remove embedded fonts & sanitize CSS / inline styles (70-80%).
    _emit_progress(
        progress_callback, "sanitize_css", 75, "Removing embedded fonts and sanitizing CSS"
    )
    if opts.css.remove_embedded_fonts:
        stats.fonts_removed += _prune_extracted_fonts(work_files, opf_rel, opf_root)

    usage = collect_document_usage([doc for _, _, _, _, doc in parsed_docs])
    empty_opf_hrefs: list[str] = []
    removed_css_paths: set[str] = set()

    shared_font_families: frozenset[str] = (
        frozenset()
        if opts.css.remove_embedded_fonts
        else collect_declared_font_families(list(css_contents.values()))
    )

    for raw_href, rel_posix, css_target in css_entries:
        raw_css = css_contents.get(rel_posix)
        if raw_css is None:
            continue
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
            work_files.pop(rel_posix, None)
            css_contents.pop(rel_posix, None)
            empty_opf_hrefs.append(raw_href)
            removed_css_paths.add(rel_posix)
            stats.css_files_pruned += 1
        else:
            css_contents[rel_posix] = css_res.css_text
            css_target.write_bytes(css_res.css_text.encode("utf-8"))

    if empty_opf_hrefs:
        prune_opf_stylesheets(opf_root, empty_opf_hrefs)

    shared_inline_cache: InlineStyleCache = {}
    for rel_posix, _, _, _, doc in parsed_docs:
        if removed_css_paths:
            prune_xhtml_stylesheet_links(doc, rel_posix, removed_css_paths)
        inline_res = sanitize_inline_styles(
            doc,
            opts.css,
            usage=usage,
            declared_font_families=shared_font_families,
            style_cache=shared_inline_cache,
        )
        stats.css_properties_pruned += inline_res.properties_pruned
        stats.css_rules_pruned += inline_res.rules_pruned
        if inline_res.attrs_removed > 0 and opts.dom.unwrap_redundant_spans:
            stats.spans_unwrapped += unwrap_empty_spans(doc)

    # Prune images orphaned by Step 9 CSS / inline style sanitization (e.g. stripped backgrounds).
    if opts.images.remove_orphan_images and opts.images.mode is not ImageMode.STRIP_ALL:
        _prune_post_css_orphan_images(
            work_files,
            opf_rel,
            opf_root,
            parsed_docs,
            css_contents,
            processed_image_status,
            stats,
        )

    # Step 10: Split oversized spine XHTML chapters & rewrite internal #fragment links (80-88%).
    _emit_progress(
        progress_callback, "split_chapters", 82, "Splitting oversized chapters and rewriting links"
    )
    final_docs: list[tuple[str, Path, etree._Element, str | None]] = []
    split_results: list[ChapterSplitResult] = []
    split_first_chunk: dict[str, str] = {}
    id_to_chunk: dict[tuple[str, str], str] = {}

    if opts.structure.split_large_chapters:
        max_kb = effective_chapter_max_kb(opts)
        occupied_paths: set[str] = set(work_files.keys())
        for rel_posix, target, is_nav, is_spine, doc in parsed_docs:
            split_res: ChapterSplitResult | None = None
            if is_spine and not is_nav:
                split_res = split_xhtml_chapter(
                    doc,
                    rel_posix,
                    max_kb=max_kb,
                    minify=opts.dom.minify_xhtml,
                    occupied_paths=occupied_paths,
                )
            if split_res is None:
                final_docs.append((rel_posix, target, doc, None))
                continue

            split_results.append(split_res)
            stats.chapters_split += 1
            target.unlink(missing_ok=True)
            work_files.pop(rel_posix, None)
            occupied_paths.discard(rel_posix)
            for chunk in split_res.chunks:
                chunk_target = validate_archive_member_path(chunk.arc_path, work_dir)
                chunk_target.parent.mkdir(parents=True, exist_ok=True)
                work_files[chunk.arc_path] = chunk_target
                occupied_paths.add(chunk.arc_path)
                final_docs.append(
                    (chunk.arc_path, chunk_target, chunk.doc, split_res.original_arc_path)
                )

        if split_results:
            update_opf_for_split_chapters(opf_root, opf_rel, split_results)
            split_first_chunk = {
                res.original_arc_path: res.chunks[0].arc_path for res in split_results
            }
            for res in split_results:
                for el_id, chunk_arc in res.id_to_chunk.items():
                    id_to_chunk[(res.original_arc_path, el_id)] = chunk_arc

            for rel_posix, _, doc, orig_arc in final_docs:
                rewrite_xhtml_split_links(
                    doc,
                    rel_posix,
                    split_first_chunk,
                    id_to_chunk,
                    original_doc_arc_path=orig_arc,
                )
            for ncx_rel, ncx_path, ncx_root in ncx_entries:
                if rewrite_ncx_split_links(ncx_root, ncx_rel, split_first_chunk, id_to_chunk) > 0:
                    ncx_bytes: bytes = etree.tostring(
                        ncx_root,
                        encoding="utf-8",
                        xml_declaration=True,
                        method="xml",
                        pretty_print=False,
                    )
                    ncx_path.write_bytes(ncx_bytes)
    else:
        final_docs = [
            (rel_posix, target, doc, None) for rel_posix, target, _, _, doc in parsed_docs
        ]

    _emit_progress(progress_callback, "split_chapters", 88, "Finished chapter splitting")

    # Step 11: Repair broken TOC links & synchronize EPUB 2 (NCX) + EPUB 3 (NAV) (88-94%).
    _sync_and_repair_toc(
        work_dir,
        work_files,
        opf_rel,
        opf_root,
        final_docs,
        ncx_entries,
        split_first_chunk,
        id_to_chunk,
        opts,
        cover_meta,
        stats,
        warnings,
        normalized_language=normalized_language,
        progress_callback=progress_callback,
    )

    for _, target, doc, _ in final_docs:
        target.write_bytes(serialize_xhtml(doc, minify=opts.dom.minify_xhtml, in_place=True))

    remaining_css_docs = list(css_contents.items())
    final_xhtml_docs = [(rel_posix, doc) for rel_posix, _, doc, _ in final_docs]
    final_ncx_docs = [
        (ncx_rel, ncx_root) for ncx_rel, _, ncx_root in ncx_entries if ncx_rel in work_files
    ]
    return collect_document_asset_refs(final_xhtml_docs, remaining_css_docs, final_ncx_docs)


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


def _build_zip_info_lookup(
    zf: zipfile.ZipFile,
) -> tuple[dict[str, zipfile.ZipInfo], dict[str, zipfile.ZipInfo]]:
    exact: dict[str, zipfile.ZipInfo] = {}
    lower: dict[str, zipfile.ZipInfo] = {}
    for info in zf.infolist():
        if info.is_dir() or info.filename.endswith("/"):
            continue
        norm = posixpath.normpath(info.filename)
        exact[norm] = info
        lower.setdefault(norm.lower(), info)
    return exact, lower


def _lookup_zip_info(
    arc_path: str,
    exact: dict[str, zipfile.ZipInfo],
    lower: dict[str, zipfile.ZipInfo],
) -> zipfile.ZipInfo | None:
    norm = posixpath.normpath(arc_path)
    return exact.get(norm) or lower.get(norm.lower())


def _compute_diagnostics_and_kepub(
    zf: zipfile.ZipFile,
    opf_path: str,
    opf_root: etree._Element,
    *,
    zip_lookup: tuple[dict[str, zipfile.ZipInfo], dict[str, zipfile.ZipInfo]] | None = None,
) -> tuple[BookDiagnostics, bool]:
    exact_info, lower_info = zip_lookup if zip_lookup is not None else _build_zip_info_lookup(zf)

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
        info = _lookup_zip_info(ch_path, exact_info, lower_info)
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
        if (
            media_type == "application/x-dtbncx+xml"
            and _lookup_zip_info(resolved_path, exact_info, lower_info) is not None
        ):
            has_toc_ncx = True
        if "nav" in props and _lookup_zip_info(resolved_path, exact_info, lower_info) is not None:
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
            info = _lookup_zip_info(ch_path, exact_info, lower_info)
            if info is None or info.file_size > _MAX_KEPUB_SCAN_BYTES:
                continue
            try:
                raw = zf.read(info)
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
            zip_lookup = _build_zip_info_lookup(zf)
            diagnostics, kepub_content = _compute_diagnostics_and_kepub(
                zf, opf_path, opf_root, zip_lookup=zip_lookup
            )
            is_kepub = is_kepub or kepub_content

            if include_cover_b64 and not has_drm and metadata.cover_href:
                cover_arc = _resolve_opf_relative(opf_path, metadata.cover_href)
                exact_info, lower_info = zip_lookup
                cover_info = _lookup_zip_info(cover_arc, exact_info, lower_info)
                if cover_info is not None and 0 < cover_info.file_size <= _MAX_COVER_PREVIEW_BYTES:
                    cover_bytes = zf.read(cover_info)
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
    """Execute the canonical 12-step, single-threaded, Pyodide-safe EPUB optimization pipeline.

    Runs pre-flight/DRM validation, safe extraction, extract-before-strip OPF metadata &
    BCP-47 language handling, script/media/XPGT pruning, XHTML recovery & DOM/table/footnote
    cleanup, multilingual text cleanup, e-ink image/SVG/Light Novel/cover optimization,
    4.3-inch CSS & font sanitization, oversized chapter splitting, bidirectional TOC repair
    and synchronization (EPUB 2 NCX + EPUB 3 NAV), and atomic MCU-friendly repackaging.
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

    stats = OptimizationStats()
    warnings: list[str] = []

    try:
        if in_path.resolve() == out_path.resolve():
            return OptimizationReport(
                success=False,
                error_code=ErrorCode.OUTPUT_COLLISION,
                error_message="Refusing to overwrite input EPUB file in place",
                original_size=original_size,
            )

        # Step 1: Pre-flight validation & DRM check (0-10%), reusing the open ZIP for Step 2.
        _emit_progress(progress_callback, "preflight", 5, "Validating archive and checking DRM")
        try:
            zf = zipfile.ZipFile(in_path, "r")
        except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error) as exc:
            return OptimizationReport(
                success=False,
                error_code=ErrorCode.CORRUPT_ARCHIVE,
                error_message=f"Invalid EPUB ZIP archive: {exc}",
                original_size=original_size,
            )

        with tempfile.TemporaryDirectory(prefix="epubslim-work-") as tmp_dir_str:
            work_dir = Path(tmp_dir_str)
            try:
                with zf:
                    validate_archive_safety(
                        zf,
                        work_dir,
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

                    # Step 2: Safe member-by-member extraction from the already-open ZIP (5-10%).
                    _emit_progress(progress_callback, "extract", 10, "Extracting EPUB container")
                    work_files = safe_extract_zip(
                        zf,
                        work_dir,
                        max_uncompressed_bytes=max_uncompressed_bytes,
                        max_entries=max_entries,
                        prevalidated=True,
                    )
            except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error) as exc:
                return OptimizationReport(
                    success=False,
                    error_code=ErrorCode.CORRUPT_ARCHIVE,
                    error_message=f"Invalid EPUB ZIP archive: {exc}",
                    original_size=original_size,
                )

            # Step 3: Parse OPF & extract original metadata BEFORE any stripping (10-15%).
            _emit_progress(
                progress_callback, "parse_opf", 15, "Parsing OPF and extracting original metadata"
            )
            opf_rel = locate_opf_path(work_dir, extracted_files=work_files)
            opf_file = work_files[opf_rel]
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
            _emit_progress(
                progress_callback,
                "metadata",
                20,
                "Applying metadata edits and normalizing language",
            )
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
                    work_files,
                    opf_rel,
                    opf_root,
                    strip_scripts_and_media=opts.dom.strip_scripts_and_media,
                    strip_adobe_xpgt=opts.dom.strip_adobe_xpgt,
                )

            # Build final metadata snapshot from pre-strip metadata + edits so
            # {series}/{series_index} always resolve even after Calibre tags are stripped,
            # and generated covers reflect edited title/author.
            final_meta = merge_metadata_snapshot(original_meta, opts.metadata.edits)
            if normalized_language is not None:
                final_meta.language = normalized_language

            # Steps 6..11: XHTML/DOM, text, images/SVGs/covers, CSS/fonts, split & TOC (25-94%).
            referenced_asset_paths = _process_xhtml_documents(
                work_dir,
                work_files,
                opf_rel,
                opf_root,
                opts,
                final_meta,
                stats,
                warnings,
                normalized_language=normalized_language,
                progress_callback=progress_callback,
            )

            opf_file.write_bytes(serialize_opf(opf_root))
            allowed_arc_paths = (
                collect_opf_manifest_paths(opf_root, opf_rel) | referenced_asset_paths
            )

            output_filename = format_output_filename(
                final_meta,
                filename_format=opts.metadata.filename_format,
                template=opts.metadata.filename_template,
                original_filename=display_name,
            )

            # Step 12: Compact serialize & repackage EPUB atomically (94-100%).
            _emit_progress(progress_callback, "package", 96, "Repackaging EPUB archive")
            stats.zip_stored_media_count = repackage_epub_atomic(
                work_dir,
                out_path,
                store_compressed_media_uncompressed=(
                    opts.structure.store_compressed_media_uncompressed
                ),
                allowed_arc_paths=allowed_arc_paths,
                source_files=work_files,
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
    except Exception as exc:
        detail = str(exc).strip() or type(exc).__name__
        return OptimizationReport(
            success=False,
            error_code=ErrorCode.INTERNAL_ERROR,
            error_message=f"Unexpected internal error during EPUB processing: {detail}",
            original_size=original_size,
        )


__all__ = [
    "inspect_epub",
    "process_epub",
]
