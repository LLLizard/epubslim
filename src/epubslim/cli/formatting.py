"""Thin human-readable and JSON formatters for the epubslim CLI."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from epubslim.core.contracts import (
    BatchAction,
    BatchSummary,
    ErrorCode,
    InspectionResult,
    OptimizationReport,
)
from epubslim.core.planner import has_conflicts
from epubslim.engine.batch import BatchPreflight


def format_json(payload: Any) -> str:
    """Serialize a JSON-compatible payload cleanly with UTF-8 preservation."""
    return json.dumps(payload, indent=2, ensure_ascii=False)


def _format_bytes(num_bytes: int) -> str:
    sign = "-" if num_bytes < 0 else ""
    value = abs(num_bytes)
    if value < 1024:
        return f"{sign}{value} B"
    if value < 1024 * 1024:
        return f"{sign}{value / 1024:.1f} KB"
    return f"{sign}{value / (1024 * 1024):.2f} MB"


def format_profiles_human(payload: dict[str, Any]) -> str:
    """Format the ``profiles`` catalog payload for terminal output."""
    lines: list[str] = ["Devices:"]
    default_device = payload.get("default_device")
    for dev in payload.get("devices", []):
        marker = " (default)" if dev["id"] == default_device else ""
        lines.append(
            f"  - {dev['id']}: {dev['label']} ({dev['width']}x{dev['height']}, "
            f"default chapter split {dev['default_chapter_max_kb']} KB){marker}"
        )

    lines.append("")
    lines.append("Presets:")
    default_preset = payload.get("default_preset")
    for preset in payload.get("presets", []):
        marker = " (default)" if preset["id"] == default_preset else ""
        opts = preset.get("options", {})
        img_mode = opts.get("images", {}).get("mode", "")
        lines.append(f"  - {preset['id']}{marker}: {preset['label']} [images={img_mode}]")
        lines.append(f"    {preset['description']}")
    return "\n".join(lines)


def format_inspect_human(results: Sequence[InspectionResult]) -> str:
    """Format one or more ``InspectionResult`` objects for terminal output."""
    blocks: list[str] = []
    for res in results:
        lines: list[str] = [f"File: {res.filename} ({_format_bytes(res.file_size)})"]
        if res.error_code is not ErrorCode.OK:
            lines.append(f"  Status: ERROR [{res.error_code.value}] {res.error_message or ''}")
        else:
            lines.append("  Status: OK")
        flags: list[str] = []
        if res.is_kepub:
            flags.append("kepub")
        if res.has_drm:
            flags.append("DRM")
        if flags:
            lines.append(f"  Flags: {', '.join(flags)}")
        meta = res.metadata
        if any((meta.title, meta.author, meta.language, meta.series)):
            lines.append(
                f"  Metadata: title={meta.title or '-'} | author={meta.author or '-'} | "
                f"lang={meta.language or '-'}"
            )
            if meta.series:
                idx = f" #{meta.series_index}" if meta.series_index else ""
                lines.append(f"  Series: {meta.series}{idx}")
        diag = res.diagnostics
        lines.append(
            f"  Structure: chapters={diag.chapter_count} (max {diag.max_chapter_kb:.1f} KB), "
            f"images={diag.image_count}, fonts={diag.font_count}, "
            f"toc_ncx={diag.has_toc_ncx}, nav_xhtml={diag.has_nav_xhtml}"
        )
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def build_dry_run_payload(preflight: BatchPreflight) -> dict[str, Any]:
    """Build the canonical JSON-serializable payload for ``optimize --dry-run``."""
    return {
        "dry_run": True,
        "plan": preflight.plan.to_dict(),
        "errors": [err.to_dict() for err in preflight.preflight_errors],
        "has_conflicts": has_conflicts(preflight.plan),
    }


def format_dry_run_human(preflight: BatchPreflight) -> str:
    """Format a dry-run pre-flight plan for terminal output."""
    lines: list[str] = [f"Dry-run plan (policy={preflight.plan.policy.value}):"]
    for entry in preflight.plan.entries:
        lines.append(
            f"  [{entry.action.value.upper()}] {entry.input_path} -> {entry.planned_output_path}"
        )
    for err in preflight.preflight_errors:
        lines.append(
            f"  [ERROR:{err.error_code.value}] {err.input_path}: {err.error_message or ''}"
        )
    if has_conflicts(preflight.plan):
        lines.append(
            "Conflicts detected: resolve or re-run with --on-conflict skip|overwrite|rename."
        )
    return "\n".join(lines)


def format_single_report_human(
    report: OptimizationReport,
    *,
    output_path: str | None = None,
) -> str:
    """Format a single-book ``OptimizationReport`` for terminal output."""
    if not report.success:
        msg = report.error_message or "Optimization failed"
        return f"FAILED [{report.error_code.value}]: {msg}"

    saved = report.original_size - report.optimized_size
    pct = (saved / report.original_size * 100.0) if report.original_size > 0 else 0.0
    target = output_path or report.output_filename
    stats = report.stats
    lines = [
        f"OK: {target}",
        (
            f"  Size: {_format_bytes(report.original_size)} -> "
            f"{_format_bytes(report.optimized_size)} "
            f"({_format_bytes(saved)}, {pct:.1f}% saved)"
        ),
        (
            f"  Transforms: images(conv={stats.images_converted}, skip={stats.images_skipped}, "
            f"strip={stats.images_stripped}, split={stats.images_split}), "
            f"fonts_removed={stats.fonts_removed}, chapters_split={stats.chapters_split}, "
            f"toc={stats.toc_status}"
        ),
    ]
    if report.warnings:
        lines.append(f"  Warnings: {'; '.join(report.warnings)}")
    return "\n".join(lines)


def format_batch_summary_human(summary: BatchSummary) -> str:
    """Format a ``BatchSummary`` for terminal output."""
    lines: list[str] = [
        (
            f"Batch complete: total={summary.total}, succeeded={summary.succeeded}, "
            f"skipped={summary.skipped}, failed={summary.failed}, "
            f"saved={_format_bytes(summary.total_bytes_saved)}"
        )
    ]
    for item in summary.results:
        if item.action is BatchAction.SKIP:
            lines.append(f"  [SKIP] {item.input_path} -> {item.output_path or ''}")
        elif item.success:
            saved = item.original_size - item.optimized_size
            lines.append(
                f"  [OK:{item.action.value}] {item.input_path} -> {item.output_path or ''} "
                f"({_format_bytes(saved)} saved)"
            )
        else:
            lines.append(
                f"  [FAIL:{item.error_code.value}] {item.input_path}: {item.error_message or ''}"
            )
    return "\n".join(lines)


__all__ = [
    "build_dry_run_payload",
    "format_batch_summary_human",
    "format_dry_run_human",
    "format_inspect_human",
    "format_json",
    "format_profiles_human",
    "format_single_report_human",
]
