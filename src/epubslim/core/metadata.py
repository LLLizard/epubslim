"""Pure in-memory OPF metadata extraction, editing, stripping, and filename formatting.

Strictly pure domain logic: zero disk I/O, network, subprocess, or OS path imports.
All XML parsers explicitly disable external entity resolution and DTD loading.
"""

from __future__ import annotations

import re
import string
import unicodedata
from collections.abc import Mapping

from lxml import etree

from epubslim.core.contracts import (
    VALID_FILENAME_FORMATS,
    VALID_METADATA_EDIT_KEYS,
    BookMetadata,
    ContractValidationError,
)

OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
DCTERMS_NS = "http://purl.org/dc/terms/"

STORE_META_NAMES: frozenset[str] = frozenset(
    {
        "calibre:timestamp",
        "calibre:title_sort",
        "calibre:author_link_map",
        "calibre:series",
        "calibre:series_index",
        "calibre:rating",
        "calibre:user_categories",
        "calibre:user_metadata",
        "ibooks:version",
        "ibooks:specified-fonts",
        "Sigil version",
        "dtb:uid",
    }
)

STORE_META_PREFIXES: tuple[str, ...] = (
    "calibre:",
    "ibooks:",
    "amazon:",
    "kindle:",
    "kobo:",
)

FILENAME_TEMPLATE_FIELDS: frozenset[str] = frozenset(
    {
        "title",
        "author",
        "year",
        "series",
        "series_index",
        "language",
        "original",
    }
)

MAX_FILENAME_LENGTH = 200
MAX_TEMPLATE_LENGTH = 200

_YEAR_RE = re.compile(r"\b(\d{4})\b")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_MULTI_SPACE_RE = re.compile(r"\s+")
_MULTI_DASH_RE = re.compile(r"-{2,}")

_FILENAME_CHAR_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("/", "-"),
    ("\\", "-"),
    (":", " -"),
    ("*", ""),
    ("?", ""),
    ('"', "'"),
    ("<", ""),
    (">", ""),
    ("|", "-"),
)


def _safe_xml_parser(*, recover: bool = True) -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        recover=recover,
    )


def parse_opf(opf_xml: bytes) -> etree._Element:
    """Parse OPF XML bytes with XXE/DTD protections enabled."""
    if not opf_xml or not opf_xml.strip():
        raise ValueError("OPF document is empty")
    try:
        root = etree.fromstring(opf_xml, parser=_safe_xml_parser(recover=False))
    except etree.XMLSyntaxError:
        root = etree.fromstring(opf_xml, parser=_safe_xml_parser(recover=True))
    if root is None:
        raise ValueError("Unable to parse OPF XML document")
    return root


def serialize_opf(opf_root: etree._Element) -> bytes:
    """Serialize an OPF XML element back to UTF-8 bytes with XML declaration."""
    result: bytes = etree.tostring(
        opf_root,
        encoding="utf-8",
        xml_declaration=True,
    )
    return result


def _local_name(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _find_child_by_local(parent: etree._Element, local: str) -> etree._Element | None:
    for el in parent.iter():
        if _local_name(el.tag) == local:
            return el
    return None


def _find_dc(root: etree._Element, local_name: str) -> etree._Element | None:
    el = root.find(f".//{{{DC_NS}}}{local_name}")
    if el is not None:
        return el
    for child in root.iter():
        if _local_name(child.tag) == local_name:
            return child
    return None


def _find_metadata_el(root: etree._Element) -> etree._Element | None:
    el = root.find(f".//{{{OPF_NS}}}metadata")
    if el is not None:
        return el
    return _find_child_by_local(root, "metadata")


def _find_manifest_el(root: etree._Element) -> etree._Element | None:
    el = root.find(f".//{{{OPF_NS}}}manifest")
    if el is not None:
        return el
    return _find_child_by_local(root, "manifest")


def _iter_meta(root: etree._Element) -> list[etree._Element]:
    return [el for el in root.iter() if _local_name(el.tag) == "meta"]


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


def find_cover_id(opf_root: etree._Element) -> str | None:
    """Locate the cover manifest item ID via EPUB 3 properties, EPUB 2 meta, or fallback."""
    manifest = _find_manifest_el(opf_root)
    if manifest is not None:
        for item in manifest:
            if _local_name(item.tag) != "item":
                continue
            props = set((item.get("properties") or "").split())
            if "cover-image" in props:
                return _clean_text(item.get("id"))

    for meta in _iter_meta(opf_root):
        if meta.get("name") == "cover":
            cover_id = _clean_text(meta.get("content"))
            if cover_id:
                return cover_id

    if manifest is not None:
        for item in manifest:
            if _local_name(item.tag) != "item":
                continue
            item_id = (item.get("id") or "").lower()
            media_type = (item.get("media-type") or "").lower()
            if "cover" in item_id and media_type.startswith("image/"):
                return _clean_text(item.get("id"))

    return None


def extract_metadata(opf_root: etree._Element) -> BookMetadata:
    """Extract bibliographic metadata from an OPF root element BEFORE any stripping."""
    title_el = _find_dc(opf_root, "title")
    title = _clean_text(title_el.text if title_el is not None else None)

    creator_el = _find_dc(opf_root, "creator")
    author = _clean_text(creator_el.text if creator_el is not None else None)

    year: str | None = None
    date_el = _find_dc(opf_root, "date")
    if date_el is not None and date_el.text:
        year_match = _YEAR_RE.search(date_el.text)
        if year_match:
            year = year_match.group(1)

    lang_el = _find_dc(opf_root, "language")
    language = _clean_text(lang_el.text if lang_el is not None else None)

    series: str | None = None
    series_index: str | None = None
    for meta in _iter_meta(opf_root):
        name = meta.get("name") or ""
        content = _clean_text(meta.get("content"))
        prop = meta.get("property") or ""
        text = _clean_text(meta.text)

        if name == "calibre:series" and content:
            series = content
        elif name == "calibre:series_index" and content:
            series_index = content
        elif prop == "belongs-to-collection" and text:
            series = text
        elif prop == "group-position" and text:
            series_index = text

    cover_href: str | None = None
    cover_id = find_cover_id(opf_root)
    if cover_id:
        manifest = _find_manifest_el(opf_root)
        if manifest is not None:
            for item in manifest:
                if _local_name(item.tag) == "item" and item.get("id") == cover_id:
                    cover_href = _clean_text(item.get("href"))
                    break

    return BookMetadata(
        title=title,
        author=author,
        series=series,
        series_index=series_index,
        year=year,
        language=language,
        cover_href=cover_href,
    )


def merge_metadata_snapshot(
    original: BookMetadata,
    edits: Mapping[str, str],
) -> BookMetadata:
    """Overlay non-empty user metadata edits onto a pre-strip BookMetadata snapshot."""
    unknown = sorted(set(edits.keys()) - VALID_METADATA_EDIT_KEYS)
    if unknown:
        raise ContractValidationError(f"Unknown metadata edit key(s): {', '.join(unknown)}")

    def _pick(key: str, current: str | None) -> str | None:
        if key in edits:
            edited = _clean_text(edits[key])
            if edited is not None:
                return edited
        return current

    return BookMetadata(
        title=_pick("title", original.title),
        author=_pick("author", original.author),
        series=_pick("series", original.series),
        series_index=_pick("series_index", original.series_index),
        year=original.year,
        language=_pick("language", original.language),
        cover_href=original.cover_href,
        cover_data_b64=original.cover_data_b64,
    )


def apply_metadata_edits(opf_root: etree._Element, edits: Mapping[str, str]) -> int:
    """Apply user metadata edits to the OPF <metadata> block. Returns number of fields updated."""
    unknown = sorted(set(edits.keys()) - VALID_METADATA_EDIT_KEYS)
    if unknown:
        raise ContractValidationError(f"Unknown metadata edit key(s): {', '.join(unknown)}")

    metadata_el = _find_metadata_el(opf_root)
    if metadata_el is None:
        return 0

    updated = 0
    dc_mapping = (
        ("title", "title"),
        ("author", "creator"),
        ("language", "language"),
    )
    for edit_key, dc_local in dc_mapping:
        new_val = _clean_text(edits.get(edit_key))
        if new_val is None:
            continue
        existing = _find_dc(metadata_el, dc_local)
        if existing is not None:
            existing.text = new_val
        else:
            el = etree.SubElement(metadata_el, f"{{{DC_NS}}}{dc_local}")
            el.text = new_val
        updated += 1

    series_val = _clean_text(edits.get("series"))
    if series_val is not None:
        collection_el: etree._Element | None = None
        for meta in _iter_meta(metadata_el):
            if meta.get("property") == "belongs-to-collection":
                collection_el = meta
                break
        if collection_el is not None:
            collection_el.text = series_val
        else:
            collection_el = etree.SubElement(
                metadata_el,
                f"{{{OPF_NS}}}meta",
                {"property": "belongs-to-collection", "id": "epubslim-collection"},
            )
            collection_el.text = series_val
        updated += 1

    series_idx_val = _clean_text(edits.get("series_index"))
    if series_idx_val is not None:
        position_el: etree._Element | None = None
        for meta in _iter_meta(metadata_el):
            if meta.get("property") == "group-position":
                position_el = meta
                break
        if position_el is not None:
            position_el.text = series_idx_val
        else:
            attrs: dict[str, str] = {"property": "group-position"}
            for meta in _iter_meta(metadata_el):
                if meta.get("property") == "belongs-to-collection" and meta.get("id"):
                    attrs["refines"] = f"#{meta.get('id')}"
                    break
            position_el = etree.SubElement(metadata_el, f"{{{OPF_NS}}}meta", attrs)
            position_el.text = series_idx_val
        updated += 1

    return updated


def strip_store_metadata(opf_root: etree._Element) -> int:
    """Remove store-specific, Calibre, iBooks, Kindle, and Kobo metadata tags."""
    metadata_el = _find_metadata_el(opf_root)
    if metadata_el is None:
        return 0

    to_remove: list[etree._Element] = []
    for meta in _iter_meta(metadata_el):
        name = meta.get("name") or ""
        prop = meta.get("property") or ""

        if name in STORE_META_NAMES:
            to_remove.append(meta)
            continue
        if any(
            name.startswith(prefix) or prop.startswith(prefix) for prefix in STORE_META_PREFIXES
        ):
            to_remove.append(meta)

    removed = 0
    for el in to_remove:
        parent = el.getparent()
        if parent is not None:
            parent.remove(el)
            removed += 1
    return removed


def validate_filename_template(filename_format: str, template: str = "") -> None:
    """Validate filename format preset and custom template syntax/fields."""
    if filename_format not in VALID_FILENAME_FORMATS:
        valid = ", ".join(sorted(VALID_FILENAME_FORMATS))
        raise ContractValidationError(
            f"Unknown filename format {filename_format!r}; expected one of: {valid}"
        )
    if len(template) > MAX_TEMPLATE_LENGTH:
        raise ContractValidationError(
            f"Filename template exceeds maximum length ({MAX_TEMPLATE_LENGTH} chars)"
        )
    if filename_format != "custom":
        return
    if not template.strip():
        raise ContractValidationError("Custom filename template cannot be empty")

    try:
        parsed = list(string.Formatter().parse(template))
    except ValueError as exc:
        raise ContractValidationError(f"Invalid filename template syntax: {exc}") from exc

    fields: set[str] = set()
    for _, field_name, format_spec, conversion in parsed:
        if field_name is None:
            continue
        if format_spec or conversion:
            raise ContractValidationError(
                "Filename template fields do not support formatting or conversion options"
            )
        if not field_name:
            raise ContractValidationError("Filename template contains an empty placeholder '{}'")
        fields.add(field_name)

    unsupported = sorted(fields - FILENAME_TEMPLATE_FIELDS)
    if unsupported:
        raise ContractValidationError(
            f"Unknown filename template field(s): {', '.join(unsupported)}"
        )


def _strip_epub_stem(filename: str) -> str:
    base = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    lower = base.lower()
    if lower.endswith(".kepub.epub"):
        return base[:-11]
    if lower.endswith(".epub"):
        return base[:-5]
    return base


def _join_filename_parts(first: str, second: str) -> str:
    return " - ".join(part for part in (first, second) if part)


def sanitize_filename(name: str) -> str:
    """Sanitize a filename stem across Windows, macOS, Linux, and e-ink FAT filesystems."""
    cleaned = name
    for old, new in _FILENAME_CHAR_REPLACEMENTS:
        cleaned = cleaned.replace(old, new)
    cleaned = unicodedata.normalize("NFC", cleaned)
    cleaned = _CONTROL_CHARS_RE.sub("", cleaned)
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned)
    cleaned = _MULTI_DASH_RE.sub("-", cleaned)
    return cleaned.strip(" .-")


def format_output_filename(
    metadata: BookMetadata,
    *,
    filename_format: str = "author-title",
    template: str = "",
    original_filename: str = "",
) -> str:
    """Format a safe deterministic `.epub` filename from a pre-strip metadata snapshot."""
    validate_filename_template(filename_format, template)

    title = (metadata.title or "").strip()
    author = (metadata.author or "").strip()
    year = (metadata.year or "").strip()
    series = (metadata.series or "").strip()
    series_index = (metadata.series_index or "").strip()
    language = (metadata.language or "").strip()
    original = _strip_epub_stem(original_filename)

    if filename_format == "original":
        raw_name = original
    elif filename_format == "title-author":
        raw_name = _join_filename_parts(title, author)
    elif filename_format == "author-title":
        raw_name = _join_filename_parts(author, title)
    elif filename_format == "title":
        raw_name = title
    else:
        raw_name = template.format(
            title=title,
            author=author,
            year=year,
            series=series,
            series_index=series_index,
            language=language,
            original=original,
        )

    lower_raw = raw_name.lower()
    if lower_raw.endswith(".kepub.epub"):
        raw_name = raw_name[:-11]
    elif lower_raw.endswith(".epub"):
        raw_name = raw_name[:-5]

    sanitized = sanitize_filename(raw_name)
    if not sanitized or sanitized in {".", ".."}:
        sanitized = "optimized"

    if len(sanitized) > MAX_FILENAME_LENGTH:
        sanitized = sanitized[:MAX_FILENAME_LENGTH].rstrip(" .-") or "optimized"

    return f"{sanitized}.epub"


__all__ = [
    "DCTERMS_NS",
    "DC_NS",
    "FILENAME_TEMPLATE_FIELDS",
    "MAX_FILENAME_LENGTH",
    "MAX_TEMPLATE_LENGTH",
    "OPF_NS",
    "STORE_META_NAMES",
    "STORE_META_PREFIXES",
    "apply_metadata_edits",
    "extract_metadata",
    "find_cover_id",
    "format_output_filename",
    "merge_metadata_snapshot",
    "parse_opf",
    "sanitize_filename",
    "serialize_opf",
    "strip_store_metadata",
    "validate_filename_template",
]
