"""Consolidated E2E tests for TOC repair/sync, 12-step pipeline, and preset/device matrix."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from lxml import etree
from tests.testkit import (
    AssetSpec,
    ChapterSpec,
    EpubSpec,
    NavEntry,
    assert_image_dimensions_within,
    assert_jpeg_is_baseline_sof0,
    assert_multilingual_text_preserved,
    assert_opf_manifest_and_spine_valid,
    assert_toc_targets_resolve,
    assert_valid_epub_zip,
    assert_valid_xhtml_documents,
    build_broken_toc_epub,
    build_cjk_ruby_vertical_epub,
    build_complex_css_tables_footnotes_epub,
    build_epub_bytes,
    build_kepub_epub,
    build_light_novel_spread_epub,
    build_malformed_html_epub,
    build_minimal_epub2,
    build_minimal_epub3,
    build_mojibake_latin_epub,
    build_oversized_chapter_epub,
    build_rtl_epub,
)

from epubslim.core.contracts import (
    DeviceId,
    ErrorCode,
    ImageMode,
    PresetId,
    ProcessingOptions,
    ProgressEvent,
    StructureOptions,
)
from epubslim.core.profiles import get_device_profile, resolve_processing_options
from epubslim.core.toc_sync import NCX_NS, parse_nav_toc, parse_ncx_bytes, parse_ncx_toc
from epubslim.core.xhtml import EPUB_NS, XHTML_NS
from epubslim.engine.pipeline import inspect_epub, process_epub

pytestmark = pytest.mark.e2e

_X_NS = {"x": XHTML_NS, "epub": EPUB_NS}
_NCX_NS = {"ncx": NCX_NS}


def test_e2e_broken_toc_repair_and_bidirectional_sync(tmp_path: Path) -> None:
    in_epub = tmp_path / "broken_toc.epub"
    in_epub.write_bytes(build_broken_toc_epub())
    out_epub = tmp_path / "broken_toc_out.epub"

    report = process_epub(in_epub, out_epub, ProcessingOptions())
    assert report.success is True
    assert report.error_code is ErrorCode.OK
    assert report.stats.toc_status == "synced"
    assert report.stats.toc_repaired_links == 2
    assert any("Missing File" in w for w in report.warnings)

    out_bytes = out_epub.read_bytes()
    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out_bytes)
    assert_valid_xhtml_documents(out_bytes)
    toc_summary = assert_toc_targets_resolve(out_bytes)

    # Missing fragment stripped (entry preserved under Chapter 1); dead file entry dropped.
    assert toc_summary.ncx_targets == ("OEBPS/text/ch01.xhtml#intro", "OEBPS/text/ch01.xhtml")
    assert toc_summary.nav_targets == ("OEBPS/text/ch01.xhtml#intro", "OEBPS/text/ch01.xhtml")

    with zipfile.ZipFile(io.BytesIO(out_bytes), "r") as zf:
        ncx_tree = parse_ncx_toc(parse_ncx_bytes(zf.read("OEBPS/toc.ncx")), "OEBPS/toc.ncx")
        nav_doc = etree.fromstring(
            zf.read("OEBPS/nav.xhtml"),
            parser=etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False),
        )
        nav_tree = parse_nav_toc(nav_doc, "OEBPS/nav.xhtml")

    # Nested hierarchy is identical across EPUB 2 (NCX) and EPUB 3 (NAV).
    assert ncx_tree == nav_tree
    assert len(ncx_tree) == 1
    assert ncx_tree[0].title == "Chapter 1"
    assert len(ncx_tree[0].children) == 1
    assert ncx_tree[0].children[0].title == "Missing Anchor"
    assert ncx_tree[0].children[0].href == "OEBPS/text/ch01.xhtml"


def test_e2e_epub2_gets_epub3_nav_and_epub3_only_gets_ncx(tmp_path: Path) -> None:
    # 1. EPUB 2 (NCX only) -> gains registered EPUB 3 nav.xhtml.
    epub2_in = tmp_path / "epub2.epub"
    epub2_out = tmp_path / "epub2_out.epub"
    epub2_in.write_bytes(build_minimal_epub2())
    assert inspect_epub(epub2_in).diagnostics.has_nav_xhtml is False

    rep2 = process_epub(epub2_in, epub2_out, ProcessingOptions())
    assert rep2.success is True
    assert rep2.stats.toc_status == "synced"
    insp2 = inspect_epub(epub2_out)
    assert insp2.diagnostics.has_toc_ncx is True
    assert insp2.diagnostics.has_nav_xhtml is True
    toc2 = assert_toc_targets_resolve(epub2_out.read_bytes())
    assert toc2.ncx_targets == toc2.nav_targets
    assert len(toc2.ncx_targets) == 2

    # 2. EPUB 3 (NAV only, no NCX) -> gains registered toc.ncx + <spine toc="...">.
    epub3_nav_only = build_epub_bytes(
        EpubSpec(
            version="3.0",
            title="EPUB3 Nav Only",
            author="Author",
            language="en",
            include_ncx=False,
            include_nav=True,
            chapters=(
                ChapterSpec(href="text/ch01.xhtml", title="Alpha", body_xhtml="<h1>Alpha</h1>"),
                ChapterSpec(href="text/ch02.xhtml", title="Beta", body_xhtml="<h1>Beta</h1>"),
            ),
            nav_entries=(
                NavEntry(
                    title="Alpha",
                    href="text/ch01.xhtml",
                    children=(NavEntry(title="Beta", href="text/ch02.xhtml"),),
                ),
            ),
        )
    )
    epub3_in = tmp_path / "epub3_nav_only.epub"
    epub3_out = tmp_path / "epub3_nav_only_out.epub"
    epub3_in.write_bytes(epub3_nav_only)
    assert inspect_epub(epub3_in).diagnostics.has_toc_ncx is False

    rep3 = process_epub(epub3_in, epub3_out, ProcessingOptions())
    assert rep3.success is True
    assert rep3.stats.toc_status == "synced"
    insp3 = inspect_epub(epub3_out)
    assert insp3.diagnostics.has_toc_ncx is True
    assert insp3.diagnostics.has_nav_xhtml is True
    toc3 = assert_toc_targets_resolve(epub3_out.read_bytes())
    assert (
        toc3.ncx_targets
        == toc3.nav_targets
        == (
            "OEBPS/text/ch01.xhtml",
            "OEBPS/text/ch02.xhtml",
        )
    )

    # 3. EPUB with neither NCX nor NAV -> rebuilds nested TOC from spine <h1>/<h2> headings.
    no_toc_epub = build_epub_bytes(
        EpubSpec(
            version="3.0",
            title="Headings Only Book",
            author="Author",
            language="it",
            include_ncx=False,
            include_nav=False,
            chapters=(
                ChapterSpec(
                    href="text/ch01.xhtml",
                    title="Ch1",
                    body_xhtml=(
                        '<h1 id="c1">Capitolo 1</h1><h2 id="s1">Sezione 1.1</h2><p>Testo.</p>'
                    ),
                ),
                ChapterSpec(
                    href="text/ch02.xhtml",
                    title="Ch2",
                    body_xhtml="<h1>Capitolo 2</h1><p>Altro testo.</p>",
                ),
            ),
        )
    )
    notoc_in = tmp_path / "no_toc.epub"
    notoc_out = tmp_path / "no_toc_out.epub"
    notoc_in.write_bytes(no_toc_epub)

    rep_rebuilt = process_epub(notoc_in, notoc_out, ProcessingOptions())
    assert rep_rebuilt.success is True
    assert rep_rebuilt.stats.toc_status == "rebuilt"
    rebuilt_bytes = notoc_out.read_bytes()
    assert_opf_manifest_and_spine_valid(rebuilt_bytes)
    assert_valid_xhtml_documents(rebuilt_bytes)
    rebuilt_toc = assert_toc_targets_resolve(rebuilt_bytes)
    assert (
        rebuilt_toc.ncx_targets
        == rebuilt_toc.nav_targets
        == (
            "OEBPS/text/ch01.xhtml#c1",
            "OEBPS/text/ch01.xhtml#s1",
            "OEBPS/text/ch02.xhtml",
        )
    )


def test_e2e_toc_case_and_encoding_repair_after_chapter_split(tmp_path: Path) -> None:
    para = (
        "Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor "
        "incididunt ut labore et dolore magna aliqua. "
    ) * 4
    sections = ["<h1>Long Book</h1>"]
    for idx in range(1, 35):
        sections.append(
            f'<section id="sec-{idx}"><h2>Section {idx}</h2><p>{para}</p><p>{para}</p></section>'
        )

    epub_bytes = build_epub_bytes(
        EpubSpec(
            version="3.0",
            title="Split + Broken Case TOC",
            author="Author",
            language="en",
            chapters=(
                ChapterSpec(
                    href="text/Chapter 1.xhtml",
                    title="Long Book",
                    body_xhtml="\n".join(sections),
                ),
                ChapterSpec(
                    href="text/ch02.xhtml",
                    title="Epilogue",
                    body_xhtml="<h1>Epilogue</h1><p>Final words.</p>",
                ),
            ),
            nav_entries=(
                NavEntry(
                    title="Long Book",
                    href="Text/CHAPTER%25201.XHTML#sec-1",
                    children=(
                        NavEntry(title="Deep Section", href="Text/Chapter%201.XHTML#sec-30"),
                        NavEntry(title="Missing Frag", href="Text/Chapter%201.xhtml#nope"),
                    ),
                ),
                NavEntry(title="Epilogue", href="TEXT/CH02.XHTML"),
            ),
        )
    )
    in_epub = tmp_path / "case_split.epub"
    out_epub = tmp_path / "case_split_out.epub"
    in_epub.write_bytes(epub_bytes)

    opts = ProcessingOptions(structure=StructureOptions(chapter_max_kb=30))
    report = process_epub(in_epub, out_epub, opts)
    assert report.success is True
    assert report.stats.chapters_split == 1
    assert report.stats.toc_status == "synced"
    assert report.stats.toc_repaired_links == 3

    out_bytes = out_epub.read_bytes()
    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out_bytes)
    assert_valid_xhtml_documents(out_bytes)
    toc_summary = assert_toc_targets_resolve(out_bytes)
    assert toc_summary.ncx_targets == toc_summary.nav_targets
    assert toc_summary.ncx_targets[0].endswith("#sec-1")
    assert toc_summary.ncx_targets[1].endswith("#sec-30")
    assert "#" not in toc_summary.ncx_targets[2]
    assert toc_summary.ncx_targets[3] == "OEBPS/text/ch02.xhtml"
    # sec-1 and sec-30 landed in different split chunks.
    assert toc_summary.ncx_targets[0].split("#")[0] != toc_summary.ncx_targets[1].split("#")[0]


def test_e2e_canonical_12_step_progress_and_cancellation_cleanup(tmp_path: Path) -> None:
    in_epub = tmp_path / "sample.epub"
    in_epub.write_bytes(build_minimal_epub3())

    # 1. Verify full canonical 12-step progress order and byte-for-byte determinism.
    out_a = tmp_path / "out_a.epub"
    out_b = tmp_path / "out_b.epub"
    events: list[ProgressEvent] = []

    rep_a = process_epub(in_epub, out_a, ProcessingOptions(), progress_callback=events.append)
    rep_b = process_epub(in_epub, out_b, ProcessingOptions())
    assert rep_a.success is True
    assert rep_b.success is True
    assert out_a.read_bytes() == out_b.read_bytes()

    step_ids = [ev.step_id for ev in events]
    percents = [ev.percent for ev in events]
    assert percents == sorted(percents)
    assert percents[-1] == 100
    expected_steps = [
        "preflight",
        "extract",
        "parse_opf",
        "metadata",
        "prune_media",
        "clean_dom",
        "text_cleanup",
        "process_images",
        "sanitize_css",
        "split_chapters",
        "sync_toc",
        "package",
        "done",
    ]
    positions = [step_ids.index(step) for step in expected_steps]
    assert positions == sorted(positions)

    # 2. Simulate user cancellation mid-pipeline -> ErrorCode.CANCELLED + zero leftover files.
    out_cancel = tmp_path / "cancelled.epub"

    def _cancel_on_toc(ev: ProgressEvent) -> None:
        if ev.step_id == "sync_toc":
            raise KeyboardInterrupt("user cancelled")

    rep_cancel = process_epub(
        in_epub,
        out_cancel,
        ProcessingOptions(),
        progress_callback=_cancel_on_toc,
    )
    assert rep_cancel.success is False
    assert rep_cancel.error_code is ErrorCode.CANCELLED
    assert not out_cancel.exists()
    assert not list(tmp_path.glob(".epubslim-*.tmp"))


@pytest.mark.parametrize(
    ("preset", "device"),
    [
        (PresetId.CROSSPOINT_BALANCED, DeviceId.X4_CLASSIC),
        (PresetId.STOCK_TEXT_ONLY, DeviceId.X4_CLASSIC),
        (PresetId.CROSSPOINT_NOVEL, DeviceId.X4),
        (PresetId.LIGHT_NOVEL, DeviceId.X3),
    ],
)
def test_e2e_consolidated_preset_device_matrix(
    tmp_path: Path,
    preset: PresetId,
    device: DeviceId,
) -> None:
    """Validate real EPUB invariants across all presets, devices, and key fixture archetypes."""
    profile = get_device_profile(device)
    opts = resolve_processing_options(preset=preset, device=device)

    fixture_cases: list[tuple[str, bytes, tuple[str, ...]]] = [
        ("epub2", build_minimal_epub2(), ("Chapter 1",)),
        ("kepub", build_kepub_epub(), ("First sentence in Kobo markup.",)),
        ("malformed", build_malformed_html_epub(), ("Broken Chapter",)),
        ("mojibake_it", build_mojibake_latin_epub(), ("Perché", "caffè", "città", "l\u2019estate")),
        ("cjk_ruby", build_cjk_ruby_vertical_epub(), ("漢字", "かんじ")),
        ("rtl_ar", build_rtl_epub(), ("الفصل الأول",)),
        ("css_tables", build_complex_css_tables_footnotes_epub(), ("Complex Layout", "Baseline")),
        ("light_novel", build_light_novel_spread_epub(), ("Illustration Gallery",)),
        ("oversized", build_oversized_chapter_epub(target_kb=150), ("Section 10",)),
        ("broken_toc", build_broken_toc_epub(), ("Valid chapter text.",)),
    ]

    for name, raw_epub, expected_substrings in fixture_cases:
        in_path = tmp_path / f"{preset.value}_{device.value}_{name}.epub"
        out_path = tmp_path / f"{preset.value}_{device.value}_{name}_out.epub"
        in_path.write_bytes(raw_epub)

        report = process_epub(in_path, out_path, opts)
        assert report.success is True, f"{preset}/{device}/{name}: {report.error_message}"
        assert report.error_code is ErrorCode.OK
        assert report.stats.toc_status in {"synced", "rebuilt"}

        out_bytes = out_path.read_bytes()
        assert_valid_epub_zip(out_bytes, require_stored_media=True)
        opf = assert_opf_manifest_and_spine_valid(out_bytes)
        docs = assert_valid_xhtml_documents(out_bytes)
        toc = assert_toc_targets_resolve(out_bytes)
        assert toc.ncx_targets == toc.nav_targets
        assert len(toc.ncx_targets) >= 1

        # Verify preserved multilingual text, CJK <ruby>/<rt>, and RTL dir across spine docs.
        spine_paths = [opf.manifest_hrefs[idref] for idref in opf.spine_idrefs]
        combined_text = "\n".join("".join(docs[p].itertext()) for p in spine_paths)
        for expected in expected_substrings:
            assert expected in combined_text, f"{preset}/{device}/{name}: missing {expected!r}"

        if name in {"mojibake_it", "cjk_ruby", "rtl_ar"}:
            with zipfile.ZipFile(io.BytesIO(out_bytes), "r") as zf:
                first_chapter_bytes = zf.read(spine_paths[0])
            assert_multilingual_text_preserved(
                first_chapter_bytes,
                expected_substrings,
                require_ruby=(name == "cjk_ruby"),
                require_rtl_dir=(name == "rtl_ar"),
            )

        # Preset-specific behavioral checks on representative fixtures.
        if name == "light_novel":
            with zipfile.ZipFile(io.BytesIO(out_bytes), "r") as zf:
                archive_names = set(zf.namelist())
                if opts.images.mode is ImageMode.STRIP_ALL:
                    assert report.stats.images_stripped >= 3
                    assert opf.cover_href is not None and opf.cover_href in archive_names
                else:
                    if opts.images.light_novel_mode:
                        assert report.stats.images_split == 1
                        assert "OEBPS/images/spread_part1.jpg" in archive_names
                        assert "OEBPS/images/spread_part2.jpg" in archive_names
                    for img_path in opf.manifest_hrefs.values():
                        if img_path.lower().endswith((".jpg", ".jpeg")):
                            img_data = zf.read(img_path)
                            assert_jpeg_is_baseline_sof0(img_data)
                            assert_image_dimensions_within(img_data, profile.width, profile.height)

    assert not list(tmp_path.glob(".epubslim-*.tmp"))


def test_e2e_sync_without_repair_does_not_double_percent_encode(tmp_path: Path) -> None:
    epub_bytes = build_epub_bytes(
        EpubSpec(
            version="3.0",
            title="Percent Encoded Sync",
            author="Author",
            language="it",
            include_ncx=False,
            include_nav=True,
            chapters=(
                ChapterSpec(
                    href="text/Chapter 1.xhtml",
                    title="Chapter 1",
                    body_xhtml='<h1 id="top">Chapter 1</h1><p>Body.</p>',
                ),
                ChapterSpec(
                    href="text/Capitolo è.xhtml",
                    title="Capitolo è",
                    body_xhtml='<h1 id="sec-1">Capitolo è</h1><p>Testo.</p>',
                ),
            ),
            nav_entries=(
                NavEntry(
                    title="Chapter 1",
                    href="text/Chapter%201.xhtml#top",
                    children=(
                        NavEntry(title="Capitolo è", href="text/Capitolo%20%C3%A8.xhtml#sec-1"),
                    ),
                ),
            ),
        )
    )
    in_epub = tmp_path / "sync_no_repair.epub"
    out_epub = tmp_path / "sync_no_repair_out.epub"
    in_epub.write_bytes(epub_bytes)

    opts = ProcessingOptions(
        structure=StructureOptions(
            repair_broken_toc=False,
            sync_toc_epub2_and_epub3=True,
        )
    )
    report = process_epub(in_epub, out_epub, opts)
    assert report.success is True
    assert report.error_code is ErrorCode.OK
    assert report.stats.toc_status == "synced"
    assert report.stats.toc_repaired_links == 0

    out_bytes = out_epub.read_bytes()
    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out_bytes)
    assert_valid_xhtml_documents(out_bytes)
    toc_summary = assert_toc_targets_resolve(out_bytes)
    assert (
        toc_summary.ncx_targets
        == toc_summary.nav_targets
        == (
            "OEBPS/text/Chapter 1.xhtml#top",
            "OEBPS/text/Capitolo è.xhtml#sec-1",
        )
    )

    with zipfile.ZipFile(io.BytesIO(out_bytes), "r") as zf:
        ncx_raw = zf.read("OEBPS/toc.ncx")
        nav_raw = zf.read("OEBPS/nav.xhtml")
    assert b"%2520" not in ncx_raw
    assert b"%25C3" not in ncx_raw
    assert b"%2520" not in nav_raw
    assert b"%25C3" not in nav_raw


def test_e2e_nav_role_doc_toc_after_landmarks_survives_step6_and_step11(tmp_path: Path) -> None:
    custom_nav_bytes = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<html xmlns="http://www.w3.org/1999/xhtml">'
        b"<head><title>Navigation</title></head>"
        b"<body>"
        b'  <nav id="landmarks">'
        b"    <h2>Landmarks</h2>"
        b'    <ol><li><a href="text/ch01.xhtml">Start Reading</a></li></ol>'
        b"  </nav>"
        b'  <nav id="contents" role="doc-toc">'
        b"    <h1>Table of Contents</h1>"
        b"    <ol>"
        b'      <li><a href="text/ch01.xhtml">Chapter One</a></li>'
        b'      <li><a href="text/ch02.xhtml">Chapter Two</a></li>'
        b"    </ol>"
        b"  </nav>"
        b"</body></html>"
    )
    epub_bytes = build_epub_bytes(
        EpubSpec(
            version="3.0",
            title="Role Doc Toc Book",
            author="Author",
            language="en",
            include_ncx=False,
            include_nav=False,
            chapters=(
                ChapterSpec(href="text/ch01.xhtml", title="Ch 1", body_xhtml="<h1>Chapter 1</h1>"),
                ChapterSpec(href="text/ch02.xhtml", title="Ch 2", body_xhtml="<h1>Chapter 2</h1>"),
            ),
            assets=(
                AssetSpec(
                    href="nav.xhtml",
                    data=custom_nav_bytes,
                    media_type="application/xhtml+xml",
                    id="nav",
                    properties="nav",
                ),
            ),
        )
    )
    in_epub = tmp_path / "role_doc_toc.epub"
    out_epub = tmp_path / "role_doc_toc_out.epub"
    in_epub.write_bytes(epub_bytes)

    report = process_epub(in_epub, out_epub, ProcessingOptions())
    assert report.success is True
    assert report.stats.toc_status == "synced"

    out_bytes = out_epub.read_bytes()
    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out_bytes)
    assert_valid_xhtml_documents(out_bytes)
    toc_summary = assert_toc_targets_resolve(out_bytes)
    assert (
        toc_summary.ncx_targets
        == toc_summary.nav_targets
        == (
            "OEBPS/text/ch01.xhtml",
            "OEBPS/text/ch02.xhtml",
        )
    )

    with zipfile.ZipFile(io.BytesIO(out_bytes), "r") as zf:
        nav_doc = etree.fromstring(
            zf.read("OEBPS/nav.xhtml"),
            parser=etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False),
        )
        ncx_tree = parse_ncx_toc(parse_ncx_bytes(zf.read("OEBPS/toc.ncx")), "OEBPS/toc.ncx")

    assert [n.title for n in ncx_tree] == ["Chapter One", "Chapter Two"]
    assert nav_doc.xpath("//x:nav[@id='landmarks']//x:a/text()", namespaces=_X_NS) == [
        "Start Reading"
    ]
    assert nav_doc.xpath("//x:nav[@id='contents']/@role", namespaces=_X_NS) == ["doc-toc"]
    assert nav_doc.xpath("//x:nav[@epub:type='toc']/@id", namespaces=_X_NS) == ["contents"]


def test_e2e_valid_percent_encoded_utf8_toc_reports_zero_repairs(tmp_path: Path) -> None:
    epub_bytes = build_epub_bytes(
        EpubSpec(
            version="3.0",
            title="UTF-8 Encoded TOC",
            author="Author",
            language="it",
            include_ncx=True,
            include_nav=True,
            chapters=(
                ChapterSpec(
                    href="text/capitolo_è.xhtml",
                    title="Capitolo è",
                    body_xhtml='<h1 id="sezione-è">Capitolo è</h1><p>Testo.</p>',
                ),
                ChapterSpec(
                    href="text/第一章.xhtml",
                    title="第一章",
                    body_xhtml='<h1 id="節一">第一章</h1><p>本文。</p>',
                ),
            ),
            nav_entries=(
                NavEntry(title="Capitolo è", href="text/capitolo_%C3%A8.xhtml#sezione-%C3%A8"),
                NavEntry(
                    title="第一章",
                    href="text/%E7%AC%AC%E4%B8%80%E7%AB%A0.xhtml#%E7%AF%80%E4%B8%80",
                ),
            ),
        )
    )
    in_epub = tmp_path / "utf8_toc.epub"
    in_epub.write_bytes(epub_bytes)

    # 1. Sync + repair mode -> zero false-positive repairs.
    out_sync = tmp_path / "utf8_toc_sync.epub"
    rep_sync = process_epub(in_epub, out_sync, ProcessingOptions())
    assert rep_sync.success is True
    assert rep_sync.stats.toc_status == "synced"
    assert rep_sync.stats.toc_repaired_links == 0
    assert rep_sync.warnings == []
    toc_sync_summary = assert_toc_targets_resolve(out_sync.read_bytes())
    assert (
        toc_sync_summary.ncx_targets
        == toc_sync_summary.nav_targets
        == (
            "OEBPS/text/capitolo_è.xhtml#sezione-è",
            "OEBPS/text/第一章.xhtml#節一",
        )
    )

    # 2. Repair-only mode -> reports "valid" with zero repairs.
    out_repair_only = tmp_path / "utf8_toc_repair_only.epub"
    rep_only = process_epub(
        in_epub,
        out_repair_only,
        ProcessingOptions(
            structure=StructureOptions(
                repair_broken_toc=True,
                sync_toc_epub2_and_epub3=False,
            )
        ),
    )
    assert rep_only.success is True
    assert rep_only.stats.toc_status == "valid"
    assert rep_only.stats.toc_repaired_links == 0
    assert rep_only.warnings == []
