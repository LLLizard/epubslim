"""Real-output structural assertions for EPUB archives, XHTML, OPF, TOC, and images."""

from __future__ import annotations

import io
import posixpath
import urllib.parse
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from lxml import etree
from PIL import Image

CONTAINER_NS = {"c": "urn:oasis:names:tc:opendocument:xmlns:container"}
OPF_NS = {"opf": "http://www.idpf.org/2007/opf"}
NCX_NS = {"ncx": "http://www.daisy.org/z3986/2005/ncx/"}
XHTML_NS = {
    "x": "http://www.w3.org/1999/xhtml",
    "epub": "http://www.idpf.org/2007/ops",
}

RASTER_MEDIA_EXTS: frozenset[str] = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif"})
DEFLATED_TEXT_EXTS: frozenset[str] = frozenset(
    {".xhtml", ".html", ".xml", ".opf", ".ncx", ".css", ".svg"}
)
OS_JUNK_BASENAMES: frozenset[str] = frozenset({".ds_store", "thumbs.db", "desktop.ini"})


@dataclass(frozen=True)
class ZipEntryInfo:
    """Normalized metadata for a single ZIP archive member."""

    filename: str
    compress_type: int
    file_size: int
    compress_size: int
    extra: bytes


@dataclass(frozen=True)
class OpfSummary:
    """Validated OPF manifest, spine, and cover summary."""

    opf_path: str
    version: str
    manifest_hrefs: dict[str, str]
    spine_idrefs: tuple[str, ...]
    cover_href: str | None


@dataclass(frozen=True)
class TocSummary:
    """Resolved NCX and EPUB 3 NAV table-of-contents targets."""

    ncx_targets: tuple[str, ...]
    nav_targets: tuple[str, ...]


def _strict_xml_parser() -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        recover=False,
    )


def _is_unsafe_zip_path(arcname: str) -> bool:
    if "\x00" in arcname or "\\" in arcname:
        return True
    if arcname.startswith("/"):
        return True
    parts = arcname.split("/")
    if any(part == ".." for part in parts):
        return True
    return bool(parts and ":" in parts[0])


def _is_os_junk_path(arcname: str) -> bool:
    parts = [part.lower() for part in arcname.split("/") if part]
    if any(part in {"__macosx", ".git", ".svn"} for part in parts):
        return True
    return bool(parts and parts[-1] in OS_JUNK_BASENAMES)


def _resolve_relative_path(base_file: str, href: str) -> str:
    unquoted = urllib.parse.unquote(href)
    base_dir = posixpath.dirname(base_file)
    joined = posixpath.join(base_dir, unquoted) if base_dir else unquoted
    return posixpath.normpath(joined)


def _locate_opf_path(zf: zipfile.ZipFile) -> str:
    if "META-INF/container.xml" not in zf.namelist():
        raise AssertionError("Missing META-INF/container.xml")
    container_bytes = zf.read("META-INF/container.xml")
    root = etree.fromstring(container_bytes, parser=_strict_xml_parser())
    rootfiles = root.xpath("//c:rootfile/@full-path", namespaces=CONTAINER_NS)
    if not rootfiles:
        raise AssertionError("META-INF/container.xml does not declare a rootfile full-path")
    opf_path = str(rootfiles[0])
    if opf_path not in zf.namelist():
        raise AssertionError(f"OPF path {opf_path!r} declared in container.xml is missing from ZIP")
    return opf_path


def assert_valid_epub_zip(
    epub_bytes: bytes,
    *,
    require_stored_media: bool = False,
) -> list[ZipEntryInfo]:
    """Validate EPUB ZIP container layout, safety, and optional MCU compression policy."""
    with zipfile.ZipFile(io.BytesIO(epub_bytes), "r") as zf:
        infos = zf.infolist()
        if not infos:
            raise AssertionError("EPUB ZIP archive is empty")

        first = infos[0]
        if first.filename != "mimetype":
            raise AssertionError(f"First ZIP entry must be 'mimetype', got {first.filename!r}")
        if first.compress_type != zipfile.ZIP_STORED:
            raise AssertionError("mimetype entry must use ZIP_STORED compression")
        if first.extra:
            raise AssertionError(f"mimetype entry must have empty extra field, got {first.extra!r}")
        mimetype_data = zf.read("mimetype")
        if mimetype_data != b"application/epub+zip":
            raise AssertionError(
                f"mimetype content must be b'application/epub+zip', got {mimetype_data!r}"
            )

        entries: list[ZipEntryInfo] = []
        for info in infos:
            if _is_unsafe_zip_path(info.filename):
                raise AssertionError(f"Unsafe archive path detected: {info.filename!r}")
            if _is_os_junk_path(info.filename):
                raise AssertionError(f"OS junk entry detected in EPUB: {info.filename!r}")
            if require_stored_media and info.filename != "mimetype":
                _, ext = posixpath.splitext(info.filename.lower())
                if ext in RASTER_MEDIA_EXTS and info.compress_type != zipfile.ZIP_STORED:
                    raise AssertionError(
                        f"Raster media {info.filename!r} must be ZIP_STORED for MCU efficiency"
                    )
                if ext in DEFLATED_TEXT_EXTS and info.compress_type != zipfile.ZIP_DEFLATED:
                    raise AssertionError(f"Text/XML asset {info.filename!r} must be ZIP_DEFLATED")
            entries.append(
                ZipEntryInfo(
                    filename=info.filename,
                    compress_type=info.compress_type,
                    file_size=info.file_size,
                    compress_size=info.compress_size,
                    extra=info.extra,
                )
            )

        _locate_opf_path(zf)
        return entries


def assert_opf_manifest_and_spine_valid(epub_bytes: bytes) -> OpfSummary:
    """Validate OPF XML, manifest file resolution, spine references, and cover registration."""
    with zipfile.ZipFile(io.BytesIO(epub_bytes), "r") as zf:
        names = set(zf.namelist())
        opf_path = _locate_opf_path(zf)
        opf_root = etree.fromstring(zf.read(opf_path), parser=_strict_xml_parser())

        version = opf_root.get("version") or ""
        if not version:
            raise AssertionError("OPF <package> element is missing version attribute")

        manifest_hrefs: dict[str, str] = {}
        manifest_props: dict[str, set[str]] = {}
        for item in opf_root.xpath("//opf:manifest/opf:item", namespaces=OPF_NS):
            item_id = item.get("id")
            href = item.get("href")
            if not item_id or not href:
                raise AssertionError("OPF manifest <item> must declare both id and href")
            if item_id in manifest_hrefs:
                raise AssertionError(f"Duplicate OPF manifest item id: {item_id!r}")
            resolved = _resolve_relative_path(opf_path, href)
            if resolved not in names:
                raise AssertionError(
                    f"Manifest item {item_id!r} references missing archive member {resolved!r}"
                )
            manifest_hrefs[item_id] = resolved
            manifest_props[item_id] = set((item.get("properties") or "").split())

        spine_idrefs: list[str] = []
        for itemref in opf_root.xpath("//opf:spine/opf:itemref", namespaces=OPF_NS):
            idref = itemref.get("idref")
            if not idref or idref not in manifest_hrefs:
                raise AssertionError(f"Spine <itemref> references unknown manifest id {idref!r}")
            spine_idrefs.append(idref)
        if not spine_idrefs:
            raise AssertionError("OPF <spine> contains no <itemref> entries")

        cover_href: str | None = None
        for item_id, props in manifest_props.items():
            if "cover-image" in props:
                cover_href = manifest_hrefs[item_id]
                break
        if cover_href is None:
            meta_covers = opf_root.xpath(
                "//opf:metadata/opf:meta[@name='cover']/@content",
                namespaces=OPF_NS,
            )
            if meta_covers:
                cover_id = str(meta_covers[0])
                if cover_id not in manifest_hrefs:
                    raise AssertionError(
                        f"Metadata cover id {cover_id!r} does not exist in manifest"
                    )
                cover_href = manifest_hrefs[cover_id]

        return OpfSummary(
            opf_path=opf_path,
            version=version,
            manifest_hrefs=manifest_hrefs,
            spine_idrefs=tuple(spine_idrefs),
            cover_href=cover_href,
        )


def assert_valid_xhtml_documents(epub_bytes: bytes) -> dict[str, etree._Element]:
    """Strictly parse every XHTML document in the EPUB using an XXE-safe XML parser."""
    summary = assert_opf_manifest_and_spine_valid(epub_bytes)
    parsed: dict[str, etree._Element] = {}
    with zipfile.ZipFile(io.BytesIO(epub_bytes), "r") as zf:
        opf_root = etree.fromstring(zf.read(summary.opf_path), parser=_strict_xml_parser())
        xhtml_paths: list[str] = []
        for item in opf_root.xpath("//opf:manifest/opf:item", namespaces=OPF_NS):
            media_type = item.get("media-type") or ""
            item_id = item.get("id") or ""
            if media_type == "application/xhtml+xml" and item_id in summary.manifest_hrefs:
                xhtml_paths.append(summary.manifest_hrefs[item_id])
        for idref in summary.spine_idrefs:
            path = summary.manifest_hrefs[idref]
            if path not in xhtml_paths:
                xhtml_paths.append(path)

        if not xhtml_paths:
            raise AssertionError("EPUB contains no XHTML documents")

        for path in xhtml_paths:
            raw = zf.read(path)
            try:
                raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise AssertionError(f"XHTML document {path!r} is not valid UTF-8: {exc}") from exc
            try:
                doc = etree.fromstring(raw, parser=_strict_xml_parser())
            except etree.XMLSyntaxError as exc:
                raise AssertionError(
                    f"XHTML document {path!r} failed strict XML parsing: {exc}"
                ) from exc
            root_local = etree.QName(doc).localname
            if root_local != "html":
                raise AssertionError(
                    f"XHTML document {path!r} root must be <html>, got <{root_local}>"
                )
            bodies = [
                el for el in doc if isinstance(el.tag, str) and etree.QName(el).localname == "body"
            ]
            if not bodies:
                raise AssertionError(f"XHTML document {path!r} is missing a <body> element")
            parsed[path] = doc

    return parsed


def _verify_toc_target(
    zf: zipfile.ZipFile,
    toc_file: str,
    raw_href: str,
    id_cache: dict[str, set[str]],
) -> str:
    target_part, _, fragment = raw_href.partition("#")
    resolved = _resolve_relative_path(toc_file, target_part) if target_part else toc_file
    if resolved not in zf.namelist():
        raise AssertionError(
            f"TOC file {toc_file!r} links to missing archive member "
            f"{resolved!r} (href={raw_href!r})"
        )
    if fragment:
        if resolved not in id_cache:
            doc = etree.fromstring(zf.read(resolved), parser=_strict_xml_parser())
            ids = {el.get("id") for el in doc.iter() if el.get("id")}
            id_cache[resolved] = {i for i in ids if i is not None}
        if fragment not in id_cache[resolved]:
            raise AssertionError(
                f"TOC file {toc_file!r} links to missing fragment #{fragment!r} in {resolved!r}"
            )
    return f"{resolved}#{fragment}" if fragment else resolved


def assert_toc_targets_resolve(epub_bytes: bytes) -> TocSummary:
    """Verify every toc.ncx and nav.xhtml link resolves to an existing file and #id fragment."""
    summary = assert_opf_manifest_and_spine_valid(epub_bytes)
    ncx_targets: list[str] = []
    nav_targets: list[str] = []
    id_cache: dict[str, set[str]] = {}

    with zipfile.ZipFile(io.BytesIO(epub_bytes), "r") as zf:
        opf_root = etree.fromstring(zf.read(summary.opf_path), parser=_strict_xml_parser())
        ncx_path: str | None = None
        nav_path: str | None = None
        for item in opf_root.xpath("//opf:manifest/opf:item", namespaces=OPF_NS):
            item_id = item.get("id") or ""
            media_type = item.get("media-type") or ""
            props = set((item.get("properties") or "").split())
            if media_type == "application/x-dtbncx+xml" and item_id in summary.manifest_hrefs:
                ncx_path = summary.manifest_hrefs[item_id]
            if "nav" in props and item_id in summary.manifest_hrefs:
                nav_path = summary.manifest_hrefs[item_id]

        if ncx_path is None and nav_path is None:
            raise AssertionError("EPUB has neither toc.ncx nor EPUB 3 nav.xhtml")

        if ncx_path is not None:
            ncx_root = etree.fromstring(zf.read(ncx_path), parser=_strict_xml_parser())
            srcs = ncx_root.xpath("//ncx:navPoint/ncx:content/@src", namespaces=NCX_NS)
            if not srcs:
                raise AssertionError(f"NCX {ncx_path!r} contains no navPoint entries")
            for src in srcs:
                ncx_targets.append(_verify_toc_target(zf, ncx_path, str(src), id_cache))

        if nav_path is not None:
            nav_root = etree.fromstring(zf.read(nav_path), parser=_strict_xml_parser())
            hrefs = nav_root.xpath(
                "//x:nav[@epub:type='toc']//x:a/@href",
                namespaces=XHTML_NS,
            )
            if not hrefs:
                raise AssertionError(f"NAV {nav_path!r} contains no toc links")
            for href in hrefs:
                nav_targets.append(_verify_toc_target(zf, nav_path, str(href), id_cache))

    return TocSummary(ncx_targets=tuple(ncx_targets), nav_targets=tuple(nav_targets))


def assert_jpeg_is_baseline_sof0(image_bytes: bytes) -> tuple[int, int]:
    """Verify raw JPEG marker stream is baseline (SOF0) and NOT progressive (SOF2)."""
    if len(image_bytes) < 4 or image_bytes[:2] != b"\xff\xd8":
        raise AssertionError("Data does not start with JPEG SOI marker (0xFF 0xD8)")

    pos = 2
    found_sof0 = False
    found_sof2 = False
    length = len(image_bytes)

    while pos < length:
        if image_bytes[pos] != 0xFF:
            raise AssertionError(f"Malformed JPEG marker alignment at byte offset {pos}")
        while pos < length and image_bytes[pos] == 0xFF:
            pos += 1
        if pos >= length:
            break
        marker = image_bytes[pos]
        pos += 1

        if marker == 0xD9:  # EOI
            break
        if marker == 0xDA:  # SOS — compressed scan data follows
            break
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:  # standalone markers
            continue

        if marker == 0xC0:
            found_sof0 = True
        elif marker == 0xC2:
            found_sof2 = True

        if pos + 2 > length:
            raise AssertionError("Truncated JPEG segment length")
        seg_len = int.from_bytes(image_bytes[pos : pos + 2], "big")
        if seg_len < 2 or pos + seg_len > length:
            raise AssertionError(f"Invalid JPEG segment length {seg_len} at offset {pos}")
        pos += seg_len

    if found_sof2:
        raise AssertionError("JPEG uses progressive SOF2 (0xFFC2); baseline SOF0 is required")
    if not found_sof0:
        raise AssertionError("JPEG is missing baseline SOF0 (0xFFC0) frame marker")

    with Image.open(io.BytesIO(image_bytes)) as img:
        if img.format != "JPEG":
            raise AssertionError(f"Pillow decoded format {img.format!r}, expected 'JPEG'")
        img.load()
        return img.size


class _HasFlattenedData(Protocol):
    def get_flattened_data(self) -> Iterable[Any]: ...


class _HasGetData(Protocol):
    def getdata(self) -> Iterable[Any]: ...


def get_flattened_image_data(
    image: Image.Image | _HasFlattenedData | _HasGetData,
) -> Iterable[Any]:
    """Return flattened pixel data compatibly across Pillow 10-14+.

    Pillow 12.1 deprecated ``Image.getdata()`` (slated for removal in Pillow 14)
    in favor of ``Image.get_flattened_data()``.
    """
    getter = getattr(image, "get_flattened_data", None)
    if callable(getter):
        data: Iterable[Any] = getter()
        return data
    legacy_getter = getattr(image, "getdata", None)
    if callable(legacy_getter):
        legacy_data: Iterable[Any] = legacy_getter()
        return legacy_data
    raise TypeError(f"Unsupported image object without flattened pixel accessor: {type(image)!r}")


def assert_image_dimensions_within(
    image_bytes: bytes,
    max_width: int,
    max_height: int,
) -> tuple[int, int]:
    """Decode real image bytes via Pillow and verify dimensions stay within bounds."""
    with Image.open(io.BytesIO(image_bytes)) as img:
        img.load()
        width, height = img.size
    if width < 1 or height < 1:
        raise AssertionError(f"Invalid image dimensions: {width}x{height}")
    if width > max_width or height > max_height:
        raise AssertionError(
            f"Image dimensions {width}x{height} exceed limit {max_width}x{max_height}"
        )
    return width, height


def assert_multilingual_text_preserved(
    xhtml_bytes: bytes,
    expected_substrings: Sequence[str],
    *,
    require_ruby: bool = False,
    require_rtl_dir: bool = False,
) -> None:
    """Verify exact UTF-8 text, CJK <ruby>/<rt> nodes, and RTL dir attributes in XHTML."""
    doc = etree.fromstring(xhtml_bytes, parser=_strict_xml_parser())
    full_text = "".join(doc.itertext())
    for expected in expected_substrings:
        if expected not in full_text:
            raise AssertionError(f"Expected substring {expected!r} missing from XHTML text")

    if require_ruby:
        local_names = {etree.QName(el).localname for el in doc.iter() if isinstance(el.tag, str)}
        if "ruby" not in local_names or "rt" not in local_names:
            raise AssertionError("Expected CJK <ruby> and <rt> elements were not preserved")

    if require_rtl_dir:
        has_rtl = any(
            (el.get("dir") or "").lower() == "rtl" for el in doc.iter() if isinstance(el.tag, str)
        )
        if not has_rtl:
            raise AssertionError("Expected dir='rtl' attribute was not preserved in XHTML")
