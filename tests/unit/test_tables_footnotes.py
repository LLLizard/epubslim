"""Pure offline unit tests for epubslim.core.tables_footnotes."""

from __future__ import annotations

import pytest
from lxml import etree

import epubslim.core as core
from epubslim.core.tables_footnotes import (
    TABLE_CAPTION_CLASS,
    TABLE_ROW_CLASS,
    TABLE_WRAPPER_CLASS,
    linearize_tables,
    normalize_footnotes,
)
from epubslim.core.xhtml import EPUB_NS, XHTML_NS, local_name, parse_xhtml, serialize_xhtml

pytestmark = pytest.mark.unit

_NS = {"x": XHTML_NS, "epub": EPUB_NS}


def _wrap_body(body_html: str) -> etree._Element:
    raw = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops">\n'
        "<head><title>Test</title></head>\n"
        f"<body>{body_html}</body></html>"
    )
    return parse_xhtml(raw)


def _assert_no_nested_paragraphs(doc: etree._Element) -> None:
    for p in doc.xpath("//x:p", namespaces=_NS):
        nested = p.xpath(".//x:p", namespaces=_NS)
        assert not nested, f"Nested <p> detected inside {etree.tostring(p, encoding='unicode')}"


def test_linearize_wide_table_with_thead_preserves_headers_links_and_ids() -> None:
    doc = _wrap_body(
        '<table id="tbl-metrics">'
        '<caption id="cap-1">Annual <em>Metrics</em></caption>'
        "<thead>"
        '<tr><th id="hdr-code">Code:</th><th>Region</th><th>Year</th><th>Details</th></tr>'
        "</thead>"
        "<tbody>"
        '<tr id="row-1">'
        '<td id="cell-a1">A1</td>'
        "<td>North</td>"
        "<td>2024</td>"
        '<td><p>See <a href="ch02.xhtml#sec1">report</a></p><p>Second note</p></td>'
        "</tr>"
        "</tbody>"
        "<tfoot>"
        '<tr id="row-total"><td>Total</td><td>All</td><td>2024</td><td>100%</td></tr>'
        "</tfoot>"
        "</table>"
    )

    res = linearize_tables(doc)
    assert res.tables_linearized == 1
    assert res.tables_unwrapped == 0
    assert not doc.xpath("//x:table", namespaces=_NS)
    _assert_no_nested_paragraphs(doc)

    # Wrapper preserves table id, caption block preserves caption id & inline markup.
    wrapper = doc.xpath(f"//x:div[@class='{TABLE_WRAPPER_CLASS}']", namespaces=_NS)
    assert len(wrapper) == 1
    assert wrapper[0].get("id") == "tbl-metrics"

    caption = doc.xpath(f"//x:p[@class='{TABLE_CAPTION_CLASS}']", namespaces=_NS)
    assert len(caption) == 1
    assert caption[0].get("id") == "cap-1"
    assert "".join(caption[0].itertext()) == "Annual Metrics"

    rows = doc.xpath(f"//x:div[@class='{TABLE_ROW_CLASS}']", namespaces=_NS)
    assert len(rows) == 2
    assert rows[0].get("id") == "row-1"
    assert rows[1].get("id") == "row-total"

    # Header already ending with ':' must not produce double colon 'Code::'.
    row1_texts = ["".join(p.itertext()) for p in rows[0].xpath("./x:p", namespaces=_NS)]
    assert "Code: A1" in row1_texts
    assert "Code::" not in "".join(rows[0].itertext())
    assert "Region: North" in row1_texts
    assert "Year: 2024" in row1_texts
    assert "Details:" in row1_texts
    assert "See report" in row1_texts
    assert "Second note" in row1_texts

    # Links and every ID on table, caption, th, tr, td are preserved with zero loss.
    all_ids = {el.get("id") for el in doc.iter() if isinstance(el.tag, str) and el.get("id")}
    assert {"tbl-metrics", "cap-1", "hdr-code", "row-1", "cell-a1", "row-total"}.issubset(all_ids)
    links = doc.xpath("//x:a/@href", namespaces=_NS)
    assert links == ["ch02.xhtml#sec1"]

    # Output serializes cleanly to strict UTF-8 XML.
    strict_parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    etree.fromstring(serialize_xhtml(doc), parser=strict_parser)


def test_linearize_headerless_and_nested_tables_zero_data_loss() -> None:
    doc = _wrap_body(
        "<table>"
        "<tr>"
        '<td id="c1">Alpha</td>'
        '<td id="c2">Beta <a href="#ref">link</a></td>'
        "<td>"
        "<table>"
        "<tr><th>K1</th><th>K2</th><th>K3</th></tr>"
        "<tr><td>V1</td><td>V2</td><td>V3</td></tr>"
        "</table>"
        "</td>"
        "</tr>"
        "<tr>"
        "<td>Gamma</td><td>Delta</td><td>Epsilon</td>"
        "</tr>"
        "</table>"
    )

    res = linearize_tables(doc)
    assert res.tables_linearized == 2
    assert not doc.xpath("//x:table", namespaces=_NS)
    _assert_no_nested_paragraphs(doc)

    full_text = "".join(doc.itertext())
    for expected in (
        "Alpha",
        "Beta",
        "link",
        "K1: V1",
        "K2: V2",
        "K3: V3",
        "Gamma; Delta; Epsilon",
    ):
        assert expected in full_text

    all_ids = {el.get("id") for el in doc.iter() if isinstance(el.tag, str) and el.get("id")}
    assert {"c1", "c2"}.issubset(all_ids)
    assert doc.xpath("//x:a/@href", namespaces=_NS) == ["#ref"]


def test_single_column_unwrap_and_two_column_legibility_heuristic() -> None:
    # 1. Single-column layout wrapper table is unwrapped directly (no .epubslim-table-row).
    doc_1col = _wrap_body(
        '<table id="layout-box"><tbody>'
        '<tr id="tr-1"><td><p>Wrapped paragraph one.</p></td></tr>'
        '<tr><td id="td-2">Bare inline text with <em>emphasis</em>.</td></tr>'
        "</tbody></table>"
    )
    res_1col = linearize_tables(doc_1col)
    assert res_1col.tables_unwrapped == 1
    assert res_1col.tables_linearized == 0
    assert not doc_1col.xpath("//x:table", namespaces=_NS)
    assert not doc_1col.xpath(f"//x:div[@class='{TABLE_ROW_CLASS}']", namespaces=_NS)
    all_ids = {el.get("id") for el in doc_1col.iter() if isinstance(el.tag, str) and el.get("id")}
    assert {"layout-box", "tr-1", "td-2"}.issubset(all_ids)
    text_1col = "".join(doc_1col.itertext())
    assert "Wrapped paragraph one." in text_1col
    assert "Bare inline text with emphasis." in text_1col

    # 2. Compact 2-column table stays as <table>.
    doc_2col_compact = _wrap_body(
        "<table>"
        "<tr><th>Year</th><th>City</th></tr>"
        "<tr><td>2024</td><td>Rome</td></tr>"
        "<tr><td>2025</td><td>Milan</td></tr>"
        "</table>"
    )
    res_compact = linearize_tables(doc_2col_compact)
    assert res_compact.tables_linearized == 0
    assert res_compact.tables_unwrapped == 0
    assert len(doc_2col_compact.xpath("//x:table", namespaces=_NS)) == 1

    # 3. Wide 2-column table exceeding small-screen legibility bounds is linearized.
    doc_2col_wide = _wrap_body(
        "<table>"
        "<tr><th>Term</th><th>Definition</th></tr>"
        "<tr><td>E-Ink</td>"
        "<td>Electrophoretic paper display optimized for crisp reading on "
        "compact 4.3-inch screens.</td>"
        "</tr>"
        "</table>"
    )
    res_wide = linearize_tables(doc_2col_wide)
    assert res_wide.tables_linearized == 1
    assert not doc_2col_wide.xpath("//x:table", namespaces=_NS)
    rows = doc_2col_wide.xpath(f"//x:div[@class='{TABLE_ROW_CLASS}']", namespaces=_NS)
    assert len(rows) == 1
    assert "Term: E-Ink" in "".join(rows[0].itertext())
    assert "Definition: Electrophoretic paper display" in "".join(rows[0].itertext())


def test_linearize_table_preserves_multilingual_cjk_ruby_and_rtl() -> None:
    doc = _wrap_body(
        '<table dir="rtl" xml:lang="ar">'
        "<thead><tr><th>العنوان</th><th>日本語</th><th>Note</th></tr></thead>"
        "<tbody><tr>"
        '<td dir="rtl">مرحبا</td>'
        '<td xml:lang="ja"><ruby><rb>漢字</rb><rt>かんじ</rt></ruby></td>'
        "<td>Città &amp; café</td>"
        "</tr></tbody>"
        "</table>"
    )

    res = linearize_tables(doc)
    assert res.tables_linearized == 1
    assert not doc.xpath("//x:table", namespaces=_NS)

    serialized = serialize_xhtml(doc)
    strict_parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    reparsed = etree.fromstring(serialized, parser=strict_parser)

    tags = {local_name(el.tag) for el in reparsed.iter() if isinstance(el.tag, str)}
    assert {"ruby", "rb", "rt"}.issubset(tags)
    assert any(el.get("dir") == "rtl" for el in reparsed.iter() if isinstance(el.tag, str))
    full_text = "".join(reparsed.itertext())
    for expected in ("العنوان:", "مرحبا", "漢字", "かんじ", "Città & café"):
        assert expected in full_text


def test_normalize_footnotes_hoists_empty_and_inline_targets() -> None:
    doc = _wrap_body(
        '<p>Text with <a epub:type="noteref" href="#fn1">1</a>, '
        '<a href="#fn2">2</a>, <a href="#fn3">3</a>, '
        '<a epub:type="noteref" href="#fn4">4</a>, and <a href="#legacy5">5</a>.</p>'
        '<p><a id="fn1"/>Empty anchor footnote in paragraph.</p>'
        '<p><span id="fn2">Legacy inline span footnote target.</span></p>'
        '<ol><li><span id="fn3"/>Empty span in list item.</li></ol>'
        '<aside epub:type="footnote">'
        '<p><a id="fn4" href="#ref4">[4]</a> Backlink footnote.</p></aside>'
        '<div><a name="legacy5"/>Legacy HTML4 name anchor in div.</div>'
    )

    res = normalize_footnotes(doc)
    assert res.footnotes_normalized == 5

    p_fn1 = doc.xpath("//x:p[@id='fn1']", namespaces=_NS)
    assert len(p_fn1) == 1
    assert "".join(p_fn1[0].itertext()) == "Empty anchor footnote in paragraph."
    assert not p_fn1[0].xpath(".//x:a", namespaces=_NS)

    p_fn2 = doc.xpath("//x:p[@id='fn2']", namespaces=_NS)
    assert len(p_fn2) == 1
    assert "".join(p_fn2[0].itertext()) == "Legacy inline span footnote target."
    assert not p_fn2[0].xpath(".//x:span", namespaces=_NS)

    li_fn3 = doc.xpath("//x:li[@id='fn3']", namespaces=_NS)
    assert len(li_fn3) == 1
    assert "".join(li_fn3[0].itertext()) == "Empty span in list item."
    assert not li_fn3[0].xpath(".//x:span", namespaces=_NS)

    p_fn4 = doc.xpath("//x:aside[@epub:type='footnote']/x:p[@id='fn4']", namespaces=_NS)
    assert len(p_fn4) == 1
    backlinks = p_fn4[0].xpath("./x:a[@href='#ref4']", namespaces=_NS)
    assert len(backlinks) == 1
    assert backlinks[0].get("id") is None

    div_legacy5 = doc.xpath("//x:div[@id='legacy5']", namespaces=_NS)
    assert len(div_legacy5) == 1
    assert "".join(div_legacy5[0].itertext()) == "Legacy HTML4 name anchor in div."


def test_normalize_footnotes_preserves_noteref_epub_type_and_conflicts() -> None:
    doc = _wrap_body(
        # 1. noteref at start of paragraph MUST NOT have its id hoisted.
        '<p><a epub:type="noteref" id="ref1" href="#fn1">1</a> Lead sentence.</p>'
        # 2. Existing block id MUST NOT be overwritten on conflict.
        '<p id="existing-id"><a id="fn1"/>Conflicting target.</p>'
        # 3. Anchor after leading text MUST NOT be hoisted.
        '<p>Preceding words <a id="fn-mid"/>after anchor.</p>'
        # 4. Existing epub:type="footnote" / "endnote" on aside stays intact.
        '<aside epub:type="footnote" id="fn-aside"><p>Aside footnote.</p></aside>'
        '<aside epub:type="endnote" id="en-aside"><p>Aside endnote.</p></aside>'
        # 5. Styled non-footnote dropcap span is untouched.
        '<p><span id="dropcap-1" class="dropcap">O</span>nce upon a time.</p>'
    )

    res = normalize_footnotes(doc)
    assert res.footnotes_normalized == 0

    noterefs = doc.xpath("//x:a[@epub:type='noteref' and @id='ref1']", namespaces=_NS)
    assert len(noterefs) == 1

    conflict_p = doc.xpath("//x:p[@id='existing-id']", namespaces=_NS)
    assert len(conflict_p) == 1
    assert len(conflict_p[0].xpath("./x:a[@id='fn1']", namespaces=_NS)) == 1

    assert len(doc.xpath("//x:a[@id='fn-mid']", namespaces=_NS)) == 1
    assert (
        len(doc.xpath("//x:aside[@epub:type='footnote' and @id='fn-aside']", namespaces=_NS)) == 1
    )
    assert len(doc.xpath("//x:aside[@epub:type='endnote' and @id='en-aside']", namespaces=_NS)) == 1
    assert len(doc.xpath("//x:span[@id='dropcap-1' and @class='dropcap']", namespaces=_NS)) == 1


def test_linearize_tables_tracks_rowspan_column_offsets() -> None:
    doc = _wrap_body(
        "<table>"
        "<thead>"
        '<tr><th rowspan="2" id="hdr-region">Region</th><th colspan="2">Metrics</th></tr>'
        "<tr><th>City</th><th>Pop</th></tr>"
        "</thead>"
        "<tbody>"
        '<tr><td rowspan="2">North</td><td>Milan</td><td>1.4M</td></tr>'
        "<tr><td>Turin</td><td>0.9M</td></tr>"
        "<tr><td>South</td><td>Naples</td><td>1.0M</td></tr>"
        "</tbody>"
        "</table>"
    )

    res = linearize_tables(doc)
    assert res.tables_linearized == 1
    assert not doc.xpath("//x:table", namespaces=_NS)
    _assert_no_nested_paragraphs(doc)

    rows = doc.xpath(f"//x:div[@class='{TABLE_ROW_CLASS}']", namespaces=_NS)
    assert len(rows) == 3

    row0_texts = ["".join(p.itertext()) for p in rows[0].xpath("./x:p", namespaces=_NS)]
    row1_texts = ["".join(p.itertext()) for p in rows[1].xpath("./x:p", namespaces=_NS)]
    row2_texts = ["".join(p.itertext()) for p in rows[2].xpath("./x:p", namespaces=_NS)]

    assert row0_texts == ["Region: North", "City: Milan", "Pop: 1.4M"]
    assert row1_texts == ["City: Turin", "Pop: 0.9M"]
    assert row2_texts == ["Region: South", "City: Naples", "Pop: 1.0M"]
    assert doc.xpath("//*[@id='hdr-region']", namespaces=_NS)


def test_core_reexports_tables_footnotes() -> None:
    for symbol in (
        "TABLE_CAPTION_CLASS",
        "TABLE_ROW_CLASS",
        "TABLE_WRAPPER_CLASS",
        "FootnoteNormalizeResult",
        "TableLinearizeResult",
        "linearize_tables",
        "normalize_footnotes",
    ):
        assert hasattr(core, symbol)
        assert symbol in core.__all__
