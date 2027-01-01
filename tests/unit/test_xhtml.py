"""Pure offline unit tests for XXE-safe XHTML parsing, recovery, and compact serialization."""

from __future__ import annotations

import pytest
from lxml import etree

from epubslim.core.xhtml import XHTML_NS, local_name, parse_xhtml, serialize_xhtml

pytestmark = pytest.mark.unit


def _strict_parser() -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        recover=False,
    )


def test_parse_xhtml_strict_and_xxe_blocked() -> None:
    xxe_doc = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<!DOCTYPE html [ <!ENTITY secret SYSTEM "file:///nonexistent/secret.txt"> ]>\n'
        b'<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en" lang="en">\n'
        b"<head><title>Safe</title></head>\n"
        b"<body><h1>Header</h1><p>Before &secret; After</p></body>\n"
        b"</html>\n"
    )
    doc = parse_xhtml(xxe_doc, repair=True)
    serialized = serialize_xhtml(doc, minify=True)

    # Output must be strictly valid XML/XHTML without external entity expansion or dangling entity.
    reparsed = etree.fromstring(serialized, parser=_strict_parser())
    assert reparsed.tag == f"{{{XHTML_NS}}}html"
    full_text = "".join(reparsed.itertext())
    assert "Before" in full_text and "After" in full_text
    assert b"&secret;" not in serialized
    assert b"<!ENTITY" not in serialized


def test_parse_xhtml_recovers_malformed_html_and_entities() -> None:
    malformed = (
        b"<html><head><title>Legacy</title></head>"
        b"<body><h1>Unclosed Heading"
        b"<p>Text with &nbsp; non-breaking space and &mdash; dash.<br>"
        b'<img src="../images/pic.jpg" alt="Pic">'
        b"</body></html>"
    )
    with pytest.raises(ValueError):
        parse_xhtml(malformed, repair=False)

    doc = parse_xhtml(malformed, repair=True)
    serialized = serialize_xhtml(doc, minify=True)

    # Must strictly parse as well-formed XHTML with self-closing void elements.
    reparsed = etree.fromstring(serialized, parser=_strict_parser())
    assert reparsed.tag == f"{{{XHTML_NS}}}html"
    full_text = "".join(reparsed.itertext())
    assert "\u00a0" in full_text
    assert "\u2014" in full_text
    assert b"<br/>" in serialized
    assert b'src="../images/pic.jpg"' in serialized
    assert b"<img " in serialized and b"/>" in serialized

    local_tags = {local_name(el.tag) for el in reparsed.iter() if isinstance(el.tag, str)}
    assert {"html", "head", "body", "h1", "p", "br", "img"}.issubset(local_tags)


def test_serialize_xhtml_compact_preserves_inline_and_pre_whitespace() -> None:
    source = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml">\n'
        "  <head>\n"
        "    <title>Compact</title>\n"
        "  </head>\n"
        "  <body>\n"
        '    <p>Hello <em>world</em> and <a href="#x">friends</a>!</p>\n'
        "    <pre>line 1\n    indented line 2\n</pre>\n"
        "    <hr/>\n"
        "  </body>\n"
        "</html>\n"
    )
    doc = parse_xhtml(source, repair=True)
    compact = serialize_xhtml(doc, minify=True)
    text_out = compact.decode("utf-8")

    # Strict XML parse succeeds and no pretty-print indentation remains between blocks.
    reparsed = etree.fromstring(compact, parser=_strict_parser())
    assert "\n    <p>" not in text_out
    assert "<hr/>" in text_out

    # Inline spacing around <em> and <a> is preserved verbatim.
    p_el = reparsed.find(f".//{{{XHTML_NS}}}p")
    assert p_el is not None
    assert "".join(p_el.itertext()) == "Hello world and friends!"

    # <pre> whitespace is preserved verbatim.
    pre_el = reparsed.find(f".//{{{XHTML_NS}}}pre")
    assert pre_el is not None
    assert pre_el.text == "line 1\n    indented line 2\n"


def test_epub2_doctype_resolves_html5_entities_and_strips_xxe() -> None:
    epub2_doc = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN"\n'
        b'  "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd" [\n'
        b'  <!ENTITY nbsp "EVIL_OVERRIDE">\n'
        b'  <!ENTITY xxe SYSTEM "file:///etc/passwd">\n'
        b'  <!ENTITY custom "NEVER_EXPAND">\n'
        b"]>\n"
        b'<html xmlns="http://www.w3.org/1999/xhtml">\n'
        b"<head><title>EPUB 2 Entities</title></head>\n"
        b"<body>\n"
        b"<p>Citt&agrave;&nbsp;&mdash;&nbsp;caf&eacute; &hellip; "
        b"safe&xxe;tail &custom;end</p>\n"
        b"</body></html>\n"
    )
    doc = parse_xhtml(epub2_doc, repair=True)
    serialized = serialize_xhtml(doc, minify=True)

    reparsed = etree.fromstring(serialized, parser=_strict_parser())
    p_el = reparsed.find(f".//{{{XHTML_NS}}}p")
    assert p_el is not None
    text = "".join(p_el.itertext())
    assert text == "Città\u00a0—\u00a0café … safetail end"
    assert "EVIL_OVERRIDE" not in text
    assert "NEVER_EXPAND" not in text
    assert b"&xxe;" not in serialized
    assert b"&custom;" not in serialized


def test_serialize_xhtml_in_place_matches_non_mutating_output() -> None:
    source = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<html xmlns="http://www.w3.org/1999/xhtml">\n'
        b"  <head>\n"
        b"    <title/>\n"
        b"  </head>\n"
        b"  <body>\n"
        b"    <p>Hello <em>world</em><br/></p>\n"
        b"    <div/>\n"
        b"    <pre>  keep\n  spaces</pre>\n"
        b"  </body>\n"
        b"</html>\n"
    )
    doc_copy = parse_xhtml(source, repair=True)
    doc_inplace = parse_xhtml(source, repair=True)

    # Default serialize_xhtml must NOT mutate caller's DOM.
    body_before = doc_copy.find(f"{{{XHTML_NS}}}body")
    assert body_before is not None and body_before.text is not None
    expected_bytes = serialize_xhtml(doc_copy, minify=True, in_place=False)
    assert body_before.text is not None  # unchanged on non-mutating path

    # in_place=True must produce bit-for-bit identical compact XHTML bytes.
    inplace_bytes = serialize_xhtml(doc_inplace, minify=True, in_place=True)
    assert inplace_bytes == expected_bytes
    assert b"<title></title>" in inplace_bytes
    assert b"<div></div>" in inplace_bytes
    assert b"<br/>" in inplace_bytes
