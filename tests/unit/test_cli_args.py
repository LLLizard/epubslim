"""Pure offline unit tests for CLI argument parsing, option resolution, and exit codes."""

from __future__ import annotations

import pytest

from epubslim.cli.__main__ import (
    EXIT_DRM_OR_UNSUPPORTED,
    EXIT_INTERRUPTED,
    EXIT_INVALID_OR_CONFLICT,
    EXIT_OK,
    EXIT_PARTIAL_FAILURE,
    build_parser,
    compute_exit_code_from_codes,
    resolve_cli_options,
)
from epubslim.core.contracts import (
    ContractValidationError,
    DeviceId,
    ErrorCode,
    ImageMode,
    PresetId,
)

pytestmark = pytest.mark.unit


def test_optimize_parser_defaults_and_overrides() -> None:
    parser = build_parser()

    # Defaults for optimize.
    args_default = parser.parse_args(["optimize", "book.epub"])
    opts_default = resolve_cli_options(args_default)
    assert opts_default.device is DeviceId.X4_CLASSIC
    assert opts_default.preset is PresetId.BALANCED
    assert opts_default.images.mode is ImageMode.GRAYSCALE_JPEG
    assert opts_default.images.contrast_boost is True
    assert opts_default.text.enabled is True
    assert opts_default.text.normalize_quotes is False
    assert opts_default.text.fix_punctuation is False
    assert args_default.on_conflict == "fail"
    assert args_default.jobs == 1
    assert args_default.dry_run is False
    assert args_default.as_json is False

    # Passing --preset text_only resolves to strip_all + 100 KB chunking.
    args_text_only = parser.parse_args(["optimize", "book.epub", "--preset", "text_only"])
    opts_text_only = resolve_cli_options(args_text_only)
    assert opts_text_only.preset is PresetId.TEXT_ONLY
    assert opts_text_only.images.mode is ImageMode.STRIP_ALL
    assert opts_text_only.structure.chapter_max_kb == 100

    # Explicit overrides across all option groups.
    args_custom = parser.parse_args(
        [
            "optimize",
            "book.epub",
            "--device",
            "x3",
            "--preset",
            "light_novel",
            "--image-mode",
            "indexed_png_auto",
            "--jpeg-quality",
            "88",
            "--contrast",
            "1.4",
            "--chapter-max-kb",
            "90",
            "--keep-fonts",
            "--no-css-sanitize",
            "--no-linearize-tables",
            "--no-normalize-footnotes",
            "--text-cleanup",
            "--normalize-quotes",
            "--fix-punctuation",
            "--language",
            "it",
            "--filename-template",
            "{series} #{series_index} - {title}",
            "--on-conflict",
            "rename",
            "--jobs",
            "2",
            "--dry-run",
            "--json",
        ]
    )
    opts_custom = resolve_cli_options(args_custom)
    assert opts_custom.device is DeviceId.X3
    assert opts_custom.preset is PresetId.LIGHT_NOVEL
    assert opts_custom.images.mode is ImageMode.INDEXED_PNG_AUTO
    assert opts_custom.images.jpeg_quality == 88
    assert opts_custom.images.contrast_boost is True
    assert opts_custom.images.contrast_factor == pytest.approx(1.4)
    assert opts_custom.structure.split_large_chapters is True
    assert opts_custom.structure.chapter_max_kb == 90
    assert opts_custom.structure.default_language == "it"
    assert opts_custom.css.remove_embedded_fonts is False
    assert opts_custom.css.sanitize_for_small_screen is False
    assert opts_custom.dom.linearize_tables is False
    assert opts_custom.dom.normalize_footnotes is False
    assert opts_custom.text.enabled is True
    assert opts_custom.text.normalize_quotes is True
    assert opts_custom.text.fix_punctuation is True
    assert opts_custom.metadata.filename_format == "custom"
    assert opts_custom.metadata.filename_template == "{series} #{series_index} - {title}"

    # Disable flags.
    args_off = parser.parse_args(
        [
            "optimize",
            "book.epub",
            "--no-contrast",
            "--no-split-chapters",
            "--no-text-cleanup",
        ]
    )
    opts_off = resolve_cli_options(args_off)
    assert opts_off.images.contrast_boost is False
    assert opts_off.structure.split_large_chapters is False
    assert opts_off.text.enabled is False

    # Mutually exclusive and removed flags must fail argparse with SystemExit(2).
    for bad_argv in (
        ["optimize", "a.epub", "--firmware", "stock"],
        ["optimize", "a.epub", "--preset", "crosspoint_balanced"],
        ["optimize", "a.epub", "--output", "x.epub", "--output-dir", "out"],
        ["optimize", "a.epub", "--contrast", "1.3", "--no-contrast"],
        ["optimize", "a.epub", "--chapter-max-kb", "80", "--no-split-chapters"],
        ["optimize", "a.epub", "--text-cleanup", "--no-text-cleanup"],
    ):
        with pytest.raises(SystemExit) as exc_info:
            parser.parse_args(bad_argv)
        assert exc_info.value.code == 2


def test_invalid_cli_options_raise_validation_error() -> None:
    parser = build_parser()

    invalid_cases = [
        ["optimize", "a.epub", "--jpeg-quality", "20"],
        ["optimize", "a.epub", "--jpeg-quality", "99"],
        ["optimize", "a.epub", "--contrast", "0.5"],
        ["optimize", "a.epub", "--contrast", "3.0"],
        ["optimize", "a.epub", "--chapter-max-kb", "5"],
        ["optimize", "a.epub", "--filename-format", "custom"],
        ["optimize", "a.epub", "--filename-template", "{nonexistent_field}"],
    ]
    for argv in invalid_cases:
        args = parser.parse_args(argv)
        with pytest.raises(ContractValidationError):
            resolve_cli_options(args)


def test_exit_code_matrix() -> None:
    assert compute_exit_code_from_codes([ErrorCode.OK, ErrorCode.OK]) == EXIT_OK
    assert compute_exit_code_from_codes([]) == EXIT_OK
    assert (
        compute_exit_code_from_codes([ErrorCode.OK, ErrorCode.CORRUPT_ARCHIVE])
        == EXIT_PARTIAL_FAILURE
    )
    assert (
        compute_exit_code_from_codes([ErrorCode.OK, ErrorCode.DRM_PROTECTED])
        == EXIT_PARTIAL_FAILURE
    )
    assert (
        compute_exit_code_from_codes([ErrorCode.DRM_PROTECTED, ErrorCode.CORRUPT_ARCHIVE])
        == EXIT_PARTIAL_FAILURE
    )
    assert compute_exit_code_from_codes([ErrorCode.DRM_PROTECTED]) == EXIT_DRM_OR_UNSUPPORTED
    assert compute_exit_code_from_codes([ErrorCode.UNSUPPORTED_FORMAT]) == EXIT_DRM_OR_UNSUPPORTED
    assert (
        compute_exit_code_from_codes([ErrorCode.DRM_PROTECTED, ErrorCode.UNSUPPORTED_FORMAT])
        == EXIT_DRM_OR_UNSUPPORTED
    )
    assert (
        compute_exit_code_from_codes([ErrorCode.OK], has_conflict=True) == EXIT_INVALID_OR_CONFLICT
    )
    assert (
        compute_exit_code_from_codes([ErrorCode.OK, ErrorCode.CANCELLED], has_conflict=True)
        == EXIT_INTERRUPTED
    )
