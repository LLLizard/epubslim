"""Pure offline unit tests verifying tests/testkit builders, fixtures, and assertions."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable

import pytest
from PIL import Image
from tests.testkit import (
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
    build_drm_epub,
    build_font_obfuscation_epub,
    build_kepub_epub,
    build_light_novel_spread_epub,
    build_malformed_html_epub,
    build_minimal_epub2,
    build_minimal_epub3,
    build_mojibake_latin_epub,
    build_oversized_chapter_epub,
    build_rtl_epub,
    build_xxe_epub,
    build_zip_slip_epub,
    make_jpeg_bytes,
    make_png_bytes,
    make_svg_bytes,
)

ALL_FIXTURE_FACTORIES: tuple[tuple[str, Callable[[], bytes]], ...] = (
    ("minimal_epub2", build_minimal_epub2),
    ("minimal_epub3", build_minimal_epub3),
    ("malformed_html", build_malformed_html_epub),
    ("mojibake_latin", build_mojibake_latin_epub),
    ("cjk_ruby_vertical", build_cjk_ruby_vertical_epub),
    ("rtl", build_rtl_epub),
    ("kepub", build_kepub_epub),
    ("oversized_chapter", build_oversized_chapter_epub),
    ("light_novel_spread", build_light_novel_spread_epub),
    ("broken_toc", build_broken_toc_epub),
    ("drm_encryption", lambda: build_drm_epub("encryption")),
    ("drm_rights", lambda: build_drm_epub("rights")),
    ("font_obfuscation", build_font_obfuscation_epub),
    ("complex_css_tables_footnotes", build_complex_css_tables_footnotes_epub),
    ("zip_slip", build_zip_slip_epub),
    ("xxe", build_xxe_epub),
)

VALID_FIXTURE_FACTORIES: tuple[tuple[str, Callable[[], bytes]], ...] = (
    ("minimal_epub2", build_minimal_epub2),
    ("minimal_epub3", build_minimal_epub3),
    ("mojibake_latin", build_mojibake_latin_epub),
    ("cjk_ruby_vertical", build_cjk_ruby_vertical_epub),
    ("rtl", build_rtl_epub),
    ("kepub", build_kepub_epub),
    ("oversized_chapter", build_oversized_chapter_epub),
    ("light_novel_spread", build_light_novel_spread_epub),
    ("font_obfuscation", build_font_obfuscation_epub),
    ("complex_css_tables_footnotes", build_complex_css_tables_footnotes_epub),
)


def _read_zip_member(epub_bytes: bytes, member: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(epub_bytes), "r") as zf:
        return zf.read(member)


def _list_zip_members(epub_bytes: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(epub_bytes), "r") as zf:
        return zf.namelist()


@pytest.mark.unit
@pytest.mark.parametrize(("name", "factory"), ALL_FIXTURE_FACTORIES)
def test_all_fixtures_are_byte_deterministic(
    name: str,
    factory: Callable[[], bytes],
) -> None:
    first = factory()
    second = factory()
    assert len(first) > 0, f"{name} produced empty bytes"
    assert first == second, f"{name} fixture is not byte-deterministic"


@pytest.mark.unit
@pytest.mark.parametrize(("name", "factory"), VALID_FIXTURE_FACTORIES)
def test_valid_fixtures_pass_structural_assertions(
    name: str,
    factory: Callable[[], bytes],
) -> None:
    epub_bytes = factory()
    entries = assert_valid_epub_zip(epub_bytes)
    assert entries[0].filename == "mimetype", name
    opf = assert_opf_manifest_and_spine_valid(epub_bytes)
    assert len(opf.spine_idrefs) >= 1
    docs = assert_valid_xhtml_documents(epub_bytes)
    assert len(docs) >= 1
    toc = assert_toc_targets_resolve(epub_bytes)
    assert len(toc.ncx_targets) > 0 or len(toc.nav_targets) > 0


@pytest.mark.unit
def test_stored_media_zip_policy_assertion() -> None:
    deflated_epub = build_minimal_epub3(store_media_uncompressed=False)
    with pytest.raises(AssertionError, match="ZIP_STORED"):
        assert_valid_epub_zip(deflated_epub, require_stored_media=True)

    stored_epub = build_minimal_epub3(store_media_uncompressed=True)
    entries = assert_valid_epub_zip(stored_epub, require_stored_media=True)
    cover_entry = next(e for e in entries if e.filename.endswith("cover.jpg"))
    assert cover_entry.compress_type == zipfile.ZIP_STORED


@pytest.mark.unit
def test_malformed_and_broken_fixtures_fail_expected_checks() -> None:
    malformed = build_malformed_html_epub()
    with pytest.raises(AssertionError, match="OS junk"):
        assert_valid_epub_zip(malformed)
    with pytest.raises(AssertionError, match="failed strict XML parsing"):
        assert_valid_xhtml_documents(malformed)

    broken_toc = build_broken_toc_epub()
    assert_valid_epub_zip(broken_toc)
    assert_valid_xhtml_documents(broken_toc)
    with pytest.raises(AssertionError, match="missing"):
        assert_toc_targets_resolve(broken_toc)

    zip_slip = build_zip_slip_epub()
    assert "../escaped.txt" in _list_zip_members(zip_slip)
    with pytest.raises(AssertionError, match="Unsafe archive path"):
        assert_valid_epub_zip(zip_slip)


@pytest.mark.unit
def test_multilingual_kepub_and_complex_fixture_markers() -> None:
    mojibake_xhtml = _read_zip_member(build_mojibake_latin_epub(), "OEBPS/text/ch01.xhtml")
    assert_multilingual_text_preserved(
        mojibake_xhtml,
        ("PerchÃ©", "ﬁgura", "perché", "caffè", "naïve", "über", "Łódź", "résumé"),
    )

    cjk_epub = build_cjk_ruby_vertical_epub()
    cjk_xhtml = _read_zip_member(cjk_epub, "OEBPS/text/ch01.xhtml")
    cjk_css = _read_zip_member(cjk_epub, "OEBPS/styles/vertical.css").decode("utf-8")
    assert_multilingual_text_preserved(
        cjk_xhtml,
        ("漢字", "かんじ", "東京", "とうきょう", "「こんにちは、世界。」"),
        require_ruby=True,
    )
    assert "writing-mode: vertical-rl" in cjk_css

    rtl_epub = build_rtl_epub()
    rtl_xhtml = _read_zip_member(rtl_epub, "OEBPS/text/ch01.xhtml")
    rtl_opf = _read_zip_member(rtl_epub, "OEBPS/content.opf").decode("utf-8")
    assert_multilingual_text_preserved(
        rtl_xhtml,
        ("مرحبا بالعالم", "ISBN 978-0-123456-78-9", "שלום עולם"),
        require_rtl_dir=True,
    )
    assert 'page-progression-direction="rtl"' in rtl_opf

    kepub_xhtml = _read_zip_member(build_kepub_epub(), "OEBPS/text/ch01.xhtml").decode("utf-8")
    assert 'class="koboSpan"' in kepub_xhtml

    complex_epub = build_complex_css_tables_footnotes_epub()
    complex_css = _read_zip_member(complex_epub, "OEBPS/styles/main.css").decode("utf-8")
    complex_xhtml = _read_zip_member(complex_epub, "OEBPS/text/ch01.xhtml").decode("utf-8")
    assert "@font-face" in complex_css
    assert ".never-used-selector" in complex_css
    assert "<table>" in complex_xhtml
    assert 'epub:type="noteref"' in complex_xhtml
    assert 'epub:type="footnote"' in complex_xhtml
    assert '<span id="fn2">' in complex_xhtml
    assert "OEBPS/styles/empty.css" in _list_zip_members(complex_epub)
    assert "OEBPS/fonts/custom.ttf" in _list_zip_members(complex_epub)


@pytest.mark.unit
def test_oversized_spread_drm_and_image_assertions() -> None:
    oversized = build_oversized_chapter_epub(target_kb=160)
    ch01_bytes = _read_zip_member(oversized, "OEBPS/text/ch01.xhtml")
    assert len(ch01_bytes) >= 160 * 1024
    ch02_text = _read_zip_member(oversized, "OEBPS/text/ch02.xhtml").decode("utf-8")
    assert 'href="ch01.xhtml#part-10"' in ch02_text

    ln_epub = build_light_novel_spread_epub()
    spread_bytes = _read_zip_member(ln_epub, "OEBPS/images/spread.jpg")
    progressive_bytes = _read_zip_member(ln_epub, "OEBPS/images/progressive.jpg")
    assert assert_jpeg_is_baseline_sof0(spread_bytes) == (1200, 800)
    assert assert_image_dimensions_within(spread_bytes, 1200, 800) == (1200, 800)
    with pytest.raises(AssertionError, match="exceed limit"):
        assert_image_dimensions_within(spread_bytes, 480, 800)

    with Image.open(io.BytesIO(spread_bytes)) as img:
        gray = img.convert("L")
        left_pixel = gray.getpixel((100, 400))
        right_pixel = gray.getpixel((1100, 400))
        assert isinstance(left_pixel, int) and isinstance(right_pixel, int)
        assert left_pixel - right_pixel > 100

    with pytest.raises(AssertionError, match="progressive SOF2"):
        assert_jpeg_is_baseline_sof0(progressive_bytes)

    assert assert_jpeg_is_baseline_sof0(make_jpeg_bytes(200, 300, progressive=False)) == (200, 300)
    assert assert_image_dimensions_within(make_png_bytes(120, 80), 200, 200) == (120, 80)
    assert b"<svg" in make_svg_bytes(100, 50)

    drm_enc = build_drm_epub("encryption")
    assert "META-INF/encryption.xml" in _list_zip_members(drm_enc)
    assert b"ch01.xhtml" in _read_zip_member(drm_enc, "META-INF/encryption.xml")

    drm_rights = build_drm_epub("rights")
    assert "META-INF/rights.xml" in _list_zip_members(drm_rights)

    font_obf = build_font_obfuscation_epub()
    enc_xml = _read_zip_member(font_obf, "META-INF/encryption.xml").decode("utf-8")
    assert "fonts/book.ttf" in enc_xml
    assert "ch01.xhtml" not in enc_xml


@pytest.mark.unit
def test_assertions_xml_parser_blocks_xxe() -> None:
    xxe_epub = build_xxe_epub()
    assert_valid_epub_zip(xxe_epub)
    docs = assert_valid_xhtml_documents(xxe_epub)
    doc = docs["OEBPS/text/ch01.xhtml"]
    rendered_text = "".join(doc.itertext())
    assert "root:x:0:0" not in rendered_text
    assert "Payload:" in rendered_text
