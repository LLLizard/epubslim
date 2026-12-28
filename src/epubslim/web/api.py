"""Thin Pyodide Web Worker adapter exposing a pure JSON-dict boundary.

Strictly forbidden from importing epubslim.cli, epubslim.engine.batch, or multiprocessing.
All domain logic and container I/O are delegated to epubslim.core and epubslim.engine.pipeline.
"""

from __future__ import annotations

import os
import uuid
import zipfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from epubslim.core.contracts import (
    ContractValidationError,
    DeviceId,
    ErrorCode,
    InspectionResult,
    OptimizationReport,
    PresetId,
    ProcessingOptions,
    ProgressEvent,
)
from epubslim.core.planner import (
    deduplicate_filename,
    normalize_plan_path,
    validate_processing_options,
)
from epubslim.core.profiles import list_profiles_payload, resolve_processing_options
from epubslim.engine.container import is_kepub_filename, is_supported_epub_filename
from epubslim.engine.pipeline import inspect_epub, process_epub

MAX_FILE_SIZE: int = 100 * 1024 * 1024  # 100 MiB browser safety guard


def _options_from_params(
    params: Mapping[str, Any],
    *,
    original_filename: str = "",
) -> ProcessingOptions:
    if not isinstance(params, Mapping):
        raise ContractValidationError("params must be a JSON object")

    preset = params.get("preset", PresetId.BALANCED.value)
    device = params.get("device", DeviceId.X4_CLASSIC.value)

    overrides: dict[str, Any] = {
        key: value for key, value in params.items() if key not in {"preset", "device"}
    }
    if original_filename and "original_filename" not in overrides:
        overrides["original_filename"] = original_filename

    options = resolve_processing_options(
        preset=preset,
        device=device,
        overrides=overrides if overrides else None,
    )
    validate_processing_options(options)
    return options


def list_profiles() -> dict[str, Any]:
    """Return device profiles and presets for Web UI rendering."""
    return list_profiles_payload()


def validate_options(params: Mapping[str, Any]) -> dict[str, Any]:
    """Validate Web UI option payloads and return structured JSON status."""
    try:
        _options_from_params(params)
    except ContractValidationError as exc:
        return {
            "valid": False,
            "error_code": ErrorCode.INVALID_OPTIONS.value,
            "error": str(exc),
        }
    return {
        "valid": True,
        "error_code": ErrorCode.OK.value,
        "error": "",
    }


def _file_size_on_disk(path: str) -> int:
    try:
        candidate = Path(path)
        return candidate.stat().st_size if candidate.is_file() else 0
    except OSError:
        return 0


def inspect_upload(path: str, filename: str, file_size: int) -> dict[str, Any]:
    """Inspect a browser-staged EPUB or .kepub.epub file and return JSON-dict results."""
    safe_size = max(0, int(file_size))
    is_kepub = is_kepub_filename(filename)

    if not is_supported_epub_filename(filename):
        return InspectionResult(
            filename=filename,
            file_size=safe_size,
            is_kepub=is_kepub,
            error_code=ErrorCode.UNSUPPORTED_FORMAT,
            error_message="Not an EPUB file (expected .epub or .kepub.epub)",
        ).to_dict()

    effective_size = max(safe_size, _file_size_on_disk(path))
    if effective_size > MAX_FILE_SIZE:
        max_mb = MAX_FILE_SIZE // (1024 * 1024)
        return InspectionResult(
            filename=filename,
            file_size=effective_size,
            is_kepub=is_kepub,
            error_code=ErrorCode.FILE_TOO_LARGE,
            error_message=f"File too large for browser processing (max {max_mb} MB)",
        ).to_dict()

    result = inspect_epub(path, filename=filename, include_cover_b64=True)
    return result.to_dict()


def run_process(
    input_path: str,
    output_path: str,
    filename: str,
    params: Mapping[str, Any],
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Process one staged EPUB in Pyodide and return a JSON-serializable OptimizationReport."""
    if not is_supported_epub_filename(filename):
        return OptimizationReport(
            success=False,
            error_code=ErrorCode.UNSUPPORTED_FORMAT,
            error_message="Not an EPUB file (expected .epub or .kepub.epub)",
        ).to_dict()

    try:
        options = _options_from_params(params, original_filename=filename)
    except ContractValidationError as exc:
        return OptimizationReport(
            success=False,
            error_code=ErrorCode.INVALID_OPTIONS,
            error_message=str(exc),
        ).to_dict()

    disk_size = _file_size_on_disk(input_path)
    if disk_size > MAX_FILE_SIZE:
        max_mb = MAX_FILE_SIZE // (1024 * 1024)
        return OptimizationReport(
            success=False,
            error_code=ErrorCode.FILE_TOO_LARGE,
            error_message=f"File too large for browser processing (max {max_mb} MB)",
            original_size=disk_size,
        ).to_dict()

    def _forward_progress(event: ProgressEvent) -> None:
        if progress_callback is not None:
            progress_callback(event.to_dict())

    report = process_epub(
        input_path=input_path,
        output_path=output_path,
        options=options,
        progress_callback=_forward_progress if progress_callback is not None else None,
    )
    return report.to_dict()


def build_zip(entries: Sequence[tuple[str, str]], zip_path: str) -> None:
    """Package processed EPUB outputs into one atomic ZIP archive for browser download."""
    target = Path(zip_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".epubslim-zip-{uuid.uuid4().hex}.tmp"
    committed = False
    taken_names: set[str] = set()
    written = 0

    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for output_path_str, raw_name in entries:
                src = Path(output_path_str)
                if not src.is_file():
                    continue
                arcname = raw_name.replace("\\", "/").rsplit("/", 1)[-1] or src.name
                unique_name = deduplicate_filename(arcname, taken_names, case_insensitive=True)
                taken_names.add(normalize_plan_path(unique_name, case_insensitive=True))
                zf.write(src, arcname=unique_name)
                written += 1

        if written == 0:
            raise ValueError("No processed EPUB files available to package.")

        os.replace(tmp_path, target)
        committed = True
    finally:
        if not committed:
            tmp_path.unlink(missing_ok=True)


__all__ = [
    "MAX_FILE_SIZE",
    "build_zip",
    "inspect_upload",
    "list_profiles",
    "run_process",
    "validate_options",
]
