"""End-to-end tests for Sprint 2 S2-01 XHTML repair, DOM cleanup, and media/XPGT pruning."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from tests.testkit import (
    assert_multilingual_text_preserved,
    assert_opf_manifest_and_spine_valid,
    assert_toc_targets_resolve,
    assert_valid_epub_zip,
    assert_valid_xhtml_documents,
    build_cjk_ruby_vertical_epub,
    build_kepub_epub,
    build_malformed_html_epub,
    build_rtl_epub,
    build_xxe_epub,
)

from epubslim.core.contracts import DomOptions, ErrorCode, ProcessingOptions
from epubslim.engine.pipeline import process_epub

pytestmark = pytest.mark.e2e


def test_pipeline_repairs_malformed_html_and_prunes_media_xpgt(tmp_path: Path) -> None:
    src = tmp_path / "malformed.epub"
    out = tmp_path / "malformed_out.epub"
    raw = build_malformed_html_epub()
    src.write_bytes(raw)

    report = process_epub(src, out, ProcessingOptions())
    assert report.success is True
    assert report.error_code is ErrorCode.OK
    assert report.stats.scripts_media_removed >= 6

    out_bytes = out.read_bytes()
    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    opf_summary = assert_opf_manifest_and_spine_valid(out_bytes)
    xhtml_docs = assert_valid_xhtml_documents(out_bytes)
    assert_toc_targets_resolve(out_bytes)

    with zipfile.ZipFile(out, "r") as zf:
        names = set(zf.namelist())
        assert "OEBPS/media/clip.mp3" not in names
        assert "OEBPS/media/clip.mp4" not in names
        assert "OEBPS/styles/page-template.xpgt" not in names
        assert ".DS_Store" not in names
        assert "__MACOSX/._content.opf" not in names

        ch_raw = zf.read("OEBPS/text/ch01.xhtml")
        assert b"<script" not in ch_raw
        assert b"<audio" not in ch_raw
        assert b"<video" not in ch_raw
        assert b"<!--" not in ch_raw
        assert b"<br/>" in ch_raw
        assert "\u2014" in ch_raw.decode("utf-8")

    assert "OEBPS/text/ch01.xhtml" in xhtml_docs
    assert all(
        not href.endswith((".mp3", ".mp4", ".xpgt", ".js", ".smil"))
        for href in opf_summary.manifest_hrefs.values()
    )


def test_pipeline_cleans_kepub_and_preserves_cjk_rtl_and_xxe_safety(tmp_path: Path) -> None:
    # 1. Kobo .kepub.epub: unwrap koboSpan and redundant inner <div> while preserving text.
    kepub_src = tmp_path / "book.kepub.epub"
    kepub_out1 = tmp_path / "book_out1.epub"
    kepub_out2 = tmp_path / "book_out2.epub"
    kepub_src.write_bytes(build_kepub_epub())

    rep1 = process_epub(
        kepub_src, kepub_out1, ProcessingOptions(original_filename="book.kepub.epub")
    )
    rep2 = process_epub(
        kepub_src, kepub_out2, ProcessingOptions(original_filename="book.kepub.epub")
    )
    assert rep1.success is True
    assert rep2.success is True
    assert rep1.stats.spans_unwrapped >= 4
    assert kepub_out1.read_bytes() == kepub_out2.read_bytes()

    assert_valid_epub_zip(kepub_out1.read_bytes(), require_stored_media=True)
    assert_valid_xhtml_documents(kepub_out1.read_bytes())
    with zipfile.ZipFile(kepub_out1, "r") as zf:
        ch_bytes = zf.read("OEBPS/text/ch01.xhtml")
        assert b"koboSpan" not in ch_bytes
        assert b"kobo.1.1" not in ch_bytes
        assert_multilingual_text_preserved(
            ch_bytes,
            ["Kobo Chapter", "First sentence in Kobo markup.", "Second nested sentence."],
        )

    # 2. CJK vertical book with <ruby>/<rt>/<rb> stays intact.
    cjk_src = tmp_path / "cjk.epub"
    cjk_out = tmp_path / "cjk_out.epub"
    cjk_src.write_bytes(build_cjk_ruby_vertical_epub())

    cjk_rep = process_epub(
        cjk_src,
        cjk_out,
        ProcessingOptions(dom=DomOptions(chapter_page_breaks=True)),
    )
    assert cjk_rep.success is True
    assert_valid_epub_zip(cjk_out.read_bytes(), require_stored_media=True)
    assert_valid_xhtml_documents(cjk_out.read_bytes())
    with zipfile.ZipFile(cjk_out, "r") as zf:
        cjk_ch = zf.read("OEBPS/text/ch01.xhtml")
        assert_multilingual_text_preserved(
            cjk_ch,
            ["第一章", "漢字", "かんじ", "東京", "とうきょう", "「こんにちは、世界。」"],
            require_ruby=True,
        )
        assert b"epubslim-chapter-break" in cjk_ch

    # 3. RTL Arabic/Hebrew book preserves dir="rtl" and xml:lang="he".
    rtl_src = tmp_path / "rtl.epub"
    rtl_out = tmp_path / "rtl_out.epub"
    rtl_src.write_bytes(build_rtl_epub())

    rtl_rep = process_epub(rtl_src, rtl_out, ProcessingOptions())
    assert rtl_rep.success is True
    assert_valid_epub_zip(rtl_out.read_bytes(), require_stored_media=True)
    assert_valid_xhtml_documents(rtl_out.read_bytes())
    with zipfile.ZipFile(rtl_out, "r") as zf:
        rtl_ch = zf.read("OEBPS/text/ch01.xhtml")
        assert_multilingual_text_preserved(
            rtl_ch,
            ["الفصل الأول", "مرحبا بالعالم", "ISBN 978-0-123456-78-9", "שלום עולם"],
            require_rtl_dir=True,
        )
        assert b'dir="ltr"' in rtl_ch
        assert b'xml:lang="he"' in rtl_ch

    # 4. XXE probe book produces valid strict XHTML without expanding external entities.
    xxe_src = tmp_path / "xxe.epub"
    xxe_out = tmp_path / "xxe_out.epub"
    xxe_src.write_bytes(build_xxe_epub())

    xxe_rep = process_epub(xxe_src, xxe_out, ProcessingOptions())
    assert xxe_rep.success is True
    assert_valid_epub_zip(xxe_out.read_bytes(), require_stored_media=True)
    assert_valid_xhtml_documents(xxe_out.read_bytes())
    with zipfile.ZipFile(xxe_out, "r") as zf:
        xxe_ch = zf.read("OEBPS/text/ch01.xhtml")
        assert b"&xxe;" not in xxe_ch
        assert b"root:" not in xxe_ch
