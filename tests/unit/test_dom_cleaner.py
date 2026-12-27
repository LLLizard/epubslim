"""Pure offline unit tests for DOM cleanup and script/media/SMIL/XPGT pruning."""

from __future__ import annotations

import pytest

from epubslim.core.contracts import DomOptions
from epubslim.core.dom_cleaner import (
    CHAPTER_BREAK_CLASS,
    clean_dom,
    collect_css_classes,
    collect_referenced_ids,
    prune_opf_scripts_and_media,
    unwrap_empty_spans,
)
from epubslim.core.metadata import parse_opf
from epubslim.core.xhtml import EPUB_NS, XHTML_NS, XML_NS, local_name, parse_xhtml, serialize_xhtml

pytestmark = pytest.mark.unit


def test_unwrap_kobo_spans_and_redundant_wrappers_fixed_point() -> None:
    raw = (
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>Kobo</title></head>"
        "<body>"
        '<h1><span class="koboSpan" id="kobo.1.1">Chapter Title</span></h1>'
        "<div><div>"
        '<p><span class="koboSpan" id="kobo.2.1">First sentence.</span> '
        '<span class="koboSpan" id="kobo.2.2">'
        "<span><span>Second <em>nested</em>.</span></span></span></p>"
        "</div></div>"
        "</body></html>"
    )
    nav_raw = (
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
        "<head><title>TOC</title></head>"
        '<body><nav epub:type="toc"><ol>'
        '<li><a href="ch01.xhtml#kobo.1.1">Chapter Title</a></li>'
        "</ol></nav></body></html>"
    )
    doc = parse_xhtml(raw)
    nav_doc = parse_xhtml(nav_raw)
    referenced = collect_referenced_ids([doc, nav_doc])
    assert referenced == {"kobo.1.1"}

    res = clean_dom(doc, DomOptions(), referenced_ids=referenced)
    assert res.spans_unwrapped >= 6

    # Referenced kobo ID must be lifted onto <h1>; unreferenced kobo IDs & spans must disappear.
    h1 = doc.find(f".//{{{XHTML_NS}}}h1")
    assert h1 is not None
    assert h1.get("id") == "kobo.1.1"
    assert h1.text == "Chapter Title"

    spans = doc.findall(f".//{{{XHTML_NS}}}span")
    divs = doc.findall(f".//{{{XHTML_NS}}}div")
    assert spans == []
    assert divs == []

    p = doc.find(f".//{{{XHTML_NS}}}p")
    assert p is not None
    assert "".join(p.itertext()) == "First sentence. Second nested."
    assert p.find(f".//{{{XHTML_NS}}}em") is not None


def test_collapse_empty_paragraphs_preserves_scene_breaks() -> None:
    raw = (
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>Spacing</title></head>"
        "<body>"
        "<p>Opening.</p>"
        "<p>\u00a0</p>"
        "<p><br/></p>"
        "<p>   </p>"
        "<p>* * *</p>"
        "<hr/>"
        "<p>After break.</p>"
        "</body></html>"
    )
    doc = parse_xhtml(raw)
    res = clean_dom(doc, DomOptions())
    assert res.empty_paragraphs_collapsed == 2

    paragraphs = doc.findall(f".//{{{XHTML_NS}}}p")
    texts = ["".join(p.itertext()) for p in paragraphs]
    assert len(paragraphs) == 4
    assert texts[0] == "Opening."
    assert texts[2] == "* * *"
    assert texts[3] == "After break."
    assert doc.find(f".//{{{XHTML_NS}}}hr") is not None


def test_safe_attr_pruning_preserves_rtl_lang_ruby_and_used_classes() -> None:
    raw = (
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="ar" lang="ar" dir="rtl">'
        "<head><title>Multilingual</title></head>"
        "<body>"
        '<p id="p1" dir="rtl" xml:lang="he" epub:type="bridgehead" '
        'class="used-style MsoNormal calibre4" '
        'data-track="123" aria-label="lbl" role="doc-subtitle" tabindex="0" '
        'spellcheck="false" contenteditable="true" draggable="true" onclick="evil()">'
        "<ruby><rb>漢字</rb><rt>かんじ</rt><rp>(</rp><rp>)</rp></ruby>"
        "</p>"
        '<table><tr><td colspan="2" rowspan="3" class="calibre-used">Cell</td></tr></table>'
        "</body></html>"
    )
    css_classes = collect_css_classes(
        [".used-style { font-weight: bold; } /* .MsoNormal {} */ .calibre-used { margin: 0; }"]
    )
    assert "used-style" in css_classes
    assert "calibre-used" in css_classes
    assert "MsoNormal" not in css_classes

    doc = parse_xhtml(raw)
    res = clean_dom(doc, DomOptions(), used_css_classes=css_classes)
    assert res.attrs_removed >= 8

    p = doc.find(f".//{{{XHTML_NS}}}p")
    assert p is not None
    assert p.get("id") == "p1"
    assert p.get("dir") == "rtl"
    assert p.get(f"{{{XML_NS}}}lang") == "he"
    assert p.get(f"{{{EPUB_NS}}}type") == "bridgehead"
    assert p.get("class") == "used-style"
    for forbidden in (
        "data-track",
        "aria-label",
        "role",
        "tabindex",
        "spellcheck",
        "contenteditable",
        "draggable",
        "onclick",
    ):
        assert p.get(forbidden) is None

    td = doc.find(f".//{{{XHTML_NS}}}td")
    assert td is not None
    assert td.get("colspan") == "2"
    assert td.get("rowspan") == "3"
    assert td.get("class") == "calibre-used"

    tags = {local_name(el.tag) for el in doc.iter() if isinstance(el.tag, str)}
    assert {"ruby", "rb", "rt", "rp"}.issubset(tags)


def test_chapter_page_breaks_opt_in_and_no_h1_h2_blank_page() -> None:
    raw = (
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>Breaks</title></head>"
        "<body>"
        "<h1>Chapter 1</h1>"
        "<h2>Subtitle Immediately Following</h2>"
        "<p>Body text.</p>"
        "<h1>Chapter 2</h1>"
        "<p>More text.</p>"
        "</body></html>"
    )

    # Default (chapter_page_breaks=False) must NOT inject any page-break class or style.
    doc_off = parse_xhtml(raw)
    res_off = clean_dom(doc_off, DomOptions(chapter_page_breaks=False))
    assert res_off.page_breaks_applied == 0
    assert CHAPTER_BREAK_CLASS.encode("utf-8") not in serialize_xhtml(doc_off)

    # Opt-in (chapter_page_breaks=True) marks only top-level <h1>, never <h2> after <h1>.
    doc_on = parse_xhtml(raw)
    res_on = clean_dom(doc_on, DomOptions(chapter_page_breaks=True))
    assert res_on.page_breaks_applied == 2

    h1s = doc_on.findall(f".//{{{XHTML_NS}}}h1")
    h2s = doc_on.findall(f".//{{{XHTML_NS}}}h2")
    assert all(CHAPTER_BREAK_CLASS in (h.get("class") or "").split() for h in h1s)
    assert all(CHAPTER_BREAK_CLASS not in (h.get("class") or "").split() for h in h2s)

    style_el = doc_on.find(f".//{{{XHTML_NS}}}head/{{{XHTML_NS}}}style")
    assert style_el is not None
    assert "page-break-before:always" in (style_el.text or "")


def test_prune_scripts_media_smil_and_xpgt_in_dom_and_opf() -> None:
    xhtml_raw = (
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head>"
        "<title>Media</title>"
        '<link rel="stylesheet" type="application/vnd.adobe-page-template+xml" '
        'href="../styles/page-template.xpgt"/>'
        '<link rel="stylesheet" type="text/css" href="../styles/main.css"/>'
        '<script type="text/javascript">window.x = 1;</script>'
        "</head>"
        "<body>"
        "<!-- remove me -->"
        "<p>Keep<noscript>Fallback</noscript> tail.</p>"
        '<audio src="../media/a.mp3">Audio</audio>'
        '<video src="../media/v.mp4">Video</video>'
        "<canvas>Canvas</canvas>"
        '<iframe src="https://example.invalid">Frame</iframe>'
        "</body></html>"
    )
    doc = parse_xhtml(xhtml_raw)
    dom_res = clean_dom(doc, DomOptions())
    assert dom_res.comments_removed == 1
    assert dom_res.scripts_media_removed == 7

    serialized = serialize_xhtml(doc)
    for forbidden in (
        b"<script",
        b"<noscript",
        b"<audio",
        b"<video",
        b"<canvas",
        b"<iframe",
        b"page-template.xpgt",
        b"<!--",
    ):
        assert forbidden not in serialized
    assert b"main.css" in serialized
    p = doc.find(f".//{{{XHTML_NS}}}p")
    assert p is not None
    assert "".join(p.itertext()) == "Keep tail."

    opf_raw = (
        b'<?xml version="1.0" encoding="utf-8"?>'
        b'<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        b"<metadata/>"
        b"<manifest>"
        b'<item id="ch1" href="text/ch01.xhtml" media-type="application/xhtml+xml" '
        b'media-overlay="smil1" properties="scripted mathml"/>'
        b'<item id="js1" href="scripts/app.js" media-type="application/javascript"/>'
        b'<item id="mp3" href="media/clip.mp3" media-type="audio/mpeg"/>'
        b'<item id="mp4" href="media/clip.mp4" media-type="video/mp4"/>'
        b'<item id="smil1" href="media/ch01.smil" media-type="application/smil+xml"/>'
        b'<item id="xpgt1" href="styles/page-template.xpgt" '
        b'media-type="application/vnd.adobe-page-template+xml"/>'
        b'<item id="css1" href="styles/main.css" media-type="text/css"/>'
        b"</manifest>"
        b'<spine><itemref idref="ch1"/><itemref idref="js1"/></spine>'
        b"</package>"
    )
    opf_root = parse_opf(opf_raw)
    prune_res = prune_opf_scripts_and_media(opf_root)
    assert prune_res.removed_count == 5
    assert set(prune_res.removed_hrefs) == {
        "scripts/app.js",
        "media/clip.mp3",
        "media/clip.mp4",
        "media/ch01.smil",
        "styles/page-template.xpgt",
    }

    remaining_ids = [
        el.get("id") for el in opf_root.iter() if local_name(el.tag) == "item" and el.get("id")
    ]
    assert remaining_ids == ["ch1", "css1"]

    ch1 = next(
        el for el in opf_root.iter() if local_name(el.tag) == "item" and el.get("id") == "ch1"
    )
    assert ch1.get("media-overlay") is None
    assert ch1.get("properties") == "mathml"

    spine_idrefs = [el.get("idref") for el in opf_root.iter() if local_name(el.tag) == "itemref"]
    assert spine_idrefs == ["ch1"]


def test_clean_dom_preserves_inline_style_noise_classes_and_unwrap_empty_spans() -> None:
    raw = (
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>Inline Style Classes</title>"
        '<style type="text/css">'
        ".calibre1 { font-style: italic; } .MsoQuote { margin: 1em; }"
        "</style>"
        "</head>"
        "<body>"
        '<p class="calibre1 calibre99 MsoQuote MsoNormal">'
        "<span><span>Nested text</span></span>"
        '<span id="keep-id">Anchored</span>'
        "</p>"
        "</body></html>"
    )
    doc = parse_xhtml(raw)
    clean_dom(doc, DomOptions(), used_css_classes=set())

    p = doc.find(f".//{{{XHTML_NS}}}p")
    assert p is not None
    assert p.get("class") == "calibre1 MsoQuote"

    # Simulate Step 9 stripping style="..." and leaving attribute-less <span> wrappers.
    post_step9 = parse_xhtml(
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>S</title></head>'
        "<body><p>A <span><span><em>bold</em></span></span> "
        '<span dir="rtl">مرحبا</span> <span></span>B</p></body></html>'
    )
    unwrapped = unwrap_empty_spans(post_step9)
    assert unwrapped == 3
    out = serialize_xhtml(post_step9, minify=True).decode("utf-8")
    assert '<p>A <em>bold</em> <span dir="rtl">مرحبا</span> B</p>' in out


def test_clean_dom_preserves_role_doc_toc_only_on_nav_elements() -> None:
    nav_raw = (
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>Nav</title></head>"
        "<body>"
        '<nav id="landmarks" role="doc-landmarks" aria-label="Landmarks">'
        '  <ol><li><a href="ch01.xhtml">Start</a></li></ol>'
        "</nav>"
        '<nav id="contents" role="doc-toc" aria-label="TOC" data-x="1">'
        '  <h1 role="doc-title">Contents</h1>'
        '  <ol><li><a href="ch01.xhtml">Ch 1</a></li></ol>'
        "</nav>"
        "</body></html>"
    )
    nav_doc = parse_xhtml(nav_raw)
    clean_dom(nav_doc, DomOptions(), is_nav=True)

    navs = {el.get("id"): el for el in nav_doc.findall(f".//{{{XHTML_NS}}}nav")}
    assert navs["contents"].get("role") == "doc-toc"
    assert navs["contents"].get("aria-label") is None
    assert navs["contents"].get("data-x") is None
    assert navs["landmarks"].get("role") is None
    h1 = nav_doc.find(f".//{{{XHTML_NS}}}h1")
    assert h1 is not None
    assert h1.get("role") is None

    # In regular spine chapters (is_nav=False), role="doc-toc" is still stripped.
    chapter_doc = parse_xhtml(nav_raw)
    clean_dom(chapter_doc, DomOptions(), is_nav=False)
    ch_navs = {el.get("id"): el for el in chapter_doc.findall(f".//{{{XHTML_NS}}}nav")}
    assert ch_navs["contents"].get("role") is None
