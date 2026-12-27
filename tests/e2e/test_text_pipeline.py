"""End-to-end tests for Sprint 2 S2-02 multilingual text cleanup and BCP-47 normalization."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from lxml import etree
from tests.testkit import (
    ChapterSpec,
    EpubSpec,
    assert_multilingual_text_preserved,
    assert_opf_manifest_and_spine_valid,
    assert_toc_targets_resolve,
    assert_valid_epub_zip,
    assert_valid_xhtml_documents,
    build_cjk_ruby_vertical_epub,
    build_epub_bytes,
    build_mojibake_latin_epub,
    build_rtl_epub,
)

from epubslim.core.contracts import (
    ErrorCode,
    MetadataOptions,
    ProcessingOptions,
    ProgressEvent,
    StructureOptions,
    TextCleanOptions,
)
from epubslim.core.xhtml import XML_NS
from epubslim.engine.pipeline import process_epub

pytestmark = pytest.mark.e2e


def test_pipeline_repairs_mojibake_ligatures_whitespace_and_preserves_typography(
    tmp_path: Path,
) -> None:
    src = tmp_path / "mojibake_it.epub"
    out_default1 = tmp_path / "out_default1.epub"
    out_default2 = tmp_path / "out_default2.epub"
    out_ascii_quotes = tmp_path / "out_ascii_quotes.epub"
    src.write_bytes(build_mojibake_latin_epub())

    events: list[ProgressEvent] = []
    rep1 = process_epub(src, out_default1, ProcessingOptions(), events.append)
    rep2 = process_epub(src, out_default2, ProcessingOptions())

    assert rep1.success is True
    assert rep2.success is True
    assert rep1.error_code is ErrorCode.OK
    assert rep1.stats.text_fixes.encoding_fixes >= 7
    assert rep1.stats.text_fixes.ligature_fixes >= 3
    assert rep1.stats.text_fixes.whitespace_fixes >= 1
    assert rep1.stats.text_fixes.quote_fixes == 0
    assert rep1.stats.text_fixes.punctuation_fixes == 0
    assert any(e.step_id == "text_cleanup" for e in events)
    assert [e.percent for e in events] == sorted(e.percent for e in events)

    # Byte-for-byte deterministic output.
    out_bytes = out_default1.read_bytes()
    assert out_bytes == out_default2.read_bytes()

    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out_bytes)
    assert_valid_xhtml_documents(out_bytes)
    assert_toc_targets_resolve(out_bytes)

    with zipfile.ZipFile(out_default1, "r") as zf:
        ch_bytes = zf.read("OEBPS/text/ch01.xhtml")
        ch_text = ch_bytes.decode("utf-8")

    # Mojibake, ligatures, and multi-spaces repaired; typographic apostrophe & em-dash preserved.
    assert_multilingual_text_preserved(
        ch_bytes,
        [
            "Perché l\u2019estate è così calda — disse davanti al caffè di città.",
            "La figura segue il flusso tipografico con spazi multipli.",
            "Testo pulito già valido: perché, caffè, naïve, über, Łódź, résumé, ¿cómo estás?",
        ],
    )
    assert "Ã©" not in ch_text
    assert "â€™" not in ch_text
    assert "\ufb01" not in ch_text
    assert "\ufb02" not in ch_text

    # Opt-in normalize_quotes=True converts typographic quotes/em-dash after mojibake repair.
    rep_opt = process_epub(
        src,
        out_ascii_quotes,
        ProcessingOptions(text=TextCleanOptions(normalize_quotes=True)),
    )
    assert rep_opt.success is True
    assert rep_opt.stats.text_fixes.encoding_fixes >= 7
    assert rep_opt.stats.text_fixes.quote_fixes >= 2
    with zipfile.ZipFile(out_ascii_quotes, "r") as zf:
        opt_text = zf.read("OEBPS/text/ch01.xhtml").decode("utf-8")
    assert "Perché l'estate è così calda -- disse davanti al caffè di città." in opt_text


def test_pipeline_normalizes_language_and_preserves_cjk_rtl_cyrillic_greek(
    tmp_path: Path,
) -> None:
    # 1. Book with ISO 639-2 / locale language ('it_IT') and chapter missing xml:lang,
    #    plus Cyrillic and Greek passages that must suffer zero corruption.
    multi_raw_chapter = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml">\n'
        "<head><title>Multilingua</title></head>\n"
        "<body>\n"
        "<h1>Capitolo Uno</h1>\n"
        "<p>PerchÃ© il testo italiano funziona.</p>\n"
        "<p>Кириллица: «Привет, мир!» — без искажений.</p>\n"
        "<p>Ελληνικά: Καλημέρα κόσμε — χωρίς αλλοίωση.</p>\n"
        "</body></html>"
    ).encode()
    multi_spec = EpubSpec(
        version="3.0",
        title="Libro Multilingua",
        author="Autore",
        language="it_IT",
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Capitolo Uno",
                raw_bytes=multi_raw_chapter,
            ),
        ),
    )
    multi_src = tmp_path / "multi.epub"
    multi_out = tmp_path / "multi_out.epub"
    multi_src.write_bytes(build_epub_bytes(multi_spec))

    rep = process_epub(
        multi_src,
        multi_out,
        ProcessingOptions(
            metadata=MetadataOptions(
                filename_format="custom",
                filename_template="{title} [{language}]",
            )
        ),
    )
    assert rep.success is True
    assert rep.output_filename == "Libro Multilingua [it].epub"
    assert_valid_epub_zip(multi_out.read_bytes(), require_stored_media=True)
    assert_valid_xhtml_documents(multi_out.read_bytes())

    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    with zipfile.ZipFile(multi_out, "r") as zf:
        opf_root = etree.fromstring(zf.read("OEBPS/content.opf"), parser=parser)
        lang_el = opf_root.find(".//{http://purl.org/dc/elements/1.1/}language")
        assert lang_el is not None and lang_el.text == "it"

        ch_bytes = zf.read("OEBPS/text/ch01.xhtml")
        ch_root = etree.fromstring(ch_bytes, parser=parser)
        assert ch_root.get(f"{{{XML_NS}}}lang") == "it"

    assert_multilingual_text_preserved(
        ch_bytes,
        [
            "Perché il testo italiano funziona.",
            "Кириллица: «Привет, мир!» — без искажений.",
            "Ελληνικά: Καλημέρα κόσμε — χωρίς αλλοίωση.",
        ],
    )

    # 2. Undetermined language ('und') falls back to StructureOptions.default_language.
    und_spec = EpubSpec(
        version="3.0",
        title="Undetermined Lang",
        author="Author",
        language="und",
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Ch 1",
                raw_bytes=(
                    b'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Ch 1</title></head>'
                    b"<body><h1>Ch 1</h1><p>Bonjour.</p></body></html>"
                ),
            ),
        ),
    )
    und_src = tmp_path / "und.epub"
    und_out = tmp_path / "und_out.epub"
    und_src.write_bytes(build_epub_bytes(und_spec))

    und_rep = process_epub(
        und_src,
        und_out,
        ProcessingOptions(structure=StructureOptions(default_language="fre")),
    )
    assert und_rep.success is True
    with zipfile.ZipFile(und_out, "r") as zf:
        opf_und = etree.fromstring(zf.read("OEBPS/content.opf"), parser=parser)
        lang_und = opf_und.find(".//{http://purl.org/dc/elements/1.1/}language")
        assert lang_und is not None and lang_und.text == "fr"
        ch_und = etree.fromstring(zf.read("OEBPS/text/ch01.xhtml"), parser=parser)
        assert ch_und.get(f"{{{XML_NS}}}lang") == "fr"

    # 3. CJK and RTL books pass through with zero text corruption (including opt-in punctuation).
    cjk_src = tmp_path / "cjk.epub"
    cjk_out = tmp_path / "cjk_out.epub"
    cjk_src.write_bytes(build_cjk_ruby_vertical_epub())
    cjk_rep = process_epub(
        cjk_src,
        cjk_out,
        ProcessingOptions(text=TextCleanOptions(fix_punctuation=True)),
    )
    assert cjk_rep.success is True
    assert cjk_rep.stats.text_fixes.encoding_fixes == 0
    assert cjk_rep.stats.text_fixes.punctuation_fixes == 0
    with zipfile.ZipFile(cjk_out, "r") as zf:
        assert_multilingual_text_preserved(
            zf.read("OEBPS/text/ch01.xhtml"),
            [
                "第一章",
                "漢字",
                "かんじ",
                "東京",
                "とうきょう",
                "「こんにちは、世界。」— 縦書きの本文テスト。",
            ],
            require_ruby=True,
        )

    rtl_src = tmp_path / "rtl.epub"
    rtl_out = tmp_path / "rtl_out.epub"
    rtl_src.write_bytes(build_rtl_epub())
    rtl_rep = process_epub(rtl_src, rtl_out, ProcessingOptions())
    assert rtl_rep.success is True
    assert rtl_rep.stats.text_fixes.encoding_fixes == 0
    with zipfile.ZipFile(rtl_out, "r") as zf:
        assert_multilingual_text_preserved(
            zf.read("OEBPS/text/ch01.xhtml"),
            ["الفصل الأول", "مرحبا بالعالم", "ISBN 978-0-123456-78-9", "שלום עולם"],
            require_rtl_dir=True,
        )
