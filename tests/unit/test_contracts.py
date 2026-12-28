"""Pure offline unit tests for epubslim.core.contracts."""

from __future__ import annotations

import json
from typing import Any

import pytest

from epubslim.core.contracts import (
    BatchAction,
    BatchItemResult,
    BatchPlan,
    BatchPlanEntry,
    BatchSummary,
    BookDiagnostics,
    BookMetadata,
    ConflictPolicy,
    ContractValidationError,
    CssOptions,
    DeviceId,
    DeviceProfile,
    DomOptions,
    ErrorCode,
    ImageMode,
    ImageOptions,
    InspectionResult,
    MetadataOptions,
    OptimizationReport,
    OptimizationStats,
    PresetId,
    ProcessingOptions,
    ProgressEvent,
    StructureOptions,
    TextCleanOptions,
    TextFixStats,
)


def _json_roundtrip(payload: dict[str, Any]) -> dict[str, Any]:
    raw = json.dumps(payload, ensure_ascii=False)
    decoded = json.loads(raw)
    assert isinstance(decoded, dict)
    return decoded


@pytest.mark.unit
def test_all_contracts_json_roundtrip() -> None:
    profile = DeviceProfile(
        id=DeviceId.X4_CLASSIC,
        label="Xteink X4 Classic",
        width=480,
        height=800,
        max_dimension=1024,
        gray_levels=(0, 85, 170, 255),
        default_chapter_max_kb=120,
    )
    assert DeviceProfile.from_dict(_json_roundtrip(profile.to_dict())) == profile

    options = ProcessingOptions(
        device=DeviceId.X3,
        preset=PresetId.CUSTOM,
        images=ImageOptions(
            mode=ImageMode.INDEXED_PNG_AUTO,
            contrast_boost=True,
            contrast_factor=1.35,
            jpeg_quality=85,
            skip_small_baseline_jpeg=False,
            small_jpeg_max_kb=32,
            rasterize_inline_svg=True,
            remove_orphan_images=True,
            light_novel_mode=True,
            light_novel_rotate_left=False,
            generate_missing_cover=False,
        ),
        css=CssOptions(remove_embedded_fonts=False, strip_colors=False),
        dom=DomOptions(chapter_page_breaks=True, linearize_tables=False),
        structure=StructureOptions(
            split_large_chapters=True,
            chapter_max_kb=90,
            default_language="it",
        ),
        text=TextCleanOptions(fix_punctuation=True, normalize_quotes=True),
        metadata=MetadataOptions(
            clean_store_metadata=True,
            filename_format="custom",
            filename_template="{series} #{series_index} - {title}",
            edits={
                "title": "Il nome della rosa",
                "author": "Umberto Eco",
                "language": "it",
                "series": "Classici",
                "series_index": "1",
            },
        ),
        original_filename="romanzo.kepub.epub",
    )
    assert ProcessingOptions.from_dict(_json_roundtrip(options.to_dict())) == options

    inspection = InspectionResult(
        filename="libro.kepub.epub",
        file_size=123456,
        is_kepub=True,
        has_drm=False,
        metadata=BookMetadata(
            title="Città invisibili",
            author="Italo Calvino",
            series=None,
            series_index=None,
            year="1972",
            language="it",
            cover_href="images/cover.jpg",
            cover_data_b64="AAAA",
        ),
        diagnostics=BookDiagnostics(
            chapter_count=12,
            max_chapter_kb=145.5,
            image_count=4,
            font_count=2,
            has_toc_ncx=True,
            has_nav_xhtml=True,
        ),
        error_code=ErrorCode.OK,
        error_message=None,
    )
    assert InspectionResult.from_dict(_json_roundtrip(inspection.to_dict())) == inspection

    event = ProgressEvent(step_id="images", percent=65, message="Optimizing 4 images")
    assert ProgressEvent.from_dict(_json_roundtrip(event.to_dict())) == event

    report = OptimizationReport(
        success=True,
        error_code=ErrorCode.OK,
        error_message=None,
        original_size=500000,
        optimized_size=180000,
        output_filename="Calvino - Citta invisibili.epub",
        stats=OptimizationStats(
            images_converted=3,
            images_skipped=1,
            fonts_removed=2,
            chapters_split=1,
            spans_unwrapped=42,
            toc_status="synced",
            toc_repaired_links=2,
            cover_generated=False,
            cover_registered=True,
            text_fixes=TextFixStats(encoding_fixes=5, whitespace_fixes=8, unicode_normalizations=3),
            zip_stored_media_count=4,
        ),
        warnings=["Kept complex vector SVG in ch02.xhtml"],
    )
    assert OptimizationReport.from_dict(_json_roundtrip(report.to_dict())) == report

    plan = BatchPlan(
        policy=ConflictPolicy.RENAME,
        entries=[
            BatchPlanEntry(
                input_path="in/a.epub",
                planned_output_path="out/a (1).epub",
                action=BatchAction.RENAME,
            )
        ],
    )
    assert BatchPlan.from_dict(_json_roundtrip(plan.to_dict())) == plan

    summary = BatchSummary(
        total=2,
        succeeded=1,
        failed=0,
        skipped=1,
        total_bytes_saved=320000,
        results=[
            BatchItemResult(
                input_path="in/a.epub",
                output_path="out/a.epub",
                action=BatchAction.PROCESS,
                success=True,
                error_code=ErrorCode.OK,
                original_size=500000,
                optimized_size=180000,
            ),
            BatchItemResult(
                input_path="in/b.epub",
                output_path=None,
                action=BatchAction.SKIP,
                success=True,
                error_code=ErrorCode.OUTPUT_COLLISION,
                error_message="Skipped existing output",
            ),
        ],
    )
    assert BatchSummary.from_dict(_json_roundtrip(summary.to_dict())) == summary


@pytest.mark.unit
def test_safe_defaults_match_spec() -> None:
    opts = ProcessingOptions()
    assert opts.device is DeviceId.X4_CLASSIC
    assert opts.preset is PresetId.BALANCED
    assert opts.images.mode is ImageMode.GRAYSCALE_JPEG
    assert opts.images.contrast_factor == 1.25
    assert opts.images.jpeg_quality == 80
    assert opts.images.skip_small_baseline_jpeg is True
    assert opts.images.small_jpeg_max_kb == 40
    assert opts.images.light_novel_mode is False
    assert opts.dom.chapter_page_breaks is False
    assert opts.dom.clean_kepub_spans is True
    assert opts.structure.chapter_max_kb is None
    assert opts.structure.store_compressed_media_uncompressed is True
    assert opts.text.enabled is True
    assert opts.text.fix_encoding is True
    assert opts.text.normalize_quotes is False
    assert opts.text.fix_punctuation is False
    assert opts.text.normalize_unicode is True
    assert opts.metadata.filename_format == "author-title"


@pytest.mark.unit
def test_strict_validation_rejects_unknown_fields_and_invalid_ranges() -> None:
    with pytest.raises(ContractValidationError, match="unknown field"):
        ProcessingOptions.from_dict({"unknown_flag": True})

    with pytest.raises(ContractValidationError, match="unknown field"):
        ProcessingOptions.from_dict({"firmware": "crosspoint"})

    with pytest.raises(ContractValidationError, match="unknown field"):
        DeviceProfile.from_dict(
            {
                "id": "x4_classic",
                "label": "Xteink X4 Classic",
                "width": 480,
                "height": 800,
                "supports_stock_images": False,
            }
        )

    with pytest.raises(ContractValidationError, match="unknown field"):
        ImageOptions.from_dict({"dither": True})

    with pytest.raises(ContractValidationError, match="unknown key"):
        MetadataOptions.from_dict({"edits": {"isbn": "123"}})

    with pytest.raises(ContractValidationError, match="filename_format"):
        MetadataOptions(filename_format="invalid-format")

    with pytest.raises(ContractValidationError, match="jpeg_quality"):
        ImageOptions(jpeg_quality=39)

    with pytest.raises(ContractValidationError, match="jpeg_quality"):
        ImageOptions(jpeg_quality=96)

    with pytest.raises(ContractValidationError, match="contrast_factor"):
        ImageOptions(contrast_factor=0.9)

    with pytest.raises(ContractValidationError, match="contrast_factor"):
        ImageOptions(contrast_factor=2.6)

    with pytest.raises(ContractValidationError, match="integer"):
        ImageOptions.from_dict({"jpeg_quality": True})

    with pytest.raises(ContractValidationError, match="percent"):
        ProgressEvent(step_id="parse", percent=101, message="overflow")

    with pytest.raises(ContractValidationError, match="Invalid device"):
        ProcessingOptions.from_dict({"device": "kindle_oasis"})

    with pytest.raises(ContractValidationError, match="chapter_max_kb"):
        StructureOptions(chapter_max_kb=5)
