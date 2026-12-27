"""Thin Pyodide Web Worker adapter (JSON-serializable boundary)."""

from __future__ import annotations

from epubslim.web.api import (
    MAX_FILE_SIZE,
    build_zip,
    inspect_upload,
    list_profiles,
    run_process,
    validate_options,
)

__all__ = [
    "MAX_FILE_SIZE",
    "build_zip",
    "inspect_upload",
    "list_profiles",
    "run_process",
    "validate_options",
]
