"""Local CLI batch discovery, pre-flight conflict planning, and optional multiprocessing.

Strictly isolated from ``epubslim.core`` and ``epubslim.web`` so Pyodide bundles
never import ``multiprocessing`` or ``concurrent.futures.ProcessPoolExecutor``.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from epubslim.core.contracts import (
    BatchAction,
    BatchItemResult,
    BatchPlan,
    BatchPlanEntry,
    BatchSummary,
    ConflictPolicy,
    ErrorCode,
    InspectionResult,
    OptimizationReport,
    ProcessingOptions,
    ProgressEvent,
)
from epubslim.core.metadata import (
    format_output_filename,
    merge_metadata_snapshot,
    normalize_language_tag,
)
from epubslim.core.planner import has_conflicts, plan_batch, validate_processing_options
from epubslim.engine.container import is_supported_epub_filename
from epubslim.engine.pipeline import inspect_epub, process_epub

MAX_WORKER_CAP = 8


class BatchDiscoveryError(ValueError):
    """Raised when CLI input discovery or output routing arguments are invalid."""

    def __init__(self, message: str, *, error_code: ErrorCode = ErrorCode.INVALID_OPTIONS) -> None:
        super().__init__(message)
        self.error_code = error_code


@dataclass(frozen=True)
class DiscoveredInput:
    """A single discovered input path together with its tree-relative parent directory."""

    input_path: Path
    rel_parent: Path = Path(".")


@dataclass
class BatchPreflight:
    """Result of read-only pre-flight inspection and deterministic conflict planning."""

    plan: BatchPlan
    ordered_inputs: list[str] = field(default_factory=list)
    inspections: dict[str, InspectionResult] = field(default_factory=dict)
    preflight_errors: list[BatchItemResult] = field(default_factory=list)


@dataclass
class BatchExecutionResult:
    """Structured outcome of executing a pre-flighted optimization batch."""

    summary: BatchSummary
    single_report: OptimizationReport | None
    plan: BatchPlan


def max_jobs() -> int:
    """Return the maximum allowed worker concurrency: ``min(os.cpu_count(), 8)``."""
    return max(1, min(os.cpu_count() or 1, MAX_WORKER_CAP))


def discover_inputs(
    inputs: Sequence[str | Path],
    *,
    recursive: bool = False,
) -> list[DiscoveredInput]:
    """Resolve input files and (when ``recursive=True``) directories deterministically."""
    if not inputs:
        raise BatchDiscoveryError("At least one input file or directory is required.")

    discovered: list[DiscoveredInput] = []
    seen: set[Path] = set()

    for raw in inputs:
        path = Path(raw)
        if not path.exists():
            raise BatchDiscoveryError(f"Input path does not exist: {path}")

        if path.is_dir():
            if not recursive:
                raise BatchDiscoveryError(
                    f"Input path is a directory (pass --recursive to scan directories): {path}"
                )
            candidates = [
                candidate
                for candidate in path.rglob("*")
                if candidate.is_file() and is_supported_epub_filename(candidate.name)
            ]
            candidates.sort(
                key=lambda item: (
                    item.relative_to(path).as_posix().casefold(),
                    item.relative_to(path).as_posix(),
                )
            )
            for candidate in candidates:
                resolved = candidate.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                rel_parent = candidate.parent.relative_to(path)
                discovered.append(DiscoveredInput(input_path=resolved, rel_parent=rel_parent))
        elif path.is_file():
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            discovered.append(DiscoveredInput(input_path=resolved, rel_parent=Path(".")))
        else:
            raise BatchDiscoveryError(f"Unsupported input path type: {path}")

    if not discovered:
        raise BatchDiscoveryError("No .epub or .kepub.epub files found in the specified input(s).")

    return discovered


def _compute_planned_filename(
    inspected: InspectionResult,
    options: ProcessingOptions,
    original_name: str,
) -> str:
    """Mirror Step 4/12 metadata + language normalization for deterministic pre-flight names."""
    final_meta = merge_metadata_snapshot(inspected.metadata, options.metadata.edits)
    if options.structure.normalize_language:
        normalized: str | None = None
        if final_meta.language:
            normalized = normalize_language_tag(final_meta.language)
        if normalized is None and options.structure.default_language:
            normalized = normalize_language_tag(options.structure.default_language)
        if normalized is not None:
            final_meta.language = normalized
    return format_output_filename(
        final_meta,
        filename_format=options.metadata.filename_format,
        template=options.metadata.filename_template,
        original_filename=original_name,
    )


def _scan_existing_files_in_dirs(dirs: Sequence[Path]) -> list[str]:
    """List existing files in target destination directories so rename/fail sees all collisions."""
    existing: list[str] = []
    seen_dirs: set[Path] = set()
    for directory in dirs:
        resolved_dir = directory.resolve()
        if resolved_dir in seen_dirs:
            continue
        seen_dirs.add(resolved_dir)
        if not resolved_dir.is_dir():
            continue
        try:
            for child in sorted(resolved_dir.iterdir(), key=lambda p: p.name.casefold()):
                if child.is_file():
                    existing.append(str(child.resolve()))
        except OSError:
            continue
    return existing


def prepare_batch_plan(
    discovered: Sequence[DiscoveredInput],
    options: ProcessingOptions,
    *,
    output_file: Path | None = None,
    output_dir: Path | None = None,
    preserve_tree: bool = False,
    policy: ConflictPolicy = ConflictPolicy.FAIL,
) -> BatchPreflight:
    """Run read-only pre-flight inspection and deterministic conflict planning."""
    validate_processing_options(options)

    if output_file is not None and output_dir is not None:
        raise BatchDiscoveryError("--output and --output-dir cannot be used together.")
    if output_file is not None and len(discovered) != 1:
        raise BatchDiscoveryError("--output can only be used with a single input file.")
    if preserve_tree and output_dir is None:
        raise BatchDiscoveryError("--preserve-tree requires --output-dir.")

    ordered_inputs: list[str] = []
    inspections: dict[str, InspectionResult] = {}
    preflight_errors: list[BatchItemResult] = []
    valid_pairs: list[tuple[str, str]] = []
    target_dirs: list[Path] = []

    for item in discovered:
        in_path = item.input_path.resolve()
        in_str = str(in_path)
        ordered_inputs.append(in_str)

        inspected = inspect_epub(in_path, include_cover_b64=False)
        inspections[in_str] = inspected

        if inspected.error_code is not ErrorCode.OK:
            preflight_errors.append(
                BatchItemResult(
                    input_path=in_str,
                    output_path=None,
                    action=BatchAction.PROCESS,
                    success=False,
                    error_code=inspected.error_code,
                    error_message=inspected.error_message,
                    original_size=inspected.file_size,
                    optimized_size=0,
                )
            )
            continue

        if output_file is not None:
            candidate_out = output_file.resolve()
        else:
            formatted = _compute_planned_filename(inspected, options, in_path.name)
            if output_dir is not None:
                dest_dir = (
                    (output_dir / item.rel_parent).resolve()
                    if preserve_tree
                    else output_dir.resolve()
                )
            else:
                dest_dir = (in_path.parent / "optimized").resolve()
            candidate_out = dest_dir / formatted

        target_dirs.append(candidate_out.parent)
        valid_pairs.append((in_str, str(candidate_out)))

    existing_outputs = _scan_existing_files_in_dirs(target_dirs)
    plan = plan_batch(
        valid_pairs,
        existing_outputs=existing_outputs,
        policy=policy,
        case_insensitive=True,
    )
    return BatchPreflight(
        plan=plan,
        ordered_inputs=ordered_inputs,
        inspections=inspections,
        preflight_errors=preflight_errors,
    )


def _worker_process_entry(
    input_path_str: str,
    output_path_str: str,
    action_value: str,
    options_dict: dict[str, Any],
) -> dict[str, Any]:
    """Top-level picklable worker invoked by ``ProcessPoolExecutor``."""
    opts = ProcessingOptions.from_dict(options_dict)
    opts.original_filename = Path(input_path_str).name
    report = process_epub(Path(input_path_str), Path(output_path_str), opts)
    return {
        "input_path": input_path_str,
        "output_path": output_path_str,
        "action": action_value,
        "report": report.to_dict(),
    }


def _item_result_from_report(
    entry: BatchPlanEntry,
    report: OptimizationReport,
) -> BatchItemResult:
    return BatchItemResult(
        input_path=entry.input_path,
        output_path=entry.planned_output_path if report.success else None,
        action=entry.action,
        success=report.success,
        error_code=report.error_code,
        error_message=report.error_message,
        original_size=report.original_size,
        optimized_size=report.optimized_size if report.success else 0,
    )


def _build_summary(results: list[BatchItemResult]) -> BatchSummary:
    succeeded = sum(1 for item in results if item.success and item.action is not BatchAction.SKIP)
    skipped = sum(1 for item in results if item.action is BatchAction.SKIP)
    failed = sum(1 for item in results if not item.success)
    bytes_saved = sum(
        item.original_size - item.optimized_size
        for item in results
        if item.success and item.action is not BatchAction.SKIP
    )
    return BatchSummary(
        total=len(results),
        succeeded=succeeded,
        failed=failed,
        skipped=skipped,
        total_bytes_saved=bytes_saved,
        results=results,
    )


def run_batch(
    preflight: BatchPreflight,
    options: ProcessingOptions,
    *,
    jobs: int = 1,
    progress_callback: Callable[[str, ProgressEvent], None] | None = None,
) -> BatchExecutionResult:
    """Execute a pre-flighted batch plan sequentially (``jobs=1``) or in a worker pool."""
    if isinstance(jobs, bool) or jobs < 1:
        raise BatchDiscoveryError(f"--jobs must be a positive integer, got {jobs!r}")

    effective_jobs = min(jobs, max_jobs())
    results_by_input: dict[str, BatchItemResult] = {
        err.input_path: err for err in preflight.preflight_errors
    }

    # Pre-flight conflicts under `fail` (or in-place collision) abort before writing any files.
    if has_conflicts(preflight.plan):
        for entry in preflight.plan.entries:
            if entry.action is BatchAction.CONFLICT:
                results_by_input[entry.input_path] = BatchItemResult(
                    input_path=entry.input_path,
                    output_path=entry.planned_output_path,
                    action=BatchAction.CONFLICT,
                    success=False,
                    error_code=ErrorCode.OUTPUT_COLLISION,
                    error_message=(
                        f"Output conflict at {entry.planned_output_path} "
                        "(use --on-conflict skip|overwrite|rename)"
                    ),
                )
            else:
                results_by_input[entry.input_path] = BatchItemResult(
                    input_path=entry.input_path,
                    output_path=entry.planned_output_path,
                    action=entry.action,
                    success=False,
                    error_code=ErrorCode.OUTPUT_COLLISION,
                    error_message="Batch aborted due to unresolved pre-flight output conflict",
                )
        ordered = [results_by_input[path] for path in preflight.ordered_inputs]
        summary = _build_summary(ordered)
        single_conflict: OptimizationReport | None = None
        if len(ordered) == 1:
            only = ordered[0]
            single_conflict = OptimizationReport(
                success=False,
                error_code=only.error_code,
                error_message=only.error_message,
                original_size=only.original_size,
            )
        return BatchExecutionResult(
            summary=summary,
            single_report=single_conflict,
            plan=preflight.plan,
        )

    runnable: list[BatchPlanEntry] = []
    for entry in preflight.plan.entries:
        if entry.action is BatchAction.SKIP:
            insp = preflight.inspections.get(entry.input_path)
            results_by_input[entry.input_path] = BatchItemResult(
                input_path=entry.input_path,
                output_path=entry.planned_output_path,
                action=BatchAction.SKIP,
                success=True,
                error_code=ErrorCode.OK,
                error_message=None,
                original_size=insp.file_size if insp is not None else 0,
                optimized_size=0,
            )
        else:
            runnable.append(entry)

    single_report: OptimizationReport | None = None
    base_options_dict = options.to_dict()

    if len(preflight.ordered_inputs) == 1 and len(preflight.preflight_errors) == 1:
        err = preflight.preflight_errors[0]
        single_report = OptimizationReport(
            success=False,
            error_code=err.error_code,
            error_message=err.error_message,
            original_size=err.original_size,
        )

    if effective_jobs == 1 or len(runnable) <= 1:
        for entry in runnable:
            entry_opts = ProcessingOptions.from_dict(base_options_dict)
            entry_opts.original_filename = Path(entry.input_path).name

            cb: Callable[[ProgressEvent], None] | None = None
            if progress_callback is not None:
                in_label = entry.input_path

                def _forward(
                    event: ProgressEvent,
                    _label: str = in_label,
                    _cb: Callable[[str, ProgressEvent], None] = progress_callback,
                ) -> None:
                    _cb(_label, event)

                cb = _forward

            report = process_epub(
                Path(entry.input_path),
                Path(entry.planned_output_path),
                entry_opts,
                progress_callback=cb,
            )
            results_by_input[entry.input_path] = _item_result_from_report(entry, report)
            if len(preflight.ordered_inputs) == 1:
                single_report = report
            if report.error_code is ErrorCode.CANCELLED:
                raise KeyboardInterrupt("Processing cancelled by user")
    else:
        executor = ProcessPoolExecutor(max_workers=effective_jobs)
        try:
            future_map: list[tuple[BatchPlanEntry, Future[dict[str, Any]]]] = []
            for entry in runnable:
                fut = executor.submit(
                    _worker_process_entry,
                    entry.input_path,
                    entry.planned_output_path,
                    entry.action.value,
                    base_options_dict,
                )
                future_map.append((entry, fut))

            for entry, fut in future_map:
                try:
                    payload = fut.result()
                    report = OptimizationReport.from_dict(payload["report"])
                    results_by_input[entry.input_path] = _item_result_from_report(entry, report)
                    if progress_callback is not None:
                        status_msg = (
                            "Optimization complete"
                            if report.success
                            else (report.error_message or report.error_code.value)
                        )
                        progress_callback(
                            entry.input_path,
                            ProgressEvent(step_id="done", percent=100, message=status_msg),
                        )
                except KeyboardInterrupt:
                    raise
                except Exception as exc:
                    insp = preflight.inspections.get(entry.input_path)
                    results_by_input[entry.input_path] = BatchItemResult(
                        input_path=entry.input_path,
                        output_path=None,
                        action=entry.action,
                        success=False,
                        error_code=ErrorCode.INTERNAL_ERROR,
                        error_message=f"Worker failure: {exc}",
                        original_size=insp.file_size if insp is not None else 0,
                        optimized_size=0,
                    )
        except KeyboardInterrupt:
            executor.shutdown(wait=False, cancel_futures=True)
            raise
        else:
            executor.shutdown(wait=True)

    ordered_results = [results_by_input[path] for path in preflight.ordered_inputs]
    summary = _build_summary(ordered_results)
    return BatchExecutionResult(
        summary=summary,
        single_report=single_report,
        plan=preflight.plan,
    )


__all__ = [
    "MAX_WORKER_CAP",
    "BatchDiscoveryError",
    "BatchExecutionResult",
    "BatchPreflight",
    "DiscoveredInput",
    "discover_inputs",
    "max_jobs",
    "prepare_batch_plan",
    "run_batch",
]
