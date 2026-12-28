"""Thin argparse CLI shell over ``epubslim.engine`` and ``epubslim.core``.

Zero domain or optimization rules live here: options are resolved and validated
via ``epubslim.core.profiles`` and ``epubslim.core.planner``, and execution is
delegated to ``epubslim.engine.batch`` and ``epubslim.engine.pipeline``.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from epubslim import __version__
from epubslim.cli.formatting import (
    build_dry_run_payload,
    format_batch_summary_human,
    format_dry_run_human,
    format_inspect_human,
    format_json,
    format_profiles_human,
    format_single_report_human,
)
from epubslim.core.contracts import (
    VALID_FILENAME_FORMATS,
    BatchAction,
    BatchItemResult,
    ConflictPolicy,
    ContractValidationError,
    DeviceId,
    ErrorCode,
    ImageMode,
    InspectionResult,
    PresetId,
    ProcessingOptions,
    ProgressEvent,
)
from epubslim.core.planner import has_conflicts, validate_processing_options
from epubslim.core.profiles import list_profiles_payload, resolve_processing_options
from epubslim.engine.batch import (
    BatchDiscoveryError,
    discover_inputs,
    max_jobs,
    prepare_batch_plan,
    run_batch,
)
from epubslim.engine.pipeline import inspect_epub

EXIT_OK = 0
EXIT_PARTIAL_FAILURE = 1
EXIT_INVALID_OR_CONFLICT = 2
EXIT_DRM_OR_UNSUPPORTED = 3
EXIT_INTERRUPTED = 130

_DRM_OR_UNSUPPORTED_CODES: frozenset[ErrorCode] = frozenset(
    {ErrorCode.DRM_PROTECTED, ErrorCode.UNSUPPORTED_FORMAT}
)


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI argument parser with ``optimize``, ``inspect``, and ``profiles``."""
    parser = argparse.ArgumentParser(
        prog="epubslim",
        description="Deterministic EPUB optimizer for Xteink pocket e-ink readers.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"epubslim {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    # 1. optimize
    opt = subparsers.add_parser(
        "optimize",
        help="Optimize one or more EPUB / .kepub.epub files or directories.",
    )
    opt.add_argument(
        "inputs",
        nargs="+",
        help="One or more .epub/.kepub.epub files or directories (with --recursive).",
    )
    opt.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="Recursively scan input directories for .epub and .kepub.epub files.",
    )

    out_group = opt.add_mutually_exclusive_group()
    out_group.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Write a single input directly to this output .epub path.",
    )
    out_group.add_argument(
        "-d",
        "--output-dir",
        type=Path,
        default=None,
        help="Write optimized .epub files into this destination directory.",
    )
    opt.add_argument(
        "--preserve-tree",
        action="store_true",
        help="Preserve relative subdirectory layout inside --output-dir.",
    )

    opt.add_argument(
        "--device",
        choices=[d.value for d in DeviceId],
        default=DeviceId.X4_CLASSIC.value,
        help="Target reader hardware profile (default: x4_classic).",
    )
    opt.add_argument(
        "--preset",
        choices=[p.value for p in PresetId],
        default=PresetId.BALANCED.value,
        help="Optimization preset (default: balanced).",
    )

    opt.add_argument(
        "--image-mode",
        choices=[m.value for m in ImageMode],
        default=None,
        help="Override image processing mode.",
    )
    opt.add_argument(
        "--jpeg-quality",
        type=int,
        default=None,
        help="JPEG encoding quality (40-95).",
    )

    contrast_group = opt.add_mutually_exclusive_group()
    contrast_group.add_argument(
        "--contrast",
        type=float,
        default=None,
        help="Enable e-ink contrast boost with factor (1.0-2.5).",
    )
    contrast_group.add_argument(
        "--no-contrast",
        action="store_true",
        help="Disable e-ink contrast enhancement.",
    )

    split_group = opt.add_mutually_exclusive_group()
    split_group.add_argument(
        "--chapter-max-kb",
        type=int,
        default=None,
        help="Override oversized chapter split threshold in KB (>= 10).",
    )
    split_group.add_argument(
        "--no-split-chapters",
        action="store_true",
        help="Disable automatic chapter splitting.",
    )

    opt.add_argument(
        "--keep-fonts",
        action="store_true",
        help="Keep embedded font files and @font-face declarations.",
    )
    opt.add_argument(
        "--no-css-sanitize",
        action="store_true",
        help="Disable 4.3-inch small-screen CSS property sanitization.",
    )
    opt.add_argument(
        "--no-linearize-tables",
        action="store_true",
        help="Disable wide HTML table linearization.",
    )
    opt.add_argument(
        "--no-normalize-footnotes",
        action="store_true",
        help="Disable footnote anchor hoisting and normalization.",
    )

    text_group = opt.add_mutually_exclusive_group()
    text_group.add_argument(
        "--text-cleanup",
        dest="text_cleanup",
        action="store_true",
        default=None,
        help="Explicitly enable multilingual text cleanup.",
    )
    text_group.add_argument(
        "--no-text-cleanup",
        dest="text_cleanup",
        action="store_false",
        help="Disable multilingual text cleanup.",
    )
    opt.add_argument(
        "--normalize-quotes",
        action="store_true",
        help="Opt-in: normalize typographic quotation marks.",
    )
    opt.add_argument(
        "--fix-punctuation",
        action="store_true",
        help="Opt-in: normalize punctuation spacing (disabled by default).",
    )

    opt.add_argument(
        "--language",
        type=str,
        default=None,
        help="Fallback BCP-47 language tag when dc:language is missing or invalid.",
    )
    opt.add_argument(
        "--filename-format",
        choices=sorted(VALID_FILENAME_FORMATS),
        default=None,
        help="Output filename format preset (default: author-title).",
    )
    opt.add_argument(
        "--filename-template",
        type=str,
        default=None,
        help="Custom filename template (e.g. '{series} #{series_index} - {title}').",
    )

    opt.add_argument(
        "--on-conflict",
        choices=[p.value for p in ConflictPolicy],
        default=ConflictPolicy.FAIL.value,
        help="Pre-flight conflict policy when outputs already exist (default: fail).",
    )
    opt.add_argument(
        "--jobs",
        type=int,
        default=1,
        help=f"Worker concurrency for batch runs (default: 1, max: {max_jobs()}).",
    )
    opt.add_argument(
        "--dry-run",
        action="store_true",
        help="Run discovery, DRM check, and collision planning without writing files.",
    )
    opt.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit machine-readable JSON to stdout (progress/errors go to stderr).",
    )

    # 2. inspect
    insp = subparsers.add_parser(
        "inspect",
        help="Inspect EPUB metadata, DRM status, and structural diagnostics read-only.",
    )
    insp.add_argument(
        "inputs",
        nargs="+",
        help="One or more .epub/.kepub.epub files or directories (with --recursive).",
    )
    insp.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="Recursively scan input directories for .epub and .kepub.epub files.",
    )
    insp.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit machine-readable JSON to stdout.",
    )

    # 3. profiles
    prof = subparsers.add_parser(
        "profiles",
        help="List supported device profiles and presets.",
    )
    prof.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit machine-readable JSON to stdout.",
    )

    return parser


def resolve_cli_options(args: argparse.Namespace) -> ProcessingOptions:
    """Resolve and validate ``ProcessingOptions`` from parsed ``optimize`` CLI arguments."""
    preset_val: str = args.preset or PresetId.BALANCED.value

    overrides: dict[str, Any] = {}

    images_ov: dict[str, Any] = {}
    if args.image_mode is not None:
        images_ov["mode"] = args.image_mode
    if args.jpeg_quality is not None:
        images_ov["jpeg_quality"] = args.jpeg_quality
    if args.contrast is not None:
        images_ov["contrast_boost"] = True
        images_ov["contrast_factor"] = args.contrast
    elif args.no_contrast:
        images_ov["contrast_boost"] = False
    if images_ov:
        overrides["images"] = images_ov

    css_ov: dict[str, Any] = {}
    if args.keep_fonts:
        css_ov["remove_embedded_fonts"] = False
    if args.no_css_sanitize:
        css_ov["sanitize_for_small_screen"] = False
    if css_ov:
        overrides["css"] = css_ov

    dom_ov: dict[str, Any] = {}
    if args.no_linearize_tables:
        dom_ov["linearize_tables"] = False
    if args.no_normalize_footnotes:
        dom_ov["normalize_footnotes"] = False
    if dom_ov:
        overrides["dom"] = dom_ov

    structure_ov: dict[str, Any] = {}
    if args.chapter_max_kb is not None:
        structure_ov["split_large_chapters"] = True
        structure_ov["chapter_max_kb"] = args.chapter_max_kb
    elif args.no_split_chapters:
        structure_ov["split_large_chapters"] = False
    if args.language is not None:
        structure_ov["default_language"] = args.language
    if structure_ov:
        overrides["structure"] = structure_ov

    text_ov: dict[str, Any] = {}
    if args.text_cleanup is not None:
        text_ov["enabled"] = args.text_cleanup
    if args.normalize_quotes:
        text_ov["normalize_quotes"] = True
    if args.fix_punctuation:
        text_ov["fix_punctuation"] = True
    if text_ov:
        overrides["text"] = text_ov

    metadata_ov: dict[str, Any] = {}
    if args.filename_format is not None:
        metadata_ov["filename_format"] = args.filename_format
    if args.filename_template is not None:
        metadata_ov["filename_template"] = args.filename_template
        if args.filename_format is None:
            metadata_ov["filename_format"] = "custom"
    if metadata_ov:
        overrides["metadata"] = metadata_ov

    options = resolve_processing_options(
        preset=preset_val,
        device=args.device,
        overrides=overrides or None,
    )
    validate_processing_options(options)
    return options


def compute_exit_code_from_codes(
    error_codes: Sequence[ErrorCode],
    *,
    has_conflict: bool = False,
) -> int:
    """Map structured result error codes to canonical CLI exit codes (0/1/2/3/130)."""
    if any(code is ErrorCode.CANCELLED for code in error_codes):
        return EXIT_INTERRUPTED
    if has_conflict:
        return EXIT_INVALID_OR_CONFLICT

    failed = [code for code in error_codes if code is not ErrorCode.OK]
    if not failed:
        return EXIT_OK
    if (
        error_codes
        and len(failed) == len(error_codes)
        and all(code in _DRM_OR_UNSUPPORTED_CODES for code in failed)
    ):
        return EXIT_DRM_OR_UNSUPPORTED
    return EXIT_PARTIAL_FAILURE


def compute_batch_exit_code(
    results: Sequence[BatchItemResult],
    *,
    has_conflict: bool = False,
) -> int:
    """Compute canonical CLI exit code from batch execution or pre-flight results."""
    return compute_exit_code_from_codes(
        [item.error_code for item in results],
        has_conflict=has_conflict,
    )


def _emit_cli_error(message: str, *, as_json: bool, error_code: ErrorCode) -> None:
    if as_json:
        print(
            format_json(
                {
                    "success": False,
                    "error_code": error_code.value,
                    "error_message": message,
                }
            )
        )
    print(f"error: {message}", file=sys.stderr)


def _handle_profiles(args: argparse.Namespace) -> int:
    payload = list_profiles_payload()
    if args.as_json:
        print(format_json(payload))
    else:
        print(format_profiles_human(payload))
    return EXIT_OK


def _handle_inspect(args: argparse.Namespace) -> int:
    single_file_input = len(args.inputs) == 1 and Path(args.inputs[0]).is_file()
    discovered = discover_inputs(args.inputs, recursive=args.recursive)
    results: list[InspectionResult] = [
        inspect_epub(item.input_path, include_cover_b64=False) for item in discovered
    ]

    if args.as_json:
        if single_file_input and len(results) == 1:
            print(format_json(results[0].to_dict()))
        else:
            print(
                format_json(
                    {
                        "total": len(results),
                        "results": [res.to_dict() for res in results],
                    }
                )
            )
    else:
        print(format_inspect_human(results))

    return compute_exit_code_from_codes([res.error_code for res in results])


def _handle_optimize(args: argparse.Namespace) -> int:
    if isinstance(args.jobs, bool) or args.jobs < 1:
        raise BatchDiscoveryError(f"--jobs must be a positive integer, got {args.jobs!r}")

    options = resolve_cli_options(args)
    single_file_input = len(args.inputs) == 1 and Path(args.inputs[0]).is_file()
    discovered = discover_inputs(args.inputs, recursive=args.recursive)
    policy = ConflictPolicy(args.on_conflict)

    preflight = prepare_batch_plan(
        discovered,
        options,
        output_file=args.output,
        output_dir=args.output_dir,
        preserve_tree=args.preserve_tree,
        policy=policy,
    )

    conflict_found = has_conflicts(preflight.plan)
    if args.dry_run:
        if args.as_json:
            print(format_json(build_dry_run_payload(preflight)))
        else:
            print(format_dry_run_human(preflight))

        preflight_codes: list[ErrorCode] = [
            err.error_code for err in preflight.preflight_errors
        ] + [ErrorCode.OK for _ in preflight.plan.entries]
        return compute_exit_code_from_codes(preflight_codes, has_conflict=conflict_found)

    def _progress(input_label: str, event: ProgressEvent) -> None:
        name = Path(input_label).name
        print(f"[{event.percent:3d}%] {name}: {event.message}", file=sys.stderr)

    exec_result = run_batch(
        preflight,
        options,
        jobs=args.jobs,
        progress_callback=_progress,
    )

    is_single_report = (
        single_file_input
        and exec_result.single_report is not None
        and len(exec_result.summary.results) == 1
        and exec_result.summary.results[0].action is not BatchAction.SKIP
    )

    if args.as_json:
        if is_single_report and exec_result.single_report is not None:
            print(format_json(exec_result.single_report.to_dict()))
        else:
            print(format_json(exec_result.summary.to_dict()))
    else:
        if is_single_report and exec_result.single_report is not None:
            out_path = exec_result.summary.results[0].output_path
            print(format_single_report_human(exec_result.single_report, output_path=out_path))
        else:
            print(format_batch_summary_human(exec_result.summary))

    return compute_batch_exit_code(
        exec_result.summary.results,
        has_conflict=conflict_found,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the epubslim CLI and return a canonical exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return EXIT_OK

    as_json = bool(getattr(args, "as_json", False))
    try:
        if args.command == "profiles":
            return _handle_profiles(args)
        if args.command == "inspect":
            return _handle_inspect(args)
        if args.command == "optimize":
            return _handle_optimize(args)
        parser.print_help()
        return EXIT_INVALID_OR_CONFLICT
    except (ContractValidationError, BatchDiscoveryError) as exc:
        err_code = (
            exc.error_code if isinstance(exc, BatchDiscoveryError) else ErrorCode.INVALID_OPTIONS
        )
        _emit_cli_error(str(exc), as_json=as_json, error_code=err_code)
        return EXIT_INVALID_OR_CONFLICT
    except KeyboardInterrupt:
        print("Interrupted by user; temporary files cleaned up.", file=sys.stderr)
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    raise SystemExit(main())
