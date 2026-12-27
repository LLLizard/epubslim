"""End-to-end tests for Sprint 2 S2-04 tables/footnotes and Vertical Slice 1 integration."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from lxml import etree
from tests.testkit import (
    AssetSpec,
    ChapterSpec,
    EpubSpec,
    NavEntry,
    RawEntrySpec,
    assert_multilingual_text_preserved,
    assert_opf_manifest_and_spine_valid,
    assert_toc_targets_resolve,
    assert_valid_epub_zip,
    assert_valid_xhtml_documents,
    build_complex_css_tables_footnotes_epub,
    build_epub_bytes,
)

from epubslim.core.contracts import DomOptions, ErrorCode, PresetId, ProcessingOptions
from epubslim.core.profiles import resolve_processing_options
from epubslim.core.xhtml import EPUB_NS, XHTML_NS, XML_NS
from epubslim.engine.pipeline import process_epub

pytestmark = pytest.mark.e2e

_NS = {"x": XHTML_NS, "epub": EPUB_NS}
_DUMMY_TTF = b"\x00\x01\x00\x00\x00\x00" + b"FAKEFONT" * 32


def _strict_parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)


def test_pipeline_linearizes_tables_and_hoists_footnotes_deterministically(
    tmp_path: Path,
) -> None:
    src = tmp_path / "complex.epub"
    out1 = tmp_path / "complex_out1.epub"
    out2 = tmp_path / "complex_out2.epub"
    src.write_bytes(build_complex_css_tables_footnotes_epub())

    rep1 = process_epub(src, out1, ProcessingOptions())
    rep2 = process_epub(src, out2, ProcessingOptions())
    assert rep1.success is True
    assert rep2.success is True
    assert rep1.error_code is ErrorCode.OK
    assert rep1.stats.tables_linearized == 1
    assert rep1.stats.footnotes_normalized == 1
    assert out1.read_bytes() == out2.read_bytes()

    out_bytes = out1.read_bytes()
    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out_bytes)
    assert_valid_xhtml_documents(out_bytes)
    assert_toc_targets_resolve(out_bytes)

    with zipfile.ZipFile(out1, "r") as zf:
        ch_bytes = zf.read("OEBPS/text/ch01.xhtml")
        ch_root = etree.fromstring(ch_bytes, parser=_strict_parser())

    # Wide 5-column table was linearized with zero data loss and zero nested <p>.
    assert not ch_root.xpath("//x:table", namespaces=_NS)
    rows = ch_root.xpath("//x:div[@class='epubslim-table-row']", namespaces=_NS)
    assert len(rows) == 2
    row1_text = "".join(rows[0].itertext())
    row2_text = "".join(rows[1].itertext())
    for expected in ("Code: A1", "Region: North", "Year: 2024", "Metric: 42.5", "Notes: Baseline"):
        assert expected in row1_text
    for expected in ("Code: B2", "Region: South", "Year: 2025", "Metric: 61.0", "Notes: Updated"):
        assert expected in row2_text

    # EPUB 3 noteref & aside footnote are preserved; legacy <span id="fn2"> is hoisted to <p>.
    assert len(ch_root.xpath("//x:a[@epub:type='noteref' and @href='#fn1']", namespaces=_NS)) == 1
    assert len(ch_root.xpath("//x:aside[@epub:type='footnote' and @id='fn1']", namespaces=_NS)) == 1
    hoisted_fn2 = ch_root.xpath("//x:p[@id='fn2']", namespaces=_NS)
    assert len(hoisted_fn2) == 1
    assert "".join(hoisted_fn2[0].itertext()) == "Legacy inline span footnote target."
    assert not hoisted_fn2[0].xpath(".//x:span", namespaces=_NS)

    # Opt-out flags & Light Novel preset preserve tables and skip footnote hoisting when disabled.
    out_optout = tmp_path / "optout.epub"
    rep_optout = process_epub(
        src,
        out_optout,
        ProcessingOptions(
            dom=DomOptions(linearize_tables=False, normalize_footnotes=False),
        ),
    )
    assert rep_optout.success is True
    assert rep_optout.stats.tables_linearized == 0
    assert rep_optout.stats.footnotes_normalized == 0
    with zipfile.ZipFile(out_optout, "r") as zf:
        opt_root = etree.fromstring(zf.read("OEBPS/text/ch01.xhtml"), parser=_strict_parser())
    assert len(opt_root.xpath("//x:table", namespaces=_NS)) == 1
    assert len(opt_root.xpath("//x:p/x:span[@id='fn2']", namespaces=_NS)) == 1

    out_ln = tmp_path / "light_novel.epub"
    rep_ln = process_epub(src, out_ln, resolve_processing_options(PresetId.LIGHT_NOVEL))
    assert rep_ln.success is True
    assert rep_ln.stats.tables_linearized == 0
    assert rep_ln.stats.footnotes_normalized == 1
    with zipfile.ZipFile(out_ln, "r") as zf:
        ln_root = etree.fromstring(zf.read("OEBPS/text/ch01.xhtml"), parser=_strict_parser())
    assert len(ln_root.xpath("//x:table", namespaces=_NS)) == 1


def test_pipeline_vertical_slice1_combined_multilingual_dom_css_tables_footnotes(
    tmp_path: Path,
) -> None:
    """Consolidated Vertical Slice 1 E2E: DOM, text, CSS, tables, and footnotes."""
    css = (
        '@font-face { font-family: "VendorSerif"; src: url("../fonts/vendor.ttf"); }\n'
        'body { font-family: "VendorSerif", serif; color: #222; text-align: justify; }\n'
        ".rtl-block { direction: rtl; text-align: right; position: fixed; }\n"
        ".cjk-vert { writing-mode: vertical-rl; -webkit-writing-mode: vertical-rl; }\n"
        "table.wide-only { border-collapse: collapse; }\n"
        ".dead-rule { padding: 90px; }\n"
    )
    ch1_body = (
        "<!-- strip me -->"
        '<script type="text/javascript">console.log("x");</script>'
        '<h1><span class="koboSpan" id="kobo.1.1">Capitolo Primo</span></h1>'
        '<p style="color: #444; font-size: 16px;">'
        '<span class="koboSpan" id="kobo.2.1">PerchÃ© lâ€™estate Ã¨ cosÃ¬ calda â€” '
        "con ﬁgure e spazi   multipli</span>"
        '<a epub:type="noteref" id="ref1" href="#fn1">1</a> '
        '<a href="#fn2">2</a>.</p>'
        '<p class="cjk-vert" xml:lang="ja">'
        "<ruby><rb>漢字</rb><rt>かんじ</rt></ruby>と「世界」。</p>"
        '<p class="rtl-block" dir="rtl" xml:lang="ar">مرحبا بالعالم '
        '<span dir="ltr">ISBN 978-0-123456-78-9</span></p>'
        '<table id="tbl-multi" class="wide-only">'
        "<thead><tr><th>Lingua</th><th>Testo</th><th>Nota</th></tr></thead>"
        "<tbody>"
        '<tr id="row-it"><td>Italiano</td><td>CittÃ\xa0 e caffÃ¨</td>'
        '<td><a href="#fn1">Vedi nota</a></td></tr>'
        "<tr><td>日本語</td><td><ruby>東京<rt>とうきょう</rt></ruby></td><td>OK</td></tr>"
        "</tbody>"
        "</table>"
        '<table id="layout-1col"><tr><td><p>Unwrapped single-column block.</p></td></tr></table>'
        "<table><tr><th>K</th><th>V</th></tr><tr><td>A</td><td>1</td></tr></table>"
        '<p><a id="fn1"/>Prima nota con caffÃ¨ e <a href="#ref1">ritorno</a>.</p>'
        '<aside epub:type="footnote"><p><span id="fn2">Seconda nota EPUB 3.</span></p></aside>'
    )
    ch1_raw = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops">\n'
        "<head><title>Capitolo Primo</title>"
        '<link rel="stylesheet" type="text/css" href="../styles/book.css"/></head>\n'
        f"<body>{ch1_body}</body></html>"
    ).encode()
    spec = EpubSpec(
        version="3.0",
        title="Omnibus Slice 1",
        author="Autore Test",
        language="it_IT",
        extra_metadata_xml=(
            '    <meta name="calibre:series" content="Collana"/>\n'
            '    <meta name="calibre:series_index" content="2"/>\n'
            '    <meta name="kobo:version" content="1.0"/>'
        ),
        stylesheets=(
            AssetSpec(
                href="styles/book.css",
                data=css.encode("utf-8"),
                media_type="text/css",
                id="css-book",
            ),
        ),
        assets=(
            AssetSpec(
                href="fonts/vendor.ttf",
                data=_DUMMY_TTF,
                media_type="font/ttf",
                id="font-vendor",
            ),
            AssetSpec(
                href="styles/page-template.xpgt",
                data=b"<ade:template xmlns:ade='http://ns.adobe.com/2006/ade'/>",
                media_type="application/vnd.adobe-page-template+xml",
                id="xpgt-1",
            ),
        ),
        raw_entries=(RawEntrySpec(arcname=".DS_Store", data=b"junk"),),
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Capitolo Primo",
                raw_bytes=ch1_raw,
            ),
        ),
        nav_entries=(
            NavEntry(
                title="Capitolo Primo",
                href="text/ch01.xhtml",
                children=(NavEntry(title="Tabella", href="text/ch01.xhtml#tbl-multi"),),
            ),
        ),
    )

    src = tmp_path / "slice1.kepub.epub"
    out = tmp_path / "slice1_out.epub"
    src.write_bytes(build_epub_bytes(spec))

    rep = process_epub(src, out, ProcessingOptions(original_filename="slice1.kepub.epub"))
    assert rep.success is True
    assert rep.error_code is ErrorCode.OK
    assert rep.stats.fonts_removed == 1
    assert rep.stats.scripts_media_removed >= 2
    assert rep.stats.spans_unwrapped >= 2
    assert rep.stats.tables_linearized == 2  # 1 wide linearized + 1 single-col unwrapped
    assert rep.stats.footnotes_normalized == 2
    assert rep.stats.text_fixes.encoding_fixes >= 5
    assert rep.stats.text_fixes.ligature_fixes >= 1
    assert rep.stats.text_fixes.whitespace_fixes >= 1

    out_bytes = out.read_bytes()
    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out_bytes)
    assert_valid_xhtml_documents(out_bytes)
    assert_toc_targets_resolve(out_bytes)

    with zipfile.ZipFile(out, "r") as zf:
        names = set(zf.namelist())
        assert "OEBPS/fonts/vendor.ttf" not in names
        assert "OEBPS/styles/page-template.xpgt" not in names
        assert ".DS_Store" not in names

        book_css = zf.read("OEBPS/styles/book.css").decode("utf-8")
        assert "@font-face" not in book_css
        assert "VendorSerif" not in book_css
        assert ".dead-rule" not in book_css
        assert "table.wide-only" not in book_css  # pruned because wide-only table was linearized
        assert "direction:rtl" in book_css
        assert "writing-mode:vertical-rl" in book_css

        ch_bytes = zf.read("OEBPS/text/ch01.xhtml")
        ch_root = etree.fromstring(ch_bytes, parser=_strict_parser())
        opf_root = etree.fromstring(zf.read("OEBPS/content.opf"), parser=_strict_parser())

    # BCP-47 language normalized on OPF & propagated to XHTML.
    lang_el = opf_root.find(".//{http://purl.org/dc/elements/1.1/}language")
    assert lang_el is not None and lang_el.text == "it"
    assert ch_root.get(f"{{{XML_NS}}}lang") == "it"

    # Exactly 1 compact 2-col table remains; wide & 1-col layout tables are transformed.
    assert len(ch_root.xpath("//x:table", namespaces=_NS)) == 1
    assert len(ch_root.xpath("//x:div[@class='epubslim-table-row']", namespaces=_NS)) == 2
    assert len(ch_root.xpath("//x:div[@id='tbl-multi']", namespaces=_NS)) == 1
    assert len(ch_root.xpath("//x:p[@id='layout-1col']", namespaces=_NS)) == 1
    assert len(ch_root.xpath("//x:div[@id='row-it']", namespaces=_NS)) == 1

    # Footnotes hoisted cleanly and epub:type semantics preserved.
    assert len(ch_root.xpath("//x:a[@epub:type='noteref' and @id='ref1']", namespaces=_NS)) == 1
    assert len(ch_root.xpath("//x:p[@id='fn1']", namespaces=_NS)) == 1
    assert (
        len(ch_root.xpath("//x:aside[@epub:type='footnote']/x:p[@id='fn2']", namespaces=_NS)) == 1
    )

    # Multilingual text, mojibake repair inside linearized table & footnotes, CJK ruby, RTL intact.
    assert b"koboSpan" not in ch_bytes
    assert b"<script" not in ch_bytes
    assert b"<!--" not in ch_bytes
    assert_multilingual_text_preserved(
        ch_bytes,
        [
            "Perché l\u2019estate è così calda — con figure e spazi multipli",
            "漢字",
            "かんじ",
            "東京",
            "とうきょう",
            "مرحبا بالعالم",
            "ISBN 978-0-123456-78-9",
            "Lingua: Italiano",
            "Testo: Città e caffè",
            "Unwrapped single-column block.",
            "Prima nota con caffè e ritorno.",
            "Seconda nota EPUB 3.",
        ],
        require_ruby=True,
        require_rtl_dir=True,
    )
