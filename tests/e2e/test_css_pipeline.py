"""End-to-end tests for Sprint 2 S2-03 CSS & embedded font sanitization in pipeline."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from tests.testkit import (
    AssetSpec,
    ChapterSpec,
    EpubSpec,
    assert_multilingual_text_preserved,
    assert_opf_manifest_and_spine_valid,
    assert_toc_targets_resolve,
    assert_valid_epub_zip,
    assert_valid_xhtml_documents,
    build_cjk_ruby_vertical_epub,
    build_complex_css_tables_footnotes_epub,
    build_epub_bytes,
    build_font_obfuscation_epub,
    build_rtl_epub,
)

from epubslim.core.contracts import CssOptions, ErrorCode, ProcessingOptions
from epubslim.engine.pipeline import process_epub

pytestmark = pytest.mark.e2e


def test_pipeline_strips_fonts_sanitizes_css_and_prunes_empty_stylesheets(tmp_path: Path) -> None:
    # 1. Complex CSS + embedded font + empty stylesheet fixture.
    src = tmp_path / "complex.epub"
    out = tmp_path / "complex_out.epub"
    src.write_bytes(build_complex_css_tables_footnotes_epub())

    report = process_epub(src, out, ProcessingOptions())
    assert report.success is True
    assert report.error_code is ErrorCode.OK
    assert report.stats.fonts_removed == 1
    assert report.stats.css_files_pruned == 1
    assert report.stats.css_rules_pruned >= 3
    assert report.stats.css_properties_pruned >= 8

    out_bytes = out.read_bytes()
    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    opf_summary = assert_opf_manifest_and_spine_valid(out_bytes)
    assert_valid_xhtml_documents(out_bytes)
    assert_toc_targets_resolve(out_bytes)

    with zipfile.ZipFile(out, "r") as zf:
        names = set(zf.namelist())
        assert "OEBPS/fonts/custom.ttf" not in names
        assert "OEBPS/styles/empty.css" not in names
        assert "OEBPS/styles/main.css" in names

        main_css = zf.read("OEBPS/styles/main.css").decode("utf-8")
        assert "@font-face" not in main_css
        assert "CustomBookFont" not in main_css
        assert ".never-used-selector" not in main_css
        assert "position:fixed" not in main_css
        assert "float:left" not in main_css
        assert "width:900px" not in main_css
        assert "text-align:justify" not in main_css
        assert "color:" not in main_css
        assert "background-color:" not in main_css
        assert ".desktop-box{margin:40px 15px}" in main_css

        ch_xhtml = zf.read("OEBPS/text/ch01.xhtml").decode("utf-8")
        assert "empty.css" not in ch_xhtml
        assert "main.css" in ch_xhtml
        assert 'style="' not in ch_xhtml

    assert all(not href.endswith(".ttf") for href in opf_summary.manifest_hrefs.values())
    assert all(not href.endswith("empty.css") for href in opf_summary.manifest_hrefs.values())

    # 2. Obfuscated font book: font file and dangling META-INF/encryption.xml are cleaned.
    obf_src = tmp_path / "obf.epub"
    obf_out = tmp_path / "obf_out.epub"
    obf_src.write_bytes(build_font_obfuscation_epub())

    obf_rep = process_epub(obf_src, obf_out, ProcessingOptions())
    assert obf_rep.success is True
    assert obf_rep.stats.fonts_removed == 1

    obf_bytes = obf_out.read_bytes()
    assert_valid_epub_zip(obf_bytes, require_stored_media=True)
    assert_opf_manifest_and_spine_valid(obf_bytes)
    assert_valid_xhtml_documents(obf_bytes)
    with zipfile.ZipFile(obf_out, "r") as zf:
        obf_names = set(zf.namelist())
        assert "OEBPS/fonts/book.ttf" not in obf_names
        assert "META-INF/encryption.xml" not in obf_names


def test_pipeline_preserves_cjk_vertical_and_rtl_css_and_determinism(tmp_path: Path) -> None:
    # 1. CJK vertical book keeps writing-mode, -webkit-writing-mode, and rt font-size.
    cjk_src = tmp_path / "cjk.epub"
    cjk_out1 = tmp_path / "cjk_out1.epub"
    cjk_out2 = tmp_path / "cjk_out2.epub"
    cjk_src.write_bytes(build_cjk_ruby_vertical_epub())

    rep1 = process_epub(cjk_src, cjk_out1, ProcessingOptions())
    rep2 = process_epub(cjk_src, cjk_out2, ProcessingOptions())
    assert rep1.success is True
    assert rep2.success is True
    assert cjk_out1.read_bytes() == cjk_out2.read_bytes()

    assert_valid_epub_zip(cjk_out1.read_bytes(), require_stored_media=True)
    assert_valid_xhtml_documents(cjk_out1.read_bytes())
    with zipfile.ZipFile(cjk_out1, "r") as zf:
        vertical_css = zf.read("OEBPS/styles/vertical.css").decode("utf-8")
        assert "writing-mode:vertical-rl" in vertical_css
        assert "-webkit-writing-mode:vertical-rl" in vertical_css
        assert "rt{font-size:0.5em}" in vertical_css
        assert "line-height:" not in vertical_css
        assert_multilingual_text_preserved(
            zf.read("OEBPS/text/ch01.xhtml"),
            ["第一章", "漢字", "かんじ", "東京", "とうきょう"],
            require_ruby=True,
        )

    # 2. RTL Arabic/Hebrew book keeps direction: rtl and text-align: right.
    rtl_src = tmp_path / "rtl.epub"
    rtl_out = tmp_path / "rtl_out.epub"
    rtl_src.write_bytes(build_rtl_epub())

    rtl_rep = process_epub(rtl_src, rtl_out, ProcessingOptions())
    assert rtl_rep.success is True
    assert_valid_epub_zip(rtl_out.read_bytes(), require_stored_media=True)
    assert_valid_xhtml_documents(rtl_out.read_bytes())
    with zipfile.ZipFile(rtl_out, "r") as zf:
        rtl_css = zf.read("OEBPS/styles/rtl.css").decode("utf-8")
        assert "direction:rtl" in rtl_css
        assert "text-align:right" in rtl_css

    # 3. Opt-out remove_embedded_fonts=False keeps embedded font files and @font-face.
    keep_src = tmp_path / "keep_fonts.epub"
    keep_out = tmp_path / "keep_fonts_out.epub"
    keep_src.write_bytes(build_complex_css_tables_footnotes_epub())

    keep_rep = process_epub(
        keep_src,
        keep_out,
        ProcessingOptions(css=CssOptions(remove_embedded_fonts=False)),
    )
    assert keep_rep.success is True
    assert keep_rep.stats.fonts_removed == 0
    assert_opf_manifest_and_spine_valid(keep_out.read_bytes())
    with zipfile.ZipFile(keep_out, "r") as zf:
        assert "OEBPS/fonts/custom.ttf" in set(zf.namelist())
        kept_css = zf.read("OEBPS/styles/main.css").decode("utf-8")
        assert "@font-face" in kept_css
        assert "CustomBookFont" in kept_css


def test_pipeline_inline_style_classes_shared_fonts_and_post_step9_span_unwrap(
    tmp_path: Path,
) -> None:
    chapter_xhtml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml">\n'
        "<head><title>Audit</title>"
        '<link rel="stylesheet" type="text/css" href="../styles/fonts.css"/>'
        '<link rel="stylesheet" type="text/css" href="../styles/main.css"/>'
        '<style type="text/css">.calibre7 { font-style: italic; }</style>'
        "</head>\n"
        "<body>"
        '<p class="calibre7 calibre-unused">'
        '<span style="color: #333333;">Unwrapped text</span> '
        "<span style=\"font-family: 'SharedSerif', serif;\">Kept font</span>"
        "</p>"
        "</body></html>"
    )
    fonts_css = '@font-face { font-family: "SharedSerif"; src: url("../fonts/shared.ttf"); }\n'
    main_css = 'p { font-family: "SharedSerif", serif; }\n'

    raw_epub = build_epub_bytes(
        EpubSpec(
            title="Audit CSS Book",
            author="Audit Author",
            chapters=(
                ChapterSpec(
                    href="text/ch01.xhtml",
                    title="Audit",
                    raw_bytes=chapter_xhtml.encode("utf-8"),
                ),
            ),
            stylesheets=(
                AssetSpec(
                    href="styles/fonts.css",
                    data=fonts_css.encode("utf-8"),
                    media_type="text/css",
                ),
                AssetSpec(
                    href="styles/main.css",
                    data=main_css.encode("utf-8"),
                    media_type="text/css",
                ),
            ),
            assets=(
                AssetSpec(
                    href="fonts/shared.ttf",
                    data=b"\x00\x01\x00\x00FAKEFONT",
                    media_type="font/ttf",
                ),
            ),
        )
    )

    src = tmp_path / "audit_css.epub"
    out_keep = tmp_path / "audit_css_keep.epub"
    out_strip = tmp_path / "audit_css_strip.epub"
    src.write_bytes(raw_epub)

    # 1. Keep embedded fonts: shared @font-face survives across main.css and inline style,
    #    inline <style> class .calibre7 survives, and color-only <span> is unwrapped after Step 9.
    rep_keep = process_epub(
        src,
        out_keep,
        ProcessingOptions(css=CssOptions(remove_embedded_fonts=False)),
    )
    assert rep_keep.success is True
    assert rep_keep.stats.spans_unwrapped >= 1
    assert_valid_epub_zip(out_keep.read_bytes(), require_stored_media=True)
    assert_valid_xhtml_documents(out_keep.read_bytes())

    with zipfile.ZipFile(out_keep, "r") as zf:
        kept_main = zf.read("OEBPS/styles/main.css").decode("utf-8")
        kept_ch = zf.read("OEBPS/text/ch01.xhtml").decode("utf-8")
        assert "SharedSerif" in kept_main
        assert 'class="calibre7"' in kept_ch
        assert "calibre-unused" not in kept_ch
        assert "<span>Unwrapped text</span>" not in kept_ch
        assert "Unwrapped text" in kept_ch
        assert "SharedSerif" in kept_ch

    # 2. Default (remove_embedded_fonts=True): both <span> elements lose style and unwrap cleanly.
    rep_strip = process_epub(src, out_strip, ProcessingOptions())
    assert rep_strip.success is True
    assert rep_strip.stats.spans_unwrapped >= 2
    with zipfile.ZipFile(out_strip, "r") as zf:
        stripped_ch = zf.read("OEBPS/text/ch01.xhtml").decode("utf-8")
        assert "<span" not in stripped_ch
        assert "Unwrapped text Kept font" in stripped_ch
