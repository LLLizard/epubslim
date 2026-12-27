"""Engine layer — ZIP container I/O, pipeline orchestration, atomic writes, and CLI batch."""

from __future__ import annotations

from epubslim.engine.container import (
    DEFAULT_MAX_ENTRIES,
    DEFAULT_MAX_UNCOMPRESSED_BYTES,
    EPUB_JUNK_BASENAMES,
    ContainerError,
    check_drm,
    is_epub_junk_path,
    is_kepub_filename,
    is_os_junk_path,
    is_supported_epub_filename,
    locate_opf_path,
    locate_opf_path_in_zip,
    repackage_epub_atomic,
    safe_extract_epub,
    validate_archive_member_path,
    validate_archive_safety,
)
from epubslim.engine.pipeline import inspect_epub, process_epub

__all__ = [
    "DEFAULT_MAX_ENTRIES",
    "DEFAULT_MAX_UNCOMPRESSED_BYTES",
    "EPUB_JUNK_BASENAMES",
    "ContainerError",
    "check_drm",
    "inspect_epub",
    "is_epub_junk_path",
    "is_kepub_filename",
    "is_os_junk_path",
    "is_supported_epub_filename",
    "locate_opf_path",
    "locate_opf_path_in_zip",
    "process_epub",
    "repackage_epub_atomic",
    "safe_extract_epub",
    "validate_archive_member_path",
    "validate_archive_safety",
]
