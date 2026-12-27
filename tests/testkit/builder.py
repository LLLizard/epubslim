"""Deterministic in-memory EPUB 2/3 and synthetic image builders (dev-only)."""

from __future__ import annotations

import io
import posixpath
import zipfile
from dataclasses import dataclass
from typing import Literal
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw

DETERMINISTIC_ZIP_DATE: tuple[int, int, int, int, int, int] = (2025, 1, 1, 0, 0, 0)
MEDIA_EXTENSIONS: frozenset[str] = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif"})


@dataclass(frozen=True)
class ChapterSpec:
    """Single XHTML chapter specification relative to the OPF directory."""

    href: str
    title: str
    body_xhtml: str = ""
    id: str | None = None
    media_type: str = "application/xhtml+xml"
    lang: str = "en"
    direction: str | None = None
    extra_head: str = ""
    raw_bytes: bytes | None = None
    in_spine: bool = True


@dataclass(frozen=True)
class AssetSpec:
    """Non-chapter archive asset relative to the OPF directory."""

    href: str
    data: bytes
    media_type: str
    id: str | None = None
    properties: str | None = None
    in_manifest: bool = True
    compress_type: int | None = None


@dataclass(frozen=True)
class NavEntry:
    """Hierarchical table of contents entry (href relative to OPF directory)."""

    title: str
    href: str
    children: tuple[NavEntry, ...] = ()


@dataclass(frozen=True)
class RawEntrySpec:
    """Raw ZIP archive entry written verbatim at an explicit archive path."""

    arcname: str
    data: bytes
    compress_type: int = zipfile.ZIP_DEFLATED


@dataclass(frozen=True)
class EpubSpec:
    """Declarative specification for building a deterministic synthetic EPUB."""

    version: Literal["2.0", "3.0"] = "3.0"
    title: str = "Sample Book"
    author: str = "Jane Doe"
    language: str = "en"
    identifier: str = "urn:uuid:11111111-2222-3333-4444-555555555555"
    chapters: tuple[ChapterSpec, ...] = ()
    assets: tuple[AssetSpec, ...] = ()
    stylesheets: tuple[AssetSpec, ...] = ()
    nav_entries: tuple[NavEntry, ...] | None = None
    cover_asset_id: str | None = None
    page_progression_direction: str | None = None
    extra_metadata_xml: str = ""
    raw_entries: tuple[RawEntrySpec, ...] = ()
    include_ncx: bool = True
    include_nav: bool | None = None
    store_media_uncompressed: bool = False
    opf_dir: str = "OEBPS"


def make_png_bytes(
    width: int,
    height: int,
    *,
    mode: str = "RGB",
    color: int | tuple[int, ...] = (64, 128, 192),
) -> bytes:
    """Generate deterministic PNG bytes in memory."""
    img = Image.new(mode, (width, height), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def make_jpeg_bytes(
    width: int,
    height: int,
    *,
    progressive: bool = False,
    quality: int = 85,
    mode: str = "RGB",
    color: int | tuple[int, ...] = (120, 140, 160),
) -> bytes:
    """Generate deterministic baseline (SOF0) or progressive (SOF2) JPEG bytes."""
    img = Image.new(mode, (width, height), color=color)
    draw = ImageDraw.Draw(img)
    accent: int | tuple[int, ...] = 200 if mode == "L" else (210, 190, 170)
    draw.rectangle(
        [width // 4, height // 4, (width * 3) // 4, (height * 3) // 4],
        fill=accent,
    )
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, progressive=progressive)
    return buf.getvalue()


def make_spread_jpeg_bytes(
    width: int = 1200,
    height: int = 800,
    *,
    quality: int = 85,
) -> bytes:
    """Generate a deterministic landscape spread with distinct left and right halves.

    Left half is bright warm tone (~215 luma); right half is dark cool tone (~50 luma)
    so split-ordering assertions can reliably distinguish left vs. right panels.
    """
    img = Image.new("RGB", (width, height), color=(235, 210, 185))
    draw = ImageDraw.Draw(img)
    mid = width // 2
    draw.rectangle([mid, 0, width - 1, height - 1], fill=(35, 55, 95))
    draw.rectangle([mid - 4, 0, mid + 3, height - 1], fill=(128, 128, 128))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, progressive=False)
    return buf.getvalue()


def make_svg_bytes(width: int = 200, height: int = 100, label: str = "Diagram") -> bytes:
    """Generate deterministic standalone SVG bytes."""
    svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">\n'
        f'  <rect x="0" y="0" width="{width}" height="{height}" fill="#eeeeee"/>\n'
        f'  <text x="10" y="{height // 2}">{escape(label)}</text>\n'
        "</svg>\n"
    )
    return svg.encode("utf-8")


def _join_opf(opf_dir: str, rel_href: str) -> str:
    clean = rel_href.lstrip("/")
    if not opf_dir:
        return posixpath.normpath(clean)
    return posixpath.normpath(posixpath.join(opf_dir, clean))


def _render_chapter_xhtml(chapter: ChapterSpec, stylesheets: tuple[AssetSpec, ...]) -> bytes:
    if chapter.raw_bytes is not None:
        return chapter.raw_bytes

    chapter_dir = posixpath.dirname(chapter.href)
    link_lines: list[str] = []
    for sheet in stylesheets:
        rel_css = posixpath.relpath(sheet.href, chapter_dir or ".")
        link_lines.append(f'  <link rel="stylesheet" type="text/css" href="{escape(rel_css)}"/>')
    if chapter.extra_head:
        link_lines.append(chapter.extra_head)
    head_extra = ("\n" + "\n".join(link_lines)) if link_lines else ""

    dir_attr = f' dir="{escape(chapter.direction)}"' if chapter.direction else ""
    doc = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops" '
        f'xml:lang="{escape(chapter.lang)}" lang="{escape(chapter.lang)}"{dir_attr}>\n'
        "<head>\n"
        f"  <title>{escape(chapter.title)}</title>{head_extra}\n"
        "</head>\n"
        "<body>\n"
        f"{chapter.body_xhtml}\n"
        "</body>\n"
        "</html>\n"
    )
    return doc.encode("utf-8")


def _default_nav_entries(chapters: tuple[ChapterSpec, ...]) -> tuple[NavEntry, ...]:
    return tuple(NavEntry(title=ch.title, href=ch.href) for ch in chapters if ch.in_spine)


def _render_ncx(spec: EpubSpec, entries: tuple[NavEntry, ...]) -> bytes:
    counter = [0]

    def _render_points(items: tuple[NavEntry, ...], indent: str) -> str:
        parts: list[str] = []
        for item in items:
            counter[0] += 1
            idx = counter[0]
            child_xml = _render_points(item.children, indent + "  ") if item.children else ""
            parts.append(
                f'{indent}<navPoint id="navPoint-{idx}" playOrder="{idx}">\n'
                f"{indent}  <navLabel><text>{escape(item.title)}</text></navLabel>\n"
                f'{indent}  <content src="{escape(item.href)}"/>\n'
                f"{child_xml}"
                f"{indent}</navPoint>\n"
            )
        return "".join(parts)

    nav_map = _render_points(entries, "    ")
    ncx = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        "  <head>\n"
        f'    <meta name="dtb:uid" content="{escape(spec.identifier)}"/>\n'
        '    <meta name="dtb:depth" content="2"/>\n'
        '    <meta name="dtb:totalPageCount" content="0"/>\n'
        '    <meta name="dtb:maxPageNumber" content="0"/>\n'
        "  </head>\n"
        f"  <docTitle><text>{escape(spec.title)}</text></docTitle>\n"
        "  <navMap>\n"
        f"{nav_map}"
        "  </navMap>\n"
        "</ncx>\n"
    )
    return ncx.encode("utf-8")


def _render_nav_xhtml(spec: EpubSpec, entries: tuple[NavEntry, ...]) -> bytes:
    def _render_list(items: tuple[NavEntry, ...], indent: str) -> str:
        lines = [f"{indent}<ol>\n"]
        for item in items:
            lines.append(f'{indent}  <li><a href="{escape(item.href)}">{escape(item.title)}</a>')
            if item.children:
                lines.append("\n")
                lines.append(_render_list(item.children, indent + "    "))
                lines.append(f"{indent}  </li>\n")
            else:
                lines.append("</li>\n")
        lines.append(f"{indent}</ol>\n")
        return "".join(lines)

    nav_list = _render_list(entries, "    ")
    nav_doc = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops" '
        f'xml:lang="{escape(spec.language)}" lang="{escape(spec.language)}">\n'
        "<head>\n"
        f"  <title>{escape(spec.title)}</title>\n"
        "</head>\n"
        "<body>\n"
        '  <nav epub:type="toc" id="toc">\n'
        "    <h1>Table of Contents</h1>\n"
        f"{nav_list}"
        "  </nav>\n"
        "</body>\n"
        "</html>\n"
    )
    return nav_doc.encode("utf-8")


def _render_container_xml(opf_arcname: str) -> bytes:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        "  <rootfiles>\n"
        f'    <rootfile full-path="{escape(opf_arcname)}" '
        'media-type="application/oebps-package+xml"/>\n'
        "  </rootfiles>\n"
        "</container>\n"
    )
    return xml.encode("utf-8")


def _render_opf(
    spec: EpubSpec,
    manifest_items: list[tuple[str, str, str, str | None]],
    spine_idrefs: list[str],
    *,
    include_ncx: bool,
) -> bytes:
    metadata_lines = [
        f'    <dc:identifier id="bookid">{escape(spec.identifier)}</dc:identifier>',
        f"    <dc:title>{escape(spec.title)}</dc:title>",
        f"    <dc:creator>{escape(spec.author)}</dc:creator>",
        f"    <dc:language>{escape(spec.language)}</dc:language>",
    ]
    if spec.version == "3.0":
        metadata_lines.append('    <meta property="dcterms:modified">2025-01-01T00:00:00Z</meta>')
    if spec.cover_asset_id:
        metadata_lines.append(f'    <meta name="cover" content="{escape(spec.cover_asset_id)}"/>')
    if spec.extra_metadata_xml:
        metadata_lines.append(spec.extra_metadata_xml)

    manifest_lines: list[str] = []
    for item_id, href, media_type, props in manifest_items:
        prop_attr = f' properties="{escape(props)}"' if props else ""
        manifest_lines.append(
            f'    <item id="{escape(item_id)}" href="{escape(href)}" '
            f'media-type="{escape(media_type)}"{prop_attr}/>'
        )

    spine_attrs: list[str] = []
    if include_ncx:
        spine_attrs.append('toc="ncx"')
    if spec.page_progression_direction:
        spine_attrs.append(
            f'page-progression-direction="{escape(spec.page_progression_direction)}"'
        )
    spine_attr_str = (" " + " ".join(spine_attrs)) if spine_attrs else ""
    spine_lines = [f'    <itemref idref="{escape(idref)}"/>' for idref in spine_idrefs]

    opf = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<package xmlns="http://www.idpf.org/2007/opf" version="{spec.version}" '
        'unique-identifier="bookid">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:opf="http://www.idpf.org/2007/opf">\n'
        + "\n".join(metadata_lines)
        + "\n  </metadata>\n"
        "  <manifest>\n" + "\n".join(manifest_lines) + "\n  </manifest>\n"
        f"  <spine{spine_attr_str}>\n" + "\n".join(spine_lines) + "\n  </spine>\n"
        "</package>\n"
    )
    return opf.encode("utf-8")


def _default_compress_type(arcname: str, *, store_media_uncompressed: bool) -> int:
    if store_media_uncompressed:
        _, ext = posixpath.splitext(arcname.lower())
        if ext in MEDIA_EXTENSIONS:
            return zipfile.ZIP_STORED
    return zipfile.ZIP_DEFLATED


def _write_deterministic_entry(
    zf: zipfile.ZipFile,
    arcname: str,
    data: bytes,
    *,
    compress_type: int,
) -> None:
    info = zipfile.ZipInfo(filename=arcname, date_time=DETERMINISTIC_ZIP_DATE)
    info.compress_type = compress_type
    info.extra = b""
    info.external_attr = 0o644 << 16
    if compress_type == zipfile.ZIP_DEFLATED:
        zf.writestr(info, data, compress_type=compress_type, compresslevel=6)
    else:
        zf.writestr(info, data, compress_type=compress_type)


def build_epub_bytes(spec: EpubSpec) -> bytes:
    """Build a deterministic, in-memory EPUB archive from an EpubSpec."""
    include_nav = (spec.version == "3.0") if spec.include_nav is None else spec.include_nav
    entries_by_path: dict[str, tuple[bytes, int]] = {}
    manifest_items: list[tuple[str, str, str, str | None]] = []
    spine_idrefs: list[str] = []

    for idx, sheet in enumerate(spec.stylesheets, start=1):
        item_id = sheet.id or f"css-{idx}"
        if sheet.in_manifest:
            manifest_items.append((item_id, sheet.href, sheet.media_type, sheet.properties))
        arcname = _join_opf(spec.opf_dir, sheet.href)
        ctype = (
            sheet.compress_type
            if sheet.compress_type is not None
            else _default_compress_type(
                arcname, store_media_uncompressed=spec.store_media_uncompressed
            )
        )
        entries_by_path[arcname] = (sheet.data, ctype)

    for idx, chapter in enumerate(spec.chapters, start=1):
        item_id = chapter.id or f"ch-{idx}"
        manifest_items.append((item_id, chapter.href, chapter.media_type, None))
        if chapter.in_spine:
            spine_idrefs.append(item_id)
        arcname = _join_opf(spec.opf_dir, chapter.href)
        xhtml_bytes = _render_chapter_xhtml(chapter, spec.stylesheets)
        entries_by_path[arcname] = (xhtml_bytes, zipfile.ZIP_DEFLATED)

    for idx, asset in enumerate(spec.assets, start=1):
        item_id = asset.id or f"asset-{idx}"
        props = asset.properties
        if spec.version == "3.0" and spec.cover_asset_id == item_id:
            tokens = props.split() if props else []
            if "cover-image" not in tokens:
                tokens.append("cover-image")
            props = " ".join(tokens)
        if asset.in_manifest:
            manifest_items.append((item_id, asset.href, asset.media_type, props))
        arcname = _join_opf(spec.opf_dir, asset.href)
        ctype = (
            asset.compress_type
            if asset.compress_type is not None
            else _default_compress_type(
                arcname, store_media_uncompressed=spec.store_media_uncompressed
            )
        )
        entries_by_path[arcname] = (asset.data, ctype)

    nav_entries = (
        spec.nav_entries if spec.nav_entries is not None else _default_nav_entries(spec.chapters)
    )
    if spec.include_ncx:
        manifest_items.append(("ncx", "toc.ncx", "application/x-dtbncx+xml", None))
        entries_by_path[_join_opf(spec.opf_dir, "toc.ncx")] = (
            _render_ncx(spec, nav_entries),
            zipfile.ZIP_DEFLATED,
        )
    if include_nav:
        manifest_items.append(("nav", "nav.xhtml", "application/xhtml+xml", "nav"))
        entries_by_path[_join_opf(spec.opf_dir, "nav.xhtml")] = (
            _render_nav_xhtml(spec, nav_entries),
            zipfile.ZIP_DEFLATED,
        )

    opf_arcname = _join_opf(spec.opf_dir, "content.opf")
    entries_by_path[opf_arcname] = (
        _render_opf(spec, manifest_items, spine_idrefs, include_ncx=spec.include_ncx),
        zipfile.ZIP_DEFLATED,
    )

    for raw in spec.raw_entries:
        entries_by_path[raw.arcname] = (raw.data, raw.compress_type)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        _write_deterministic_entry(
            zf,
            "mimetype",
            b"application/epub+zip",
            compress_type=zipfile.ZIP_STORED,
        )
        _write_deterministic_entry(
            zf,
            "META-INF/container.xml",
            _render_container_xml(opf_arcname),
            compress_type=zipfile.ZIP_DEFLATED,
        )
        for arcname in sorted(entries_by_path):
            if arcname in {"mimetype", "META-INF/container.xml"}:
                continue
            data, ctype = entries_by_path[arcname]
            _write_deterministic_entry(zf, arcname, data, compress_type=ctype)

    return buf.getvalue()
