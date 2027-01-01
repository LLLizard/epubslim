"""Pure offline unit tests for epubslim.core.chapter_splitter (zero disk I/O)."""

from __future__ import annotations

import pytest
from lxml import etree

from epubslim.core.chapter_splitter import (
    HARD_CAP_RATIO,
    rewrite_ncx_split_links,
    rewrite_xhtml_split_links,
    split_xhtml_chapter,
    update_opf_for_split_chapters,
)
from epubslim.core.metadata import OPF_NS, parse_opf
from epubslim.core.xhtml import XHTML_NS, parse_xhtml, serialize_xhtml

pytestmark = pytest.mark.unit

_NS = {
    "x": XHTML_NS,
    "opf": OPF_NS,
    "ncx": "http://www.daisy.org/z3986/2005/ncx/",
}


def _make_paragraph(idx: int, repeat: int = 12) -> str:
    unit = (
        f"Paragraph {idx} sample body text with multilingual accents perché naïve über "
        "and sufficient length to exercise byte-budget splitting cleanly. "
    )
    return f'<p id="p-{idx}">{unit * repeat}</p>'


def test_split_chapter_prefers_semantic_boundaries() -> None:
    sections: list[str] = ['<h1 id="ch-title">Big Chapter</h1>']
    for sec_idx in range(1, 13):
        sections.append(
            f'<section id="sec-{sec_idx}">'
            f"<h2>Section {sec_idx}</h2>"
            f"{_make_paragraph(sec_idx * 2 - 1, repeat=6)}"
            f"{_make_paragraph(sec_idx * 2, repeat=6)}"
            "</section>"
        )

    raw_xhtml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="it" lang="it" dir="ltr">'
        "<head>"
        "<title>Big Chapter</title>"
        '<link rel="stylesheet" type="text/css" href="../styles/main.css"/>'
        '<meta name="author" content="Test"/>'
        "</head>"
        '<body id="ch-body" class="chapter-body">' + "\n".join(sections) + "</body></html>"
    )
    doc = parse_xhtml(raw_xhtml)

    # Small threshold forces splitting across semantic <section> boundaries.
    res = split_xhtml_chapter(doc, "OEBPS/text/ch01.xhtml", max_kb=10, minify=True)
    assert res is not None
    assert res.original_arc_path == "OEBPS/text/ch01.xhtml"
    assert len(res.chunks) >= 3

    # High threshold returns None (no split).
    assert split_xhtml_chapter(doc, "OEBPS/text/ch01.xhtml", max_kb=500, minify=True) is None

    all_sections_seen: list[str] = []
    for idx, chunk in enumerate(res.chunks, start=1):
        assert chunk.arc_path == f"OEBPS/text/ch01_p{idx:02d}.xhtml"
        # Every chunk clones <head> and <html> attributes cleanly.
        assert chunk.doc.get("{http://www.w3.org/XML/1998/namespace}lang") == "it"
        assert chunk.doc.get("dir") == "ltr"
        titles = chunk.doc.xpath("//x:head/x:title/text()", namespaces=_NS)
        links = chunk.doc.xpath("//x:head/x:link/@href", namespaces=_NS)
        assert titles == ["Big Chapter"]
        assert links == ["../styles/main.css"]

        # Body id kept only on chunk 1; class preserved on all chunks.
        bodies = chunk.doc.xpath("//x:body", namespaces=_NS)
        assert len(bodies) == 1
        assert bodies[0].get("class") == "chapter-body"
        if idx == 1:
            assert bodies[0].get("id") == "ch-body"
        else:
            assert bodies[0].get("id") is None

        # Chunk byte size must stay within 1.25x hard cap.
        serialized = serialize_xhtml(chunk.doc, minify=True)
        assert len(serialized) <= int(10 * 1024 * HARD_CAP_RATIO)

        # Every <section> stayed intact (never split mid-section).
        chunk_secs = chunk.doc.xpath("//x:body/x:section", namespaces=_NS)
        for sec in chunk_secs:
            sec_id = sec.get("id")
            assert sec_id is not None
            assert len(sec.xpath("./x:h2", namespaces=_NS)) == 1
            assert len(sec.xpath("./x:p", namespaces=_NS)) == 2
            all_sections_seen.append(sec_id)

    assert all_sections_seen == [f"sec-{i}" for i in range(1, 13)]
    assert res.id_to_chunk["ch-body"] == "OEBPS/text/ch01_p01.xhtml"
    assert res.id_to_chunk["ch-title"] == "OEBPS/text/ch01_p01.xhtml"
    assert res.id_to_chunk["sec-12"] == res.chunks[-1].arc_path


def test_split_chapter_flat_blocks_respects_hard_cap() -> None:
    blocks: list[str] = []
    for i in range(1, 31):
        blocks.append(_make_paragraph(i, repeat=6))
        if i == 7:
            blocks.append(
                '<table id="tbl-1"><tbody>'
                "<tr><td>Row 1 A</td><td>Row 1 B</td></tr>"
                "<tr><td>Row 2 A</td><td>Row 2 B</td></tr>"
                "</tbody></table>"
            )
        if i == 14:
            blocks.append(
                '<ul id="list-1">'
                "<li>Item one with <em>inline emphasis</em></li>"
                "<li>Item two</li>"
                "</ul>"
            )
            blocks.append('<blockquote id="bq-1"><p>A quoted passage.</p></blockquote>')

    doc = parse_xhtml(
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Flat</title></head>'
        f"<body>{''.join(blocks)}</body></html>"
    )
    res = split_xhtml_chapter(doc, "OEBPS/text/flat.xhtml", max_kb=10, minify=True)
    assert res is not None
    assert len(res.chunks) >= 3

    hard_cap = int(10 * 1024 * HARD_CAP_RATIO)
    seen_p_ids: list[str] = []
    table_chunks = 0
    list_chunks = 0

    for chunk in res.chunks:
        serialized = serialize_xhtml(chunk.doc, minify=True)
        assert len(serialized) <= hard_cap
        for p_el in chunk.doc.xpath("//x:body/x:p", namespaces=_NS):
            p_id = p_el.get("id")
            if p_id:
                seen_p_ids.append(p_id)
        tables = chunk.doc.xpath("//x:table[@id='tbl-1']", namespaces=_NS)
        if tables:
            table_chunks += 1
            # Table rows stayed intact inside the single table element.
            assert len(tables[0].xpath(".//x:tr", namespaces=_NS)) == 2
        lists = chunk.doc.xpath("//x:ul[@id='list-1']", namespaces=_NS)
        if lists:
            list_chunks += 1
            assert len(lists[0].xpath("./x:li", namespaces=_NS)) == 2

    assert seen_p_ids == [f"p-{i}" for i in range(1, 31)]
    assert table_chunks == 1
    assert list_chunks == 1
    assert "bq-1" in res.id_to_chunk


def test_split_chapter_decomposes_single_oversized_wrapper() -> None:
    paragraphs = "".join(_make_paragraph(i, repeat=8) for i in range(1, 18))
    doc = parse_xhtml(
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Wrapped</title></head>'
        f'<body><div id="outer-wrap" class="chapter-wrap">{paragraphs}</div></body></html>'
    )
    res = split_xhtml_chapter(doc, "OEBPS/text/wrapped.xhtml", max_kb=10, minify=True)
    assert res is not None
    assert len(res.chunks) >= 2

    hard_cap = int(10 * 1024 * HARD_CAP_RATIO)
    outer_id_count = 0
    collected_p_ids: list[str] = []
    for idx, chunk in enumerate(res.chunks, start=1):
        assert len(serialize_xhtml(chunk.doc, minify=True)) <= hard_cap
        wrappers = chunk.doc.xpath("//x:body/x:div[@class='chapter-wrap']", namespaces=_NS)
        assert len(wrappers) == 1
        if wrappers[0].get("id") == "outer-wrap":
            outer_id_count += 1
            assert idx == 1
        collected_p_ids.extend(wrappers[0].xpath("./x:p/@id", namespaces=_NS))

    assert outer_id_count == 1
    assert collected_p_ids == [f"p-{i}" for i in range(1, 18)]
    assert res.id_to_chunk["outer-wrap"] == "OEBPS/text/wrapped_p01.xhtml"


def test_update_opf_and_rewrite_cross_file_and_intra_chapter_fragments() -> None:
    sections = [
        '<section id="start"><h2>Start</h2>'
        '<p>See <a href="#early">early</a>, <a href="#late">late</a>, '
        'and <a href="https://example.com/#late">ext</a>.</p>'
        f'<p id="early">{"Early text " * 250}</p></section>',
        f'<section id="mid"><h2>Mid</h2><p>{"Middle text " * 500}</p></section>',
        f'<section id="end"><h2>End</h2><p id="late">{"Late text " * 500}</p>'
        '<p><a href="#start">Back to start</a></p></section>',
    ]
    ch1_doc = parse_xhtml(
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Ch1</title></head>'
        f"<body>{''.join(sections)}</body></html>"
    )
    res = split_xhtml_chapter(ch1_doc, "OEBPS/text/ch01.xhtml", max_kb=6, minify=True)
    assert res is not None
    assert len(res.chunks) >= 2
    assert res.id_to_chunk["start"] == "OEBPS/text/ch01_p01.xhtml"
    late_chunk = res.id_to_chunk["late"]
    assert late_chunk != "OEBPS/text/ch01_p01.xhtml"

    # Update OPF <manifest>, <spine>, and <guide>.
    opf_root = parse_opf(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
        b'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Book</dc:title></metadata>'
        b"<manifest>"
        b'<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
        b'<item id="ch1" href="text/ch01.xhtml" media-type="application/xhtml+xml"/>'
        b'<item id="ch2" href="text/ch02.xhtml" media-type="application/xhtml+xml"/>'
        b"</manifest>"
        b'<spine toc="ncx"><itemref idref="ch1" linear="yes"/><itemref idref="ch2"/></spine>'
        b'<guide><reference type="text" title="Start" href="text/ch01.xhtml#late"/></guide>'
        b"</package>"
    )
    updated = update_opf_for_split_chapters(opf_root, "OEBPS/content.opf", [res])
    assert updated == 1

    manifest_hrefs = opf_root.xpath("//opf:manifest/opf:item/@href", namespaces=_NS)
    assert "text/ch01.xhtml" not in manifest_hrefs
    expected_chunk_hrefs = [chunk.arc_path.removeprefix("OEBPS/") for chunk in res.chunks]
    for href in expected_chunk_hrefs:
        assert href in manifest_hrefs

    spine_idrefs = opf_root.xpath("//opf:spine/opf:itemref/@idref", namespaces=_NS)
    assert spine_idrefs == [f"ch1_p{i:02d}" for i in range(1, len(res.chunks) + 1)] + ["ch2"]
    first_itemref = opf_root.xpath("//opf:spine/opf:itemref[1]", namespaces=_NS)[0]
    assert first_itemref.get("linear") == "yes"

    guide_href = opf_root.xpath("//opf:guide/opf:reference/@href", namespaces=_NS)[0]
    assert guide_href == f"{late_chunk.removeprefix('OEBPS/')}#late"

    # Rewrite links in chunks themselves, ch02.xhtml, nav.xhtml, and toc.ncx.
    split_first = {res.original_arc_path: res.chunks[0].arc_path}
    id_map = {(res.original_arc_path, k): v for k, v in res.id_to_chunk.items()}

    for chunk in res.chunks:
        rewrite_xhtml_split_links(
            chunk.doc,
            chunk.arc_path,
            split_first,
            id_map,
            original_doc_arc_path=res.original_arc_path,
        )

    chunk1_hrefs = res.chunks[0].doc.xpath("//x:a/@href", namespaces=_NS)
    assert "#early" in chunk1_hrefs
    assert f"{late_chunk.removeprefix('OEBPS/text/')}#late" in chunk1_hrefs
    assert "https://example.com/#late" in chunk1_hrefs

    last_chunk_hrefs = res.chunks[-1].doc.xpath("//x:a/@href", namespaces=_NS)
    assert "ch01_p01.xhtml#start" in last_chunk_hrefs

    ch2_doc = parse_xhtml(
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Ch2</title></head>'
        '<body><p><a href="ch01.xhtml">Top</a> '
        '<a href="ch01.xhtml#late">Late</a></p></body></html>'
    )
    assert rewrite_xhtml_split_links(ch2_doc, "OEBPS/text/ch02.xhtml", split_first, id_map) == 2
    assert ch2_doc.xpath("//x:a/@href", namespaces=_NS) == [
        "ch01_p01.xhtml",
        f"{late_chunk.removeprefix('OEBPS/text/')}#late",
    ]

    nav_doc = parse_xhtml(
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
        "<head><title>TOC</title></head>"
        '<body><nav epub:type="toc"><ol>'
        '<li><a href="text/ch01.xhtml">Ch 1</a></li>'
        '<li><a href="text/ch01.xhtml#late">Late</a></li>'
        "</ol></nav></body></html>"
    )
    assert rewrite_xhtml_split_links(nav_doc, "OEBPS/nav.xhtml", split_first, id_map) == 2
    assert nav_doc.xpath("//x:a/@href", namespaces=_NS) == [
        "text/ch01_p01.xhtml",
        f"{late_chunk.removeprefix('OEBPS/')}#late",
    ]

    ncx_root = etree.fromstring(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        b"<navMap>"
        b'<navPoint id="np1"><navLabel><text>Ch 1</text></navLabel>'
        b'<content src="text/ch01.xhtml"/></navPoint>'
        b'<navPoint id="np2"><navLabel><text>Late</text></navLabel>'
        b'<content src="text/ch01.xhtml#late"/></navPoint>'
        b"</navMap></ncx>",
        parser=etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False),
    )
    assert rewrite_ncx_split_links(ncx_root, "OEBPS/toc.ncx", split_first, id_map) == 2
    assert ncx_root.xpath("//ncx:content/@src", namespaces=_NS) == [
        "text/ch01_p01.xhtml",
        f"{late_chunk.removeprefix('OEBPS/')}#late",
    ]


def test_split_xhtml_chapter_fast_path_under_budget_and_exact_split() -> None:
    # 1. Chapter well under budget with empty non-void tags (<div/>, <p/>) must not mutate or split.
    small_source = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<html xmlns="http://www.w3.org/1999/xhtml">\n'
        b"  <head><title>Small</title></head>\n"
        b"  <body>\n"
        b"    <div/>\n"
        b"    <p>Short paragraph.</p>\n"
        b"  </body>\n"
        b"</html>\n"
    )
    small_doc = parse_xhtml(small_source, repair=True)
    body = small_doc.find("{http://www.w3.org/1999/xhtml}body")
    assert body is not None and body.text is not None
    assert split_xhtml_chapter(small_doc, "OEBPS/text/small.xhtml", max_kb=10, minify=True) is None
    assert body.text is not None  # untouched by fast-path check

    # 2. Chapter near 1 KB boundary with many empty <div/> tags whose expansion pushes over 1 KB.
    body_pad = "x" * 780
    empty_divs = "<div/>" * 40  # +200 bytes when expanded to <div></div>
    borderline_doc = parse_xhtml(
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<html xmlns="http://www.w3.org/1999/xhtml">'
        f"<head><title>Border</title></head>"
        f"<body><p>{body_pad}</p>{empty_divs}<p>Tail</p></body></html>"
    )
    assert len(serialize_xhtml(borderline_doc, minify=True)) > 1024
    border_res = split_xhtml_chapter(
        borderline_doc, "OEBPS/text/border.xhtml", max_kb=1, minify=True
    )
    assert border_res is not None
    assert len(border_res.chunks) >= 2
    for chunk in border_res.chunks:
        assert len(serialize_xhtml(chunk.doc, minify=True)) <= int(1024 * HARD_CAP_RATIO)
