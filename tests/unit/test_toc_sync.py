"""Pure offline unit tests for epubslim.core.toc_sync."""

from __future__ import annotations

import pytest
from lxml import etree

from epubslim.core.metadata import OPF_NS, parse_opf
from epubslim.core.toc_sync import (
    NCX_NS,
    TocNode,
    build_toc_from_spine_headings,
    decode_toc_nodes,
    parse_nav_toc,
    parse_ncx_bytes,
    parse_ncx_toc,
    register_toc_in_opf,
    render_nav_xhtml,
    render_toc_ncx,
    repair_toc_tree,
    select_richest_toc,
)
from epubslim.core.xhtml import EPUB_NS, XHTML_NS, parse_xhtml, serialize_xhtml

pytestmark = pytest.mark.unit

_NCX_MAP = {"ncx": NCX_NS}
_X_MAP = {"x": XHTML_NS, "epub": EPUB_NS}
_OPF_MAP = {"opf": OPF_NS}


def test_parse_ncx_and_nav_preserves_nested_hierarchy() -> None:
    ncx_xml = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        b"  <head><meta name='dtb:uid' content='urn:book:1'/></head>"
        b"  <docTitle><text>Book</text></docTitle>"
        b"  <navMap>"
        b'    <navPoint id="np1" playOrder="1">'
        b"      <navLabel><text>Part I</text></navLabel>"
        b'      <content src="text/ch01.xhtml#p1"/>'
        b'      <navPoint id="np2" playOrder="2">'
        b"        <navLabel><text>Chapter 1</text></navLabel>"
        b'        <content src="text/ch01.xhtml#c1"/>'
        b'        <navPoint id="np3" playOrder="3">'
        b"          <navLabel><text>Section 1.1</text></navLabel>"
        b'          <content src="text/ch01.xhtml#s1"/>'
        b"        </navPoint>"
        b"      </navPoint>"
        b"    </navPoint>"
        b'    <navPoint id="np4" playOrder="4">'
        b"      <navLabel><text>Chapter 2</text></navLabel>"
        b'      <content src="text/ch02.xhtml"/>'
        b"    </navPoint>"
        b"  </navMap>"
        b"</ncx>"
    )
    nav_xhtml = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
        b"<head><title>TOC</title></head>"
        b"<body>"
        b'  <nav epub:type="toc" id="toc">'
        b"    <h1>Contents</h1>"
        b"    <ol>"
        b"      <li><span>Part I</span>"
        b"        <ol>"
        b'          <li><a href="text/ch01.xhtml#c1">Chapter 1</a>'
        b"            <ol>"
        b'              <li><a href="text/ch01.xhtml#s1">Section 1.1</a></li>'
        b"            </ol>"
        b"          </li>"
        b"        </ol>"
        b"      </li>"
        b'      <li><a href="text/ch02.xhtml">Chapter 2</a></li>'
        b"    </ol>"
        b"  </nav>"
        b"</body></html>"
    )

    ncx_nodes = parse_ncx_toc(parse_ncx_bytes(ncx_xml), "OEBPS/toc.ncx")
    nav_nodes = parse_nav_toc(parse_xhtml(nav_xhtml), "OEBPS/nav.xhtml")

    assert len(ncx_nodes) == 2
    assert ncx_nodes[0].title == "Part I"
    assert ncx_nodes[0].href == "OEBPS/text/ch01.xhtml#p1"
    assert ncx_nodes[0].children[0].title == "Chapter 1"
    assert ncx_nodes[0].children[0].children[0] == TocNode(
        title="Section 1.1",
        href="OEBPS/text/ch01.xhtml#s1",
    )
    assert ncx_nodes[1] == TocNode(title="Chapter 2", href="OEBPS/text/ch02.xhtml")

    assert len(nav_nodes) == 2
    assert nav_nodes[0].title == "Part I"
    assert nav_nodes[0].href == ""
    assert nav_nodes[0].children[0].title == "Chapter 1"
    assert nav_nodes[0].children[0].children[0] == TocNode(
        title="Section 1.1",
        href="OEBPS/text/ch01.xhtml#s1",
    )
    assert nav_nodes[1] == TocNode(title="Chapter 2", href="OEBPS/text/ch02.xhtml")


def test_repair_toc_case_encoding_split_and_fragments() -> None:
    doc_ids = {
        "OEBPS/text/ch01_p01.xhtml": frozenset({"intro"}),
        "OEBPS/text/ch01_p02.xhtml": frozenset({"sec-2"}),
        "OEBPS/text/Chapter 2.xhtml": frozenset({"ch2-top"}),
        "OEBPS/text/ch03.xhtml": frozenset({"ok"}),
    }
    split_first_chunk = {"OEBPS/text/ch01.xhtml": "OEBPS/text/ch01_p01.xhtml"}
    id_to_chunk = {
        ("OEBPS/text/ch01.xhtml", "intro"): "OEBPS/text/ch01_p01.xhtml",
        ("OEBPS/text/ch01.xhtml", "sec-2"): "OEBPS/text/ch01_p02.xhtml",
    }

    nodes = (
        TocNode(
            title="Case + Split",
            href="OEBPS/Text/Ch01.XHTML#sec-2",
            children=(
                TocNode(title="Broken Fragment", href="OEBPS/text/ch01.xhtml#missing-id"),
                TocNode(title="Double Encoded", href="OEBPS/text/Chapter%25202.xhtml#ch2-top"),
            ),
        ),
        TocNode(
            title="Dead Parent",
            href="OEBPS/text/gone.xhtml",
            children=(TocNode(title="Surviving Child", href="OEBPS/text/ch03.xhtml#ok"),),
        ),
        TocNode(title="Dead Leaf", href="OEBPS/text/does_not_exist.xhtml"),
        TocNode(title="Valid Encoded", href="OEBPS/text/Chapter%202.xhtml#ch2-top"),
    )

    res = repair_toc_tree(
        nodes,
        doc_ids,
        split_first_chunk=split_first_chunk,
        id_to_chunk=id_to_chunk,
    )

    assert res.repaired_links == 3
    assert res.dropped_links == 2
    assert len(res.warnings) == 2
    assert any("Dead Parent" in w for w in res.warnings)
    assert any("Dead Leaf" in w for w in res.warnings)

    # Dead Parent's surviving child was promoted; Valid Encoded kept unchanged.
    assert [n.title for n in res.nodes] == ["Case + Split", "Surviving Child", "Valid Encoded"]
    assert res.nodes[0].href == "OEBPS/text/ch01_p02.xhtml#sec-2"
    assert res.nodes[0].children == (
        TocNode(title="Broken Fragment", href="OEBPS/text/ch01_p01.xhtml"),
        TocNode(title="Double Encoded", href="OEBPS/text/Chapter 2.xhtml#ch2-top"),
    )
    assert res.nodes[1].href == "OEBPS/text/ch03.xhtml#ok"
    assert res.nodes[2].href == "OEBPS/text/Chapter 2.xhtml#ch2-top"


def test_select_richest_toc_prefers_nav_on_tie_and_rebuilds_from_headings() -> None:
    nav_flat = (
        TocNode(title="Nav Ch 1", href="OEBPS/text/ch01.xhtml"),
        TocNode(title="Nav Ch 2", href="OEBPS/text/ch02.xhtml"),
    )
    ncx_flat = (
        TocNode(title="NCX Ch 1", href="OEBPS/text/ch01.xhtml"),
        TocNode(title="NCX Ch 2", href="OEBPS/text/ch02.xhtml"),
    )
    ncx_nested = (
        TocNode(
            title="NCX Ch 1",
            href="OEBPS/text/ch01.xhtml",
            children=(TocNode(title="NCX Sec 1.1", href="OEBPS/text/ch01.xhtml#s1"),),
        ),
        TocNode(title="NCX Ch 2", href="OEBPS/text/ch02.xhtml"),
    )

    # Tie -> prefers nav.xhtml.
    chosen_tie, source_tie = select_richest_toc(nav_flat, ncx_flat, ())
    assert source_tie == "nav"
    assert chosen_tie == nav_flat

    # Strictly richer NCX -> picks NCX.
    chosen_richer, source_richer = select_richest_toc(nav_flat, ncx_nested, ())
    assert source_richer == "ncx"
    assert chosen_richer == ncx_nested

    # Neither usable -> rebuild from spine <h1>/<h2> headings preserving hierarchy.
    doc1 = parse_xhtml(
        b'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>C1</title></head>'
        b'<body><h1 id="c1">Chapter One</h1><p>Body</p>'
        b'<h2 id="s1">Section 1A</h2><h2>Section 1B</h2></body></html>'
    )
    doc2 = parse_xhtml(
        b'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Fallback Title</title></head>'
        b"<body><p>No headings here.</p></body></html>"
    )
    rebuilt, source_rebuilt = select_richest_toc(
        (),
        (),
        (("OEBPS/text/ch01.xhtml", doc1), ("OEBPS/text/ch02.xhtml", doc2)),
    )
    assert source_rebuilt == "rebuilt"
    assert rebuilt == (
        TocNode(
            title="Chapter One",
            href="OEBPS/text/ch01.xhtml#c1",
            children=(
                TocNode(title="Section 1A", href="OEBPS/text/ch01.xhtml#s1"),
                TocNode(title="Section 1B", href="OEBPS/text/ch01.xhtml"),
            ),
        ),
        TocNode(title="Fallback Title", href="OEBPS/text/ch02.xhtml"),
    )
    assert build_toc_from_spine_headings((("OEBPS/text/ch01.xhtml", doc1),))[0].title == (
        "Chapter One"
    )


def test_render_ncx_and_nav_roundtrip_and_opf_registration() -> None:
    nodes = (
        TocNode(
            title="Part I",
            href="",
            children=(
                TocNode(title="Chapter 1", href="OEBPS/text/Chapter 1.xhtml#top"),
                TocNode(title="Chapter 2", href="OEBPS/text/ch02.xhtml"),
            ),
        ),
    )

    ncx_bytes_1 = render_toc_ncx(nodes, "OEBPS/toc.ncx", title="My Book", uid="urn:book:42")
    ncx_bytes_2 = render_toc_ncx(nodes, "OEBPS/toc.ncx", title="My Book", uid="urn:book:42")
    assert ncx_bytes_1 == ncx_bytes_2

    ncx_root = parse_ncx_bytes(ncx_bytes_1)
    assert ncx_root.xpath("//ncx:meta[@name='dtb:depth']/@content", namespaces=_NCX_MAP) == ["2"]
    assert ncx_root.xpath("//ncx:meta[@name='dtb:uid']/@content", namespaces=_NCX_MAP) == [
        "urn:book:42"
    ]
    assert ncx_root.xpath("//ncx:navPoint/@playOrder", namespaces=_NCX_MAP) == ["1", "2", "3"]
    # Label-only parent inherits first descendant's encoded href in NCX.
    assert ncx_root.xpath("//ncx:navPoint/ncx:content/@src", namespaces=_NCX_MAP) == [
        "text/Chapter%201.xhtml#top",
        "text/Chapter%201.xhtml#top",
        "text/ch02.xhtml",
    ]

    # Existing nav.xhtml with landmarks must preserve landmarks while updating toc nav.
    existing_nav = parse_xhtml(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
        b"<head><title>Nav</title></head>"
        b"<body>"
        b'<nav epub:type="toc"><h1>Old TOC</h1><ol><li><a href="old.xhtml">Old</a></li></ol></nav>'
        b'<nav epub:type="landmarks"><h2>Guide</h2>'
        b'<ol><li><a epub:type="bodymatter" href="text/ch02.xhtml">Start</a></li></ol></nav>'
        b"</body></html>"
    )
    updated_nav = render_nav_xhtml(
        nodes,
        "OEBPS/nav.xhtml",
        title="My Book",
        language="it",
        existing_nav_doc=existing_nav,
    )
    serialized_nav = serialize_xhtml(updated_nav, minify=True)
    reparsed_nav = etree.fromstring(
        serialized_nav,
        parser=etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False),
    )
    assert reparsed_nav.xpath("//x:nav[@epub:type='toc']//x:a/@href", namespaces=_X_MAP) == [
        "text/Chapter%201.xhtml#top",
        "text/ch02.xhtml",
    ]
    assert reparsed_nav.xpath("//x:nav[@epub:type='landmarks']//x:a/@href", namespaces=_X_MAP) == [
        "text/ch02.xhtml"
    ]

    # Fresh nav.xhtml sets xml:lang and dir="rtl" cleanly.
    fresh_nav = render_nav_xhtml(
        nodes, "OEBPS/nav.xhtml", title="RTL Book", language="ar", direction="rtl"
    )
    assert fresh_nav.get("dir") == "rtl"
    assert fresh_nav.get("lang") == "ar"

    # OPF registration is idempotent and sets <spine toc="..."> without ID collisions.
    opf_xml = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        b'  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        b"    <dc:title>Book</dc:title>"
        b"  </metadata>"
        b"  <manifest>"
        b'    <item id="ncx" href="text/ch01.xhtml" media-type="application/xhtml+xml"/>'
        b"  </manifest>"
        b'  <spine><itemref idref="ncx"/></spine>'
        b"</package>"
    )
    opf_root = parse_opf(opf_xml)
    ncx_id_1, nav_id_1 = register_toc_in_opf(
        opf_root,
        "OEBPS/content.opf",
        ncx_arc_path="OEBPS/toc.ncx",
        nav_arc_path="OEBPS/nav.xhtml",
    )
    ncx_id_2, nav_id_2 = register_toc_in_opf(
        opf_root,
        "OEBPS/content.opf",
        ncx_arc_path="OEBPS/toc.ncx",
        nav_arc_path="OEBPS/nav.xhtml",
    )
    assert ncx_id_1 == ncx_id_2 == "ncx-1"
    assert nav_id_1 == nav_id_2 == "nav"
    assert opf_root.xpath("//opf:spine/@toc", namespaces=_OPF_MAP) == ["ncx-1"]
    assert opf_root.xpath(
        "//opf:manifest/opf:item[@id='ncx-1']/@media-type", namespaces=_OPF_MAP
    ) == ["application/x-dtbncx+xml"]
    assert opf_root.xpath(
        "//opf:manifest/opf:item[@id='nav']/@properties", namespaces=_OPF_MAP
    ) == ["nav"]


def test_toc_sync_xxe_safe_parser() -> None:
    xxe_ncx = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<!DOCTYPE ncx [<!ENTITY secret SYSTEM "file:///etc/passwd">]>'
        b'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        b"  <navMap>"
        b'    <navPoint id="np1" playOrder="1">'
        b"      <navLabel><text>Intro &secret;</text></navLabel>"
        b'      <content src="text/ch01.xhtml"/>'
        b"    </navPoint>"
        b"  </navMap>"
        b"</ncx>"
    )
    root = parse_ncx_bytes(xxe_ncx)
    nodes = parse_ncx_toc(root, "OEBPS/toc.ncx")
    assert len(nodes) == 1
    assert "root:" not in nodes[0].title
    assert nodes[0].href == "OEBPS/text/ch01.xhtml"


def test_decode_toc_nodes_prevents_double_percent_encoding_on_render() -> None:
    nav_xhtml = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
        b"<head><title>TOC</title></head>"
        b'<body><nav epub:type="toc"><ol>'
        b'<li><a href="text/Chapter%201.xhtml#top">Chapter 1</a>'
        b"<ol>"
        b'<li><a href="text/Capitolo%20%C3%A8.xhtml#sec-1">Capitolo \xc3\xa8</a></li>'
        b'<li><a href="text/100%25%20pure.xhtml">Literal Percent</a></li>'
        b'<li><a href="text/Already%2520Double.xhtml">Preserved Unrepaired</a></li>'
        b'<li><a href="https://example.com/a%20b">External</a></li>'
        b"</ol></li>"
        b"</ol></nav></body></html>"
    )
    raw_nodes = parse_nav_toc(parse_xhtml(nav_xhtml), "OEBPS/nav.xhtml")
    decoded_nodes = decode_toc_nodes(raw_nodes)

    ncx_bytes = render_toc_ncx(decoded_nodes, "OEBPS/toc.ncx", title="Encoded Book")
    ncx_root = parse_ncx_bytes(ncx_bytes)
    ncx_srcs = ncx_root.xpath("//ncx:navPoint/ncx:content/@src", namespaces=_NCX_MAP)
    assert ncx_srcs == [
        "text/Chapter%201.xhtml#top",
        "text/Capitolo%20\u00e8.xhtml#sec-1",
        "text/100%25%20pure.xhtml",
        "text/Already%2520Double.xhtml",
        "https://example.com/a%20b",
    ]

    rendered_nav = render_nav_xhtml(decoded_nodes, "OEBPS/nav.xhtml", title="Encoded Book")
    nav_hrefs = rendered_nav.xpath("//x:nav[@epub:type='toc']//x:a/@href", namespaces=_X_MAP)
    assert nav_hrefs == ncx_srcs


def test_repair_toc_valid_percent_encoded_utf8_not_counted_as_repaired() -> None:
    doc_ids = {
        "OEBPS/text/capitolo_è.xhtml": frozenset({"sezione-è"}),
        "OEBPS/text/第一章.xhtml": frozenset({"節一"}),
        "OEBPS/text/Café 1.xhtml": frozenset({"top"}),
        "OEBPS/text/100%_pure.xhtml": frozenset(),
    }

    valid_nodes = (
        TocNode(title="Italiano Upper", href="OEBPS/text/capitolo_%C3%A8.xhtml#sezione-%C3%A8"),
        TocNode(title="Italiano Lower", href="OEBPS/text/capitolo_%c3%a8.xhtml#sezione-%c3%a8"),
        TocNode(
            title="CJK Encoded",
            href="OEBPS/text/%E7%AC%AC%E4%B8%80%E7%AB%A0.xhtml#%E7%AF%80%E4%B8%80",
        ),
        TocNode(title="UTF-8 + Space", href="OEBPS/text/Caf%C3%A9%201.xhtml#top"),
        TocNode(title="Encoded Literal Percent", href="OEBPS/text/100%25_pure.xhtml"),
        TocNode(title="Direct UTF-8 IRI", href="OEBPS/text/capitolo_è.xhtml#sezione-è"),
    )
    res_valid = repair_toc_tree(valid_nodes, doc_ids)
    assert res_valid.repaired_links == 0
    assert res_valid.dropped_links == 0
    assert res_valid.warnings == ()
    assert [n.href for n in res_valid.nodes] == [
        "OEBPS/text/capitolo_è.xhtml#sezione-è",
        "OEBPS/text/capitolo_è.xhtml#sezione-è",
        "OEBPS/text/第一章.xhtml#節一",
        "OEBPS/text/Café 1.xhtml#top",
        "OEBPS/text/100%_pure.xhtml",
        "OEBPS/text/capitolo_è.xhtml#sezione-è",
    ]

    # Unencoded space and bare unencoded % must still be counted as repaired.
    malformed_nodes = (
        TocNode(title="Unencoded Space", href="OEBPS/text/Café 1.xhtml#top"),
        TocNode(title="Bare Percent", href="OEBPS/text/100%_pure.xhtml"),
    )
    res_bad = repair_toc_tree(malformed_nodes, doc_ids)
    assert res_bad.repaired_links == 2
    assert res_bad.dropped_links == 0


def test_find_toc_nav_skips_landmarks_and_selects_role_doc_toc() -> None:
    nav_with_role_doc_toc = parse_xhtml(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<html xmlns="http://www.w3.org/1999/xhtml">'
        b"<head><title>Navigation</title></head>"
        b"<body>"
        b'<nav id="landmarks">'
        b"  <h2>Landmarks</h2>"
        b'  <ol><li><a href="text/ch01.xhtml">Start Reading</a></li></ol>'
        b"</nav>"
        b'<nav id="contents" role="doc-toc">'
        b"  <h1>Contents</h1>"
        b"  <ol>"
        b'    <li><a href="text/ch01.xhtml">Chapter 1</a></li>'
        b'    <li><a href="text/ch02.xhtml">Chapter 2</a></li>'
        b"  </ol>"
        b"</nav>"
        b"</body></html>"
    )
    parsed = parse_nav_toc(nav_with_role_doc_toc, "OEBPS/nav.xhtml")
    assert parsed == (
        TocNode(title="Chapter 1", href="OEBPS/text/ch01.xhtml"),
        TocNode(title="Chapter 2", href="OEBPS/text/ch02.xhtml"),
    )

    updated = render_nav_xhtml(
        parsed,
        "OEBPS/nav.xhtml",
        title="Book",
        existing_nav_doc=nav_with_role_doc_toc,
    )
    # Landmarks nav must remain untouched and NOT gain epub:type="toc".
    landmarks = updated.xpath("//x:nav[@id='landmarks']", namespaces=_X_MAP)
    assert len(landmarks) == 1
    assert landmarks[0].get(f"{{{EPUB_NS}}}type") is None
    assert updated.xpath("//x:nav[@id='landmarks']//x:a/text()", namespaces=_X_MAP) == [
        "Start Reading"
    ]
    assert updated.xpath("//x:nav[@epub:type='toc']/@id", namespaces=_X_MAP) == ["contents"]
    assert updated.xpath("//x:nav[@epub:type='toc']//x:a/@href", namespaces=_X_MAP) == [
        "text/ch01.xhtml",
        "text/ch02.xhtml",
    ]

    # Landmarks-only nav.xhtml must return empty TOC and preserve landmarks when rendering new TOC.
    landmarks_only = parse_xhtml(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
        b"<head><title>Landmarks</title></head>"
        b"<body>"
        b'<nav id="landmarks" epub:type="landmarks">'
        b'  <ol><li><a href="text/ch01.xhtml">Body</a></li></ol>'
        b"</nav>"
        b"</body></html>"
    )
    assert parse_nav_toc(landmarks_only, "OEBPS/nav.xhtml") == ()
    rendered_with_new_toc = render_nav_xhtml(
        (TocNode(title="Chapter 1", href="OEBPS/text/ch01.xhtml"),),
        "OEBPS/nav.xhtml",
        title="Book",
        existing_nav_doc=landmarks_only,
    )
    assert rendered_with_new_toc.xpath(
        "//x:nav[@epub:type='landmarks']//x:a/text()", namespaces=_X_MAP
    ) == ["Body"]
    assert rendered_with_new_toc.xpath(
        "//x:nav[@epub:type='toc']//x:a/@href", namespaces=_X_MAP
    ) == ["text/ch01.xhtml"]
