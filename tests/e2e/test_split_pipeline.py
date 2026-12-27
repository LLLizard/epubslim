"""End-to-end tests for Sprint 3 S3-02 Light Novel double-page split & chapter splitting."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PIL import Image
from tests.testkit import (
    assert_image_dimensions_within,
    assert_jpeg_is_baseline_sof0,
    assert_opf_manifest_and_spine_valid,
    assert_toc_targets_resolve,
    assert_valid_epub_zip,
    assert_valid_xhtml_documents,
    build_light_novel_spread_epub,
    build_oversized_chapter_epub,
)

from epubslim.core.chapter_splitter import HARD_CAP_RATIO
from epubslim.core.contracts import (
    DeviceId,
    ErrorCode,
    PresetId,
    ProcessingOptions,
    ProgressEvent,
    StructureOptions,
)
from epubslim.core.profiles import get_device_profile, resolve_processing_options
from epubslim.core.xhtml import XHTML_NS
from epubslim.engine.pipeline import process_epub

pytestmark = pytest.mark.e2e

_NS = {"x": XHTML_NS}


def _mean_luma(img_bytes: bytes) -> float:
    with Image.open(io.BytesIO(img_bytes)) as img:
        gray = img.convert("L")
        hist = gray.histogram()
        total = gray.width * gray.height
        return sum(val * count for val, count in enumerate(hist)) / max(1, total)


def test_e2e_light_novel_spread_split_rtl_and_ltr_zero_orphans(tmp_path: Path) -> None:
    profile = get_device_profile(DeviceId.X4_CLASSIC)
    in_epub = tmp_path / "light_novel.epub"
    in_epub.write_bytes(build_light_novel_spread_epub())

    # 1. Default LIGHT_NOVEL preset (RTL reading order: right dark half first, left bright second).
    out_rtl = tmp_path / "out_rtl.epub"
    rtl_opts = resolve_processing_options(
        preset=PresetId.LIGHT_NOVEL,
        device=DeviceId.X4_CLASSIC,
        overrides={"images": {"contrast_boost": False}},
    )
    report_rtl = process_epub(in_epub, out_rtl, options=rtl_opts)
    assert report_rtl.success is True
    assert report_rtl.error_code is ErrorCode.OK
    assert report_rtl.stats.images_split == 1

    rtl_bytes = out_rtl.read_bytes()
    assert_valid_epub_zip(rtl_bytes, require_stored_media=True)
    opf_rtl = assert_opf_manifest_and_spine_valid(rtl_bytes)
    docs_rtl = assert_valid_xhtml_documents(rtl_bytes)
    assert_toc_targets_resolve(rtl_bytes)

    with zipfile.ZipFile(io.BytesIO(rtl_bytes), "r") as zf:
        names = set(zf.namelist())
        # Original spread deleted -> zero orphans; both halves exist in archive and OPF manifest.
        assert "OEBPS/images/spread.jpg" not in names
        assert "OEBPS/images/spread_part1.jpg" in names
        assert "OEBPS/images/spread_part2.jpg" in names
        assert "OEBPS/images/cover.jpg" in names
        assert "OEBPS/images/portrait.jpg" in names
        assert "OEBPS/images/progressive.jpg" in names

        manifest_paths = set(opf_rtl.manifest_hrefs.values())
        assert "OEBPS/images/spread.jpg" not in manifest_paths
        assert "OEBPS/images/spread_part1.jpg" in manifest_paths
        assert "OEBPS/images/spread_part2.jpg" in manifest_paths

        p1_rtl = zf.read("OEBPS/images/spread_part1.jpg")
        p2_rtl = zf.read("OEBPS/images/spread_part2.jpg")
        assert_jpeg_is_baseline_sof0(p1_rtl)
        assert_jpeg_is_baseline_sof0(p2_rtl)
        assert_image_dimensions_within(p1_rtl, profile.width, profile.height)
        assert_image_dimensions_within(p2_rtl, profile.width, profile.height)
        assert _mean_luma(p1_rtl) < 95.0
        assert _mean_luma(p2_rtl) > 175.0

        # Progressive JPEG also converted to baseline SOF0 within bounds.
        prog_out = zf.read("OEBPS/images/progressive.jpg")
        assert_jpeg_is_baseline_sof0(prog_out)
        assert_image_dimensions_within(prog_out, profile.width, profile.height)

    ch1 = docs_rtl["OEBPS/text/ch01.xhtml"]
    img_srcs = ch1.xpath("//x:img/@src", namespaces=_NS)
    assert img_srcs == [
        "../images/spread_part1.jpg",
        "../images/spread_part2.jpg",
        "../images/portrait.jpg",
        "../images/progressive.jpg",
    ]

    # 2. LTR order (light_novel_rotate_left=False): left bright half first, right dark second.
    out_ltr = tmp_path / "out_ltr.epub"
    ltr_opts = resolve_processing_options(
        preset=PresetId.LIGHT_NOVEL,
        device=DeviceId.X4_CLASSIC,
        overrides={"images": {"light_novel_rotate_left": False, "contrast_boost": False}},
    )
    report_ltr = process_epub(in_epub, out_ltr, options=ltr_opts)
    assert report_ltr.success is True
    assert report_ltr.stats.images_split == 1

    with zipfile.ZipFile(io.BytesIO(out_ltr.read_bytes()), "r") as zf:
        p1_ltr = zf.read("OEBPS/images/spread_part1.jpg")
        p2_ltr = zf.read("OEBPS/images/spread_part2.jpg")
        assert _mean_luma(p1_ltr) > 175.0
        assert _mean_luma(p2_ltr) < 95.0


def test_e2e_oversized_chapter_split_preserves_links_and_toc(tmp_path: Path) -> None:
    in_epub = tmp_path / "oversized.epub"
    in_epub.write_bytes(build_oversized_chapter_epub(target_kb=160))

    out_epub = tmp_path / "oversized_out.epub"
    events: list[ProgressEvent] = []
    opts = resolve_processing_options(
        preset=PresetId.CROSSPOINT_BALANCED,
        device=DeviceId.X4,
        overrides={"structure": {"chapter_max_kb": 40}},
    )
    report = process_epub(in_epub, out_epub, options=opts, progress_callback=events.append)
    assert report.success is True
    assert report.error_code is ErrorCode.OK
    assert report.stats.chapters_split == 1
    assert any(ev.step_id == "split_chapters" for ev in events)

    out_bytes = out_epub.read_bytes()
    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    opf_summary = assert_opf_manifest_and_spine_valid(out_bytes)
    docs = assert_valid_xhtml_documents(out_bytes)
    toc_summary = assert_toc_targets_resolve(out_bytes)
    assert len(toc_summary.ncx_targets) >= 4
    assert len(toc_summary.nav_targets) >= 4

    spine_paths = [opf_summary.manifest_hrefs[idref] for idref in opf_summary.spine_idrefs]
    assert "OEBPS/text/ch01.xhtml" not in spine_paths
    chunk_paths = [p for p in spine_paths if p.startswith("OEBPS/text/ch01_p")]
    assert len(chunk_paths) >= 4
    assert spine_paths == [*chunk_paths, "OEBPS/text/ch02.xhtml"]

    # Every chunk has cloned <head> and stays within 1.25x chapter_max_kb.
    hard_cap = int(40 * 1024 * HARD_CAP_RATIO)
    id_locations: dict[str, str] = {}
    with zipfile.ZipFile(io.BytesIO(out_bytes), "r") as zf:
        assert "OEBPS/text/ch01.xhtml" not in set(zf.namelist())
        for chunk_path in chunk_paths:
            raw_chunk = zf.read(chunk_path)
            assert len(raw_chunk) <= hard_cap
            chunk_doc = docs[chunk_path]
            assert chunk_doc.xpath("//x:head/x:title/text()", namespaces=_NS) == [
                "Oversized Chapter"
            ]
            for sec_id in chunk_doc.xpath("//x:section/@id", namespaces=_NS):
                id_locations[str(sec_id)] = chunk_path

    assert "part-1" in id_locations
    assert "part-10" in id_locations

    # Cross-file links from ch02.xhtml resolve to the exact new chunk files.
    ch2_doc = docs["OEBPS/text/ch02.xhtml"]
    ch2_hrefs = ch2_doc.xpath("//x:a/@href", namespaces=_NS)
    assert f"{id_locations['part-1'].removeprefix('OEBPS/text/')}#part-1" in ch2_hrefs
    assert f"{id_locations['part-10'].removeprefix('OEBPS/text/')}#part-10" in ch2_hrefs


def test_e2e_split_disabled_keeps_chapter_intact(tmp_path: Path) -> None:
    in_epub = tmp_path / "oversized.epub"
    in_epub.write_bytes(build_oversized_chapter_epub(target_kb=160))

    out_epub = tmp_path / "intact_out.epub"
    opts = ProcessingOptions(
        structure=StructureOptions(split_large_chapters=False),
    )
    report = process_epub(in_epub, out_epub, options=opts)
    assert report.success is True
    assert report.stats.chapters_split == 0

    out_bytes = out_epub.read_bytes()
    opf_summary = assert_opf_manifest_and_spine_valid(out_bytes)
    assert_toc_targets_resolve(out_bytes)
    spine_paths = [opf_summary.manifest_hrefs[idref] for idref in opf_summary.spine_idrefs]
    assert spine_paths == ["OEBPS/text/ch01.xhtml", "OEBPS/text/ch02.xhtml"]
