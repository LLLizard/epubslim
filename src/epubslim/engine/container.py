"""Safe EPUB ZIP container I/O, security guards, DRM detection, and atomic repackaging.

All disk I/O for EPUB containers is confined to this module.
- Zip-slip path checks and streamed decompression-bomb limits are enforced before/during extract.
- ZipFile.extractall() is never called.
- All XML parsers explicitly disable external entities and DTD loading.
- Output files are committed atomically via unique temp files and os.replace().
"""

from __future__ import annotations

import os
import posixpath
import urllib.parse
import uuid
import zipfile
import zlib
from collections.abc import Collection, Mapping
from pathlib import Path

from lxml import etree

from epubslim.core.contracts import ErrorCode

DEFAULT_MAX_UNCOMPRESSED_BYTES: int = 500 * 1024 * 1024  # 500 MiB
DEFAULT_MAX_ENTRIES: int = 10_000
_EXTRACT_CHUNK_SIZE: int = 64 * 1024
_DETERMINISTIC_ZIP_DATE: tuple[int, int, int, int, int, int] = (2020, 1, 1, 0, 0, 0)

RASTER_MEDIA_EXTS: frozenset[str] = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif"})
DEFLATED_TEXT_EXTS: frozenset[str] = frozenset(
    {".xhtml", ".html", ".xml", ".opf", ".ncx", ".css", ".svg"}
)
FONT_EXTS: frozenset[str] = frozenset({".ttf", ".otf", ".woff", ".woff2", ".eot"})
OS_JUNK_BASENAMES: frozenset[str] = frozenset({".ds_store", "thumbs.db", "desktop.ini"})
OS_JUNK_DIRS: frozenset[str] = frozenset({"__macosx", ".git", ".svn"})
EPUB_JUNK_BASENAMES: frozenset[str] = frozenset(
    {"itunesmetadata.plist", "itunesartwork", "calibre_bookmarks.txt"}
)

CONTAINER_NS = {"c": "urn:oasis:names:tc:opendocument:xmlns:container"}


class ContainerError(Exception):
    """Typed container-layer failure mapped directly to a canonical ErrorCode."""

    def __init__(self, error_code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def _strict_xml_parser() -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        recover=False,
    )


def _local_name(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def is_kepub_filename(filename: str) -> bool:
    """Return True if filename denotes a Kobo EPUB (.kepub.epub)."""
    return filename.strip().lower().endswith(".kepub.epub")


def is_supported_epub_filename(filename: str) -> bool:
    """Return True if filename is an accepted EPUB or Kobo EPUB extension."""
    lower = filename.strip().lower()
    return lower.endswith(".epub")


def is_os_junk_path(arcname: str) -> bool:
    """Return True for macOS/Windows/VCS junk entries that must never enter output EPUBs."""
    normalized = arcname.replace("\\", "/")
    parts = [part.lower() for part in normalized.split("/") if part]
    if any(part in OS_JUNK_DIRS for part in parts):
        return True
    return bool(parts and parts[-1] in OS_JUNK_BASENAMES)


def is_epub_junk_path(arcname: str) -> bool:
    """Return True for known reader/store junk files (e.g. iTunes/Calibre state files)."""
    normalized = arcname.replace("\\", "/")
    parts = [part.lower() for part in normalized.split("/") if part]
    return bool(parts and parts[-1] in EPUB_JUNK_BASENAMES)


def _validate_archive_member_parts(arcname: str) -> list[str]:
    """Validate lexical archive path invariants and return normalized path segments."""
    if not arcname or "\x00" in arcname or "\\" in arcname:
        raise ContainerError(
            ErrorCode.UNSAFE_ARCHIVE_PATH,
            f"Unsafe archive member path: {arcname!r}",
        )
    if arcname.startswith("/"):
        raise ContainerError(
            ErrorCode.UNSAFE_ARCHIVE_PATH,
            f"Absolute archive member path is forbidden: {arcname!r}",
        )

    trimmed = arcname.rstrip("/")
    if not trimmed:
        raise ContainerError(
            ErrorCode.UNSAFE_ARCHIVE_PATH,
            f"Empty archive member path: {arcname!r}",
        )

    parts = trimmed.split("/")
    if ":" in parts[0]:
        raise ContainerError(
            ErrorCode.UNSAFE_ARCHIVE_PATH,
            f"Drive-prefixed archive member path is forbidden: {arcname!r}",
        )
    if any(part in {"", ".", ".."} for part in parts):
        raise ContainerError(
            ErrorCode.UNSAFE_ARCHIVE_PATH,
            f"Path traversal or malformed segment in archive member: {arcname!r}",
        )
    return parts


def _validate_member_path_resolved(
    arcname: str,
    dest_resolved: Path,
    dest_resolved_str: str,
    *,
    check_symlinks: bool = True,
) -> Path:
    """Validate arcname against an already-resolved destination directory."""
    parts = _validate_archive_member_parts(arcname)
    candidate = dest_resolved.joinpath(*parts)
    if check_symlinks:
        target_resolved = candidate.resolve()
        target_str = str(target_resolved)
    else:
        target_str = os.path.normpath(str(candidate))
        target_resolved = Path(target_str)

    try:
        common = os.path.commonpath([dest_resolved_str, target_str])
    except ValueError as exc:
        raise ContainerError(
            ErrorCode.UNSAFE_ARCHIVE_PATH,
            f"Archive member escapes destination directory: {arcname!r}",
        ) from exc

    if common != dest_resolved_str or target_resolved == dest_resolved:
        raise ContainerError(
            ErrorCode.UNSAFE_ARCHIVE_PATH,
            f"Archive member escapes destination directory: {arcname!r}",
        )

    return target_resolved


def validate_archive_member_path(arcname: str, dest_dir: Path) -> Path:
    """Validate a ZIP member path against zip-slip and return its safe target Path."""
    dest_resolved = dest_dir.resolve()
    return _validate_member_path_resolved(
        arcname,
        dest_resolved,
        str(dest_resolved),
        check_symlinks=True,
    )


def check_drm(zf: zipfile.ZipFile) -> bool:
    """Detect EPUB DRM while permitting standard font obfuscation in encryption.xml."""
    lower_to_actual = {name.lower(): name for name in zf.namelist()}
    if "meta-inf/rights.xml" in lower_to_actual:
        return True

    enc_name = lower_to_actual.get("meta-inf/encryption.xml")
    if enc_name is None:
        return False

    try:
        enc_bytes = zf.read(enc_name)
        root = etree.fromstring(enc_bytes, parser=_strict_xml_parser())
    except (etree.XMLSyntaxError, zipfile.BadZipFile, zlib.error, KeyError) as exc:
        raise ContainerError(
            ErrorCode.CORRUPT_ARCHIVE,
            f"Failed to parse META-INF/encryption.xml: {exc}",
        ) from exc

    encrypted_nodes = [el for el in root.iter() if _local_name(el.tag) == "EncryptedData"]
    if not encrypted_nodes:
        return False

    for enc_node in encrypted_nodes:
        cipher_refs = [el for el in enc_node.iter() if _local_name(el.tag) == "CipherReference"]
        if not cipher_refs:
            return True
        for ref in cipher_refs:
            uri = (ref.get("URI") or "").strip()
            if not uri:
                return True
            unquoted = urllib.parse.unquote(uri)
            _, ext = posixpath.splitext(unquoted.lower())
            if ext not in FONT_EXTS:
                return True

    return False


def _dir_has_entries(path: Path) -> bool:
    if not path.is_dir():
        return False
    with os.scandir(path) as it:
        return next(it, None) is not None


def validate_archive_safety(
    zf: zipfile.ZipFile,
    dest_dir: Path,
    *,
    max_uncompressed_bytes: int = DEFAULT_MAX_UNCOMPRESSED_BYTES,
    max_entries: int = DEFAULT_MAX_ENTRIES,
) -> None:
    """Verify ZIP entry count, member path safety, and declared uncompressed size bounds."""
    infos = zf.infolist()
    if not infos:
        raise ContainerError(ErrorCode.CORRUPT_ARCHIVE, "EPUB archive is empty")
    if len(infos) > max_entries:
        raise ContainerError(
            ErrorCode.CORRUPT_ARCHIVE,
            f"Archive exceeds maximum entry count ({len(infos)} > {max_entries})",
        )

    dest_resolved = dest_dir.resolve()
    dest_resolved_str = str(dest_resolved)
    check_symlinks = _dir_has_entries(dest_resolved)

    declared_total = 0
    for info in infos:
        _validate_member_path_resolved(
            info.filename,
            dest_resolved,
            dest_resolved_str,
            check_symlinks=check_symlinks,
        )
        if info.file_size < 0:
            raise ContainerError(
                ErrorCode.CORRUPT_ARCHIVE,
                f"Archive entry {info.filename!r} reports invalid negative size",
            )
        declared_total += info.file_size
        if declared_total > max_uncompressed_bytes:
            raise ContainerError(
                ErrorCode.CORRUPT_ARCHIVE,
                f"Archive uncompressed size exceeds limit ({max_uncompressed_bytes} bytes)",
            )


def safe_extract_zip(
    zf: zipfile.ZipFile,
    dest_dir: Path,
    *,
    max_uncompressed_bytes: int = DEFAULT_MAX_UNCOMPRESSED_BYTES,
    max_entries: int = DEFAULT_MAX_ENTRIES,
    prevalidated: bool = False,
) -> dict[str, Path]:
    """Extract an already-open EPUB ZipFile safely and return {arcname: disk_path}."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest_dir.resolve()
    dest_resolved_str = str(dest_resolved)
    check_symlinks = _dir_has_entries(dest_resolved)

    infos = zf.infolist()
    if not prevalidated:
        if not infos:
            raise ContainerError(ErrorCode.CORRUPT_ARCHIVE, "EPUB archive is empty")
        if len(infos) > max_entries:
            raise ContainerError(
                ErrorCode.CORRUPT_ARCHIVE,
                f"Archive exceeds maximum entry count ({len(infos)} > {max_entries})",
            )

    declared_total = 0
    validated_entries: list[tuple[zipfile.ZipInfo, Path]] = []
    for info in infos:
        target = _validate_member_path_resolved(
            info.filename,
            dest_resolved,
            dest_resolved_str,
            check_symlinks=check_symlinks,
        )
        if not prevalidated:
            if info.file_size < 0:
                raise ContainerError(
                    ErrorCode.CORRUPT_ARCHIVE,
                    f"Archive entry {info.filename!r} reports invalid negative size",
                )
            declared_total += info.file_size
            if declared_total > max_uncompressed_bytes:
                raise ContainerError(
                    ErrorCode.CORRUPT_ARCHIVE,
                    f"Archive uncompressed size exceeds limit ({max_uncompressed_bytes} bytes)",
                )
        if info.is_dir() or info.filename.endswith("/") or is_os_junk_path(info.filename):
            continue
        validated_entries.append((info, target))

    extracted: dict[str, Path] = {}
    created_dirs: set[Path] = {dest_resolved}
    actual_total = 0

    for info, target in validated_entries:
        parent = target.parent
        if parent not in created_dirs:
            parent.mkdir(parents=True, exist_ok=True)
            created_dirs.add(parent)
        try:
            with zf.open(info, "r") as src, target.open("wb") as dst:
                while True:
                    chunk = src.read(_EXTRACT_CHUNK_SIZE)
                    if not chunk:
                        break
                    actual_total += len(chunk)
                    if actual_total > max_uncompressed_bytes:
                        raise ContainerError(
                            ErrorCode.CORRUPT_ARCHIVE,
                            "Archive exceeded uncompressed size limit during extraction "
                            f"({max_uncompressed_bytes} bytes)",
                        )
                    dst.write(chunk)
        except ContainerError:
            raise
        except (zipfile.BadZipFile, zlib.error, RuntimeError) as exc:
            raise ContainerError(
                ErrorCode.CORRUPT_ARCHIVE,
                f"Corrupt ZIP entry {info.filename!r}: {exc}",
            ) from exc
        except OSError as exc:
            raise ContainerError(
                ErrorCode.IO_ERROR,
                f"Failed extracting {info.filename!r}: {exc}",
            ) from exc

        extracted[info.filename] = target

    return extracted


def safe_extract_epub(
    epub_path: Path,
    dest_dir: Path,
    *,
    max_uncompressed_bytes: int = DEFAULT_MAX_UNCOMPRESSED_BYTES,
    max_entries: int = DEFAULT_MAX_ENTRIES,
) -> list[str]:
    """Extract an EPUB member-by-member with zip-slip and streamed bomb guards."""
    try:
        zf = zipfile.ZipFile(epub_path, "r")
    except (zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
        raise ContainerError(ErrorCode.CORRUPT_ARCHIVE, f"Invalid ZIP archive: {exc}") from exc
    except OSError as exc:
        raise ContainerError(ErrorCode.IO_ERROR, f"Unable to open EPUB archive: {exc}") from exc

    with zf:
        extracted = safe_extract_zip(
            zf,
            dest_dir,
            max_uncompressed_bytes=max_uncompressed_bytes,
            max_entries=max_entries,
        )

    return sorted(extracted)


def _parse_opf_path_from_container(container_bytes: bytes) -> str:
    try:
        root = etree.fromstring(container_bytes, parser=_strict_xml_parser())
    except etree.XMLSyntaxError as exc:
        raise ContainerError(
            ErrorCode.MISSING_OPF,
            f"Malformed META-INF/container.xml: {exc}",
        ) from exc

    rootfiles = root.xpath("//c:rootfile/@full-path", namespaces=CONTAINER_NS)
    if not rootfiles:
        for el in root.iter():
            if _local_name(el.tag) == "rootfile" and el.get("full-path"):
                rootfiles = [el.get("full-path")]
                break
    if not rootfiles:
        raise ContainerError(
            ErrorCode.MISSING_OPF,
            "META-INF/container.xml does not declare a rootfile full-path",
        )

    raw_path = urllib.parse.unquote(str(rootfiles[0])).strip()
    if not raw_path or "\x00" in raw_path or "\\" in raw_path or raw_path.startswith("/"):
        raise ContainerError(
            ErrorCode.UNSAFE_ARCHIVE_PATH,
            f"Unsafe OPF full-path declared in container.xml: {raw_path!r}",
        )
    parts = raw_path.split("/")
    if ":" in parts[0] or any(part in {"", ".", ".."} for part in parts):
        raise ContainerError(
            ErrorCode.UNSAFE_ARCHIVE_PATH,
            f"Unsafe OPF full-path declared in container.xml: {raw_path!r}",
        )
    return raw_path


def locate_opf_path_in_zip(zf: zipfile.ZipFile) -> str:
    """Locate and validate the OPF package path inside an open EPUB ZipFile."""
    lower_to_actual = {name.lower(): name for name in zf.namelist()}
    container_name = lower_to_actual.get("meta-inf/container.xml")
    if container_name is None:
        raise ContainerError(ErrorCode.MISSING_OPF, "Missing META-INF/container.xml")

    try:
        container_bytes = zf.read(container_name)
    except (zipfile.BadZipFile, zlib.error, KeyError) as exc:
        raise ContainerError(
            ErrorCode.CORRUPT_ARCHIVE,
            f"Unable to read META-INF/container.xml: {exc}",
        ) from exc

    opf_path = _parse_opf_path_from_container(container_bytes)
    if opf_path in zf.namelist():
        return opf_path
    actual = lower_to_actual.get(opf_path.lower())
    if actual is not None:
        return actual
    raise ContainerError(
        ErrorCode.MISSING_OPF,
        f"OPF file {opf_path!r} referenced by container.xml is missing from archive",
    )


def _find_extracted_file_ci(
    root_dir: Path,
    target_rel: str,
    *,
    extracted_files: Mapping[str, Path] | None = None,
) -> tuple[str, Path] | None:
    """Resolve an extracted file path, falling back to case-insensitive match on POSIX FS."""
    if extracted_files is not None:
        exact_path = extracted_files.get(target_rel)
        if exact_path is not None and exact_path.is_file():
            return target_rel, exact_path
        target_lower = target_rel.lower()
        for rel_posix in sorted(extracted_files):
            if rel_posix.lower() == target_lower:
                path = extracted_files[rel_posix]
                if path.is_file():
                    return rel_posix, path
        return None

    exact = validate_archive_member_path(target_rel, root_dir)
    if exact.is_file():
        return target_rel, exact

    target_lower = target_rel.lower()
    for file_path in sorted(root_dir.rglob("*")):
        if not file_path.is_file():
            continue
        rel_posix = file_path.relative_to(root_dir).as_posix()
        if rel_posix.lower() == target_lower:
            validated = validate_archive_member_path(rel_posix, root_dir)
            return rel_posix, validated
    return None


def locate_opf_path(
    root_dir: Path,
    *,
    extracted_files: Mapping[str, Path] | None = None,
) -> str:
    """Locate and validate the OPF package path inside an extracted EPUB directory."""
    container_found = _find_extracted_file_ci(
        root_dir,
        "META-INF/container.xml",
        extracted_files=extracted_files,
    )
    if container_found is None:
        raise ContainerError(ErrorCode.MISSING_OPF, "Missing META-INF/container.xml")
    _, container_path = container_found

    try:
        container_bytes = container_path.read_bytes()
    except OSError as exc:
        raise ContainerError(
            ErrorCode.IO_ERROR,
            f"Unable to read META-INF/container.xml: {exc}",
        ) from exc

    opf_rel = _parse_opf_path_from_container(container_bytes)
    opf_found = _find_extracted_file_ci(
        root_dir,
        opf_rel,
        extracted_files=extracted_files,
    )
    if opf_found is None:
        raise ContainerError(
            ErrorCode.MISSING_OPF,
            f"OPF file {opf_rel!r} referenced by container.xml does not exist",
        )
    actual_opf_rel, _ = opf_found
    return actual_opf_rel


def _make_zip_info(arcname: str, compress_type: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(filename=arcname, date_time=_DETERMINISTIC_ZIP_DATE)
    info.compress_type = compress_type
    info.extra = b""
    info.create_system = 3  # Unix / POSIX permissions
    info.external_attr = 0o644 << 16
    return info


def repackage_epub_atomic(
    source_dir: Path,
    output_path: Path,
    *,
    store_compressed_media_uncompressed: bool = True,
    allowed_arc_paths: Collection[str] | None = None,
    source_files: Mapping[str, Path] | None = None,
) -> int:
    """Repackage an extracted EPUB into an MCU-friendly archive and commit via os.replace().

    When ``allowed_arc_paths`` is provided, excludes unreferenced non-manifest orphan files
    outside ``META-INF/`` while always preserving ``mimetype``, legitimate ``META-INF/*``
    files, and every path listed in ``allowed_arc_paths`` (matched case-insensitively).
    OS junk and known reader junk (such as ``iTunesMetadata.plist`` and
    ``calibre_bookmarks.txt``) are always excluded unless explicitly listed in
    ``allowed_arc_paths``.

    When ``source_files`` is provided, uses that ``{arcname: Path}`` inventory directly
    instead of walking ``source_dir`` with ``rglob("*")``.

    Returns the count of raster media entries written with ZIP_STORED.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.parent / f".epubslim-{uuid.uuid4().hex}.tmp"
    committed = False
    stored_media_count = 0

    allowed_lower: set[str] | None = (
        {posixpath.normpath(p).lower() for p in allowed_arc_paths}
        if allowed_arc_paths is not None
        else None
    )

    if source_files is not None:
        candidate_files = [
            (rel_posix, file_path)
            for rel_posix, file_path in source_files.items()
            if file_path.is_file()
        ]
    else:
        candidate_files = [
            (file_path.relative_to(source_dir).as_posix(), file_path)
            for file_path in source_dir.rglob("*")
            if file_path.is_file()
        ]

    all_files: dict[str, Path] = {}
    for rel_posix, file_path in candidate_files:
        if is_os_junk_path(rel_posix):
            continue
        norm_lower = posixpath.normpath(rel_posix).lower()
        if is_epub_junk_path(rel_posix) and (
            allowed_lower is None or norm_lower not in allowed_lower
        ):
            continue
        if (
            allowed_lower is not None
            and norm_lower != "mimetype"
            and not norm_lower.startswith("meta-inf/")
            and norm_lower not in allowed_lower
        ):
            continue
        all_files[rel_posix] = file_path

    container_key = "META-INF/container.xml"
    actual_container_key: str | None = (
        container_key
        if container_key in all_files
        else next((k for k in sorted(all_files) if k.lower() == "meta-inf/container.xml"), None)
    )
    if actual_container_key is None:
        raise ContainerError(ErrorCode.MISSING_OPF, "Cannot package EPUB without container.xml")

    try:
        with zipfile.ZipFile(tmp_path, "w") as zf:
            # 1. mimetype MUST be first, uncompressed (ZIP_STORED), empty extra, exact bytes.
            mimetype_info = _make_zip_info("mimetype", zipfile.ZIP_STORED)
            zf.writestr(mimetype_info, b"application/epub+zip")

            # 2. META-INF/container.xml written second (ZIP_DEFLATED) under canonical path.
            container_info = _make_zip_info(container_key, zipfile.ZIP_DEFLATED)
            zf.writestr(
                container_info,
                all_files[actual_container_key].read_bytes(),
                compresslevel=6,
            )

            # 3. Remaining files in deterministic sorted POSIX path order.
            remaining_keys = sorted(
                key
                for key in all_files
                if key.lower() not in {"mimetype", "meta-inf/container.xml"}
            )
            for rel_posix in remaining_keys:
                _, ext = posixpath.splitext(rel_posix.lower())
                is_raster = ext in RASTER_MEDIA_EXTS
                if store_compressed_media_uncompressed and is_raster:
                    compress_type = zipfile.ZIP_STORED
                    stored_media_count += 1
                    info = _make_zip_info(rel_posix, compress_type)
                    zf.writestr(info, all_files[rel_posix].read_bytes())
                else:
                    compress_type = zipfile.ZIP_DEFLATED
                    info = _make_zip_info(rel_posix, compress_type)
                    zf.writestr(
                        info,
                        all_files[rel_posix].read_bytes(),
                        compresslevel=6,
                    )

        os.replace(tmp_path, output_path)
        committed = True
    except ContainerError:
        raise
    except OSError as exc:
        raise ContainerError(ErrorCode.IO_ERROR, f"Failed writing output EPUB: {exc}") from exc
    finally:
        if not committed:
            tmp_path.unlink(missing_ok=True)

    return stored_media_count


__all__ = [
    "CONTAINER_NS",
    "DEFAULT_MAX_ENTRIES",
    "DEFAULT_MAX_UNCOMPRESSED_BYTES",
    "DEFLATED_TEXT_EXTS",
    "EPUB_JUNK_BASENAMES",
    "FONT_EXTS",
    "OS_JUNK_BASENAMES",
    "OS_JUNK_DIRS",
    "RASTER_MEDIA_EXTS",
    "ContainerError",
    "check_drm",
    "is_epub_junk_path",
    "is_kepub_filename",
    "is_os_junk_path",
    "is_supported_epub_filename",
    "locate_opf_path",
    "locate_opf_path_in_zip",
    "repackage_epub_atomic",
    "safe_extract_epub",
    "safe_extract_zip",
    "validate_archive_member_path",
    "validate_archive_safety",
]
