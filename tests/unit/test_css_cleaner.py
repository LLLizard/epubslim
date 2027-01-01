"""Pure offline unit tests for epubslim.core.css_cleaner."""

from __future__ import annotations

import pytest

from epubslim.core.contracts import CssOptions
from epubslim.core.css_cleaner import (
    DocumentUsage,
    InlineStyleCache,
    collect_declared_font_families,
    collect_document_usage,
    prune_opf_fonts,
    prune_opf_stylesheets,
    prune_xhtml_stylesheet_links,
    sanitize_inline_styles,
    sanitize_stylesheet,
)
from epubslim.core.dom_cleaner import CHAPTER_BREAK_CSS
from epubslim.core.metadata import parse_opf
from epubslim.core.xhtml import parse_xhtml, serialize_xhtml

pytestmark = pytest.mark.unit


def test_strip_font_face_and_dangling_font_family_preserves_monospace() -> None:
    css = (
        '@font-face { font-family: "CustomSerif"; src: url("../fonts/custom.ttf"); }\n'
        'body { font-family: "CustomSerif", Georgia, serif; margin-top: 0.5em; }\n'
        'code, pre { font-family: "Fira Code", monospace; font-size: 0.9em; }\n'
        "blockquote { font-family: serif; font-style: italic; }\n"
    )
    usage = DocumentUsage(tags=frozenset({"html", "body", "code", "pre", "blockquote"}))

    # Default: embedded fonts and dangling custom font-family declarations stripped.
    res = sanitize_stylesheet(css, CssOptions(), usage=usage)
    assert res.is_empty is False
    assert res.font_face_removed == 1
    assert "@font-face" not in res.css_text
    assert "CustomSerif" not in res.css_text
    assert "Georgia" not in res.css_text
    assert "Fira Code" not in res.css_text
    assert "font-family:monospace" in res.css_text
    assert "font-family:serif" in res.css_text
    assert "margin-top:0.5em" in res.css_text

    # When remove_embedded_fonts=False, declared @font-face and its references are retained.
    kept = sanitize_stylesheet(
        css,
        CssOptions(remove_embedded_fonts=False),
        usage=usage,
    )
    assert kept.font_face_removed == 0
    assert "@font-face" in kept.css_text
    assert "CustomSerif" in kept.css_text


def test_prune_unused_selectors_preserves_pseudos_and_active_media() -> None:
    doc = parse_xhtml(
        b'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
        b'<body><h1 id="title">H</h1><p class="intro">Hello <a href="#title">link</a></p>'
        b"</body></html>"
    )
    usage = collect_document_usage([doc])
    assert {"html", "head", "title", "body", "h1", "p", "a"} <= usage.tags
    assert "intro" in usage.classes
    assert "title" in usage.ids

    css = (
        ".never-used { font-style: italic; }\n"
        "#missing-id { font-weight: bold; }\n"
        "p.intro::first-line, .dead-class { font-variant: small-caps; }\n"
        "a:hover { text-decoration: underline; }\n"
        "p:not(.ghost) { text-indent: 1em; }\n"
        "@media screen {\n"
        "  #title { text-align: center; }\n"
        "  .also-unused { margin-top: 1em; }\n"
        "}\n"
        "@media print {\n"
        "  .print-only-missing { margin-top: 2em; }\n"
        "}\n"
    )
    res = sanitize_stylesheet(css, CssOptions(), usage=usage)
    assert res.is_empty is False
    assert ".never-used" not in res.css_text
    assert "#missing-id" not in res.css_text
    assert ".dead-class" not in res.css_text
    assert ".also-unused" not in res.css_text
    assert "@media print" not in res.css_text
    assert "p.intro::first-line{font-variant:small-caps}" in res.css_text
    assert "a:hover{text-decoration:underline}" in res.css_text
    assert "p:not(.ghost){text-indent:1em}" in res.css_text
    assert "@media screen{#title{text-align:center}}" in res.css_text
    assert res.rules_pruned >= 4


def test_small_screen_sanitization_strips_colors_layout_hacks_and_excess_sizing() -> None:
    css = (
        "body {\n"
        "  color: #333333;\n"
        "  background-color: #fafafa;\n"
        "  text-shadow: 1px 1px #000;\n"
        "  box-shadow: 0 2px 4px #000;\n"
        "  opacity: 0.85;\n"
        "  text-align: justify;\n"
        "  line-height: 1.8;\n"
        "  font-size: 16px;\n"
        "}\n"
        "h1 { text-align: center; font-size: 1.5em; }\n"
        ".epigraph { text-align: right; margin-left: 1em; padding-right: 10px; }\n"
        ".desktop-box {\n"
        "  position: fixed;\n"
        "  float: left;\n"
        "  display: flex;\n"
        "  column-count: 2;\n"
        "  widows: 3;\n"
        "  orphans: 3;\n"
        "  letter-spacing: 0.1em;\n"
        "  word-spacing: 0.2em;\n"
        "  width: 900px;\n"
        "  min-width: 600px;\n"
        "  max-width: 1000px;\n"
        "  margin-left: 40px;\n"
        "  padding-right: 10%;\n"
        "  margin: 20px 40px;\n"
        "}\n"
        ".hidden { opacity: 0; }\n"
        "img { max-width: 100%; width: 480px; }\n"
    )
    usage = DocumentUsage(
        tags=frozenset({"body", "h1", "p", "div", "img"}),
        classes=frozenset({"epigraph", "desktop-box", "hidden"}),
    )

    res = sanitize_stylesheet(css, CssOptions(), usage=usage)
    assert res.is_empty is False
    # body had only stripped properties -> entire rule pruned.
    assert "body{" not in res.css_text
    assert "color:" not in res.css_text
    assert "background-color:" not in res.css_text
    assert "text-shadow:" not in res.css_text
    assert "box-shadow:" not in res.css_text
    assert "opacity:0.85" not in res.css_text
    assert "text-align:justify" not in res.css_text
    assert "line-height:" not in res.css_text
    assert "font-size:16px" not in res.css_text

    # Preserved intentional alignment, relative heading size, subtle margins, hidden opacity, img.
    assert "h1{text-align:center;font-size:1.5em}" in res.css_text
    assert ".epigraph{text-align:right;margin-left:1em;padding-right:10px}" in res.css_text
    assert ".hidden{opacity:0}" in res.css_text
    assert "img{max-width:100%;width:480px}" in res.css_text

    # Layout hacks and text-block widths removed; shorthand horizontal margin clamped to 15px.
    assert "position:" not in res.css_text
    assert "float:" not in res.css_text
    assert "display:flex" not in res.css_text
    assert "column-count:" not in res.css_text
    assert "widows:" not in res.css_text
    assert "orphans:" not in res.css_text
    assert "letter-spacing:" not in res.css_text
    assert "word-spacing:" not in res.css_text
    assert "width:900px" not in res.css_text
    assert "margin-left:40px" not in res.css_text
    assert "padding-right:10%" not in res.css_text
    assert ".desktop-box{margin:20px 15px}" in res.css_text
    assert res.properties_pruned >= 18

    # Master switch off: small-screen properties preserved.
    passthrough = sanitize_stylesheet(
        "p { color: #222; text-align: justify; float: left; }",
        CssOptions(sanitize_for_small_screen=False, remove_unused_css=False),
    )
    assert "color:#222" in passthrough.css_text
    assert "text-align:justify" in passthrough.css_text
    assert "float:left" in passthrough.css_text


def test_preserves_multilingual_direction_and_writing_mode() -> None:
    css = (
        "html { writing-mode: vertical-rl; -epub-writing-mode: vertical-rl; "
        "-webkit-writing-mode: vertical-rl; }\n"
        "body { direction: rtl; text-align: right; color: #111; }\n"
        "rt { font-size: 0.5em; }\n"
    )
    usage = DocumentUsage(tags=frozenset({"html", "body", "rt"}))
    res = sanitize_stylesheet(css, CssOptions(), usage=usage)
    assert res.is_empty is False
    assert "writing-mode:vertical-rl" in res.css_text
    assert "-epub-writing-mode:vertical-rl" in res.css_text
    assert "-webkit-writing-mode:vertical-rl" in res.css_text
    assert "direction:rtl" in res.css_text
    assert "text-align:right" in res.css_text
    assert "rt{font-size:0.5em}" in res.css_text
    assert "color:" not in res.css_text


def test_sanitize_inline_styles_and_embedded_style_blocks() -> None:
    xhtml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>Inline</title>"
        f'<style type="text/css">{CHAPTER_BREAK_CSS}</style>'
        '<style type="text/css">.dead { color: red; }</style>'
        "</head>"
        "<body>"
        '<h1 class="epubslim-chapter-break">Ch 1</h1>'
        '<p style="color: red; font-size: 18px; text-align: justify;">Cleaned</p>'
        '<p style="direction: rtl; text-align: right; color: #444;">RTL</p>'
        '<img src="a.jpg" alt="pic" style="width: 300px; box-shadow: 0 0 5px #000;"/>'
        "</body></html>"
    ).encode()
    doc = parse_xhtml(xhtml)
    usage = collect_document_usage([doc])

    res = sanitize_inline_styles(doc, CssOptions(), usage=usage)
    assert res.attrs_removed == 1
    assert res.style_blocks_pruned == 1
    assert res.properties_pruned >= 5

    out = serialize_xhtml(doc, minify=True).decode("utf-8")
    assert "epubslim-chapter-break{page-break-before:always;break-before:page}" in out
    assert ".dead" not in out
    assert "<p>Cleaned</p>" in out
    assert 'style="direction:rtl;text-align:right"' in out
    assert 'style="width:300px"' in out
    assert "box-shadow" not in out


def test_opf_font_and_empty_stylesheet_link_pruning() -> None:
    opf_xml = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        b"<metadata/>"
        b"<manifest>"
        b'  <item id="ch1" href="text/ch01.xhtml" media-type="application/xhtml+xml"/>'
        b'  <item id="css1" href="styles/main.css" media-type="text/css"/>'
        b'  <item id="css2" href="styles/empty.css" media-type="text/css"/>'
        b'  <item id="f1" href="fonts/book.ttf" media-type="font/ttf"/>'
        b'  <item id="f2" href="fonts/alt.woff2" media-type="application/font-woff2"/>'
        b"</manifest>"
        b'<spine><itemref idref="ch1"/></spine>'
        b"</package>"
    )
    opf_root = parse_opf(opf_xml)

    font_res = prune_opf_fonts(opf_root)
    assert font_res.removed_count == 2
    assert font_res.removed_hrefs == ("fonts/alt.woff2", "fonts/book.ttf")

    css_removed = prune_opf_stylesheets(opf_root, ["styles/empty.css"])
    assert css_removed == 1

    remaining_hrefs = [
        el.get("href") for el in opf_root.iter() if el.tag.endswith("}item") or el.tag == "item"
    ]
    assert remaining_hrefs == ["text/ch01.xhtml", "styles/main.css"]

    doc = parse_xhtml(
        b'<html xmlns="http://www.w3.org/1999/xhtml">'
        b"<head><title>T</title>"
        b'<link rel="stylesheet" type="text/css" href="../styles/main.css"/>'
        b'<link rel="stylesheet" type="text/css" href="../styles/empty.css"/>'
        b"</head><body><p>Body</p></body></html>"
    )
    links_removed = prune_xhtml_stylesheet_links(
        doc,
        "OEBPS/text/ch01.xhtml",
        {"OEBPS/styles/empty.css"},
    )
    assert links_removed == 1
    out = serialize_xhtml(doc, minify=True).decode("utf-8")
    assert "../styles/main.css" in out
    assert "../styles/empty.css" not in out


def test_css_shared_font_face_families_and_generic_font_shorthands() -> None:
    fonts_css = '@font-face { font-family: "BookSerif"; src: url("../fonts/book.ttf"); }\n'
    main_css = (
        'p.lead { font-family: "BookSerif", serif; font-style: italic; }\n'
        'p.missing { font-family: "GhostFont", serif; margin-top: 0.5em; }\n'
        "h2 { font: italic bold 1.2em/1.4 serif; }\n"
        "code { font: 0.9em monospace; }\n"
        'blockquote { font: italic 1.1em "BookSerif", serif; }\n'
        'pre { font: 0.9em "Fira Code", monospace; }\n'
        'div.bad { font: bold 1.1em "GhostFont", sans-serif; }\n'
    )
    usage = DocumentUsage(
        tags=frozenset({"p", "h2", "code", "blockquote", "pre", "div"}),
        classes=frozenset({"lead", "missing", "bad"}),
    )

    shared = collect_declared_font_families([fonts_css, main_css])
    assert shared == frozenset({"bookserif"})

    # 1. With remove_embedded_fonts=False, shared @font-face families survive across stylesheets.
    kept = sanitize_stylesheet(
        main_css,
        CssOptions(remove_embedded_fonts=False),
        usage=usage,
        declared_font_families=shared,
    )
    assert 'p.lead{font-family:"BookSerif", serif;font-style:italic}' in kept.css_text
    assert 'blockquote{font:italic 1.1em "BookSerif", serif}' in kept.css_text
    assert "GhostFont" not in kept.css_text
    assert "h2{font:italic bold 1.2em/1.4 serif}" in kept.css_text
    assert "code{font:0.9em monospace}" in kept.css_text
    assert "pre{font-family:monospace}" in kept.css_text
    assert "div.bad" not in kept.css_text

    # 2. With remove_embedded_fonts=True, generic font: shorthands remain while custom ones strip.
    stripped = sanitize_stylesheet(main_css, CssOptions(remove_embedded_fonts=True), usage=usage)
    assert "h2{font:italic bold 1.2em/1.4 serif}" in stripped.css_text
    assert "code{font:0.9em monospace}" in stripped.css_text
    assert "BookSerif" not in stripped.css_text
    assert "pre{font-family:monospace}" in stripped.css_text

    # 3. Inline styles & <style> blocks honor shared @font-face families when keep-fonts is on.
    doc = parse_xhtml(
        b'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>F</title>'
        b'<style type="text/css">@font-face{font-family:"LocalSans";src:url("l.ttf");}</style>'
        b"</head><body>"
        b"<p style=\"font-family: 'BookSerif', serif;\">Shared</p>"
        b"<p style=\"font-family: 'LocalSans', sans-serif;\">Local</p>"
        b'<p style="font: bold 1.1em serif;">Generic</p>'
        b"<p style=\"font-family: 'Missing', serif;\">Dangling</p>"
        b"</body></html>"
    )
    sanitize_inline_styles(
        doc,
        CssOptions(remove_embedded_fonts=False),
        usage=collect_document_usage([doc]),
        declared_font_families=shared,
    )
    out = serialize_xhtml(doc, minify=True).decode("utf-8")
    assert "BookSerif" in out
    assert "LocalSans" in out
    assert 'style="font:bold 1.1em serif"' in out
    assert "Missing" not in out


def test_sanitize_inline_styles_clears_emptied_style_when_prune_disabled() -> None:
    doc = parse_xhtml(
        b'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title>'
        b'<style type="text/css">'
        b".bg { background-image: url('../images/bg.jpg'); color: #111; }"
        b"</style></head>"
        b'<body><div class="bg">Hello</div></body></html>'
    )
    res = sanitize_inline_styles(
        doc,
        CssOptions(prune_empty_stylesheets=False),
        usage=collect_document_usage([doc]),
    )
    assert res.style_blocks_pruned == 0
    assert res.properties_pruned >= 2
    out = serialize_xhtml(doc, minify=True).decode("utf-8")
    assert "bg.jpg" not in out
    assert "background-image" not in out


def test_css_fast_path_matches_cssutils_on_edge_cases() -> None:
    usage = DocumentUsage(
        tags=frozenset({"html", "body", "p", "code", "img", "span"}),
        classes=frozenset({"keep", "note"}),
    )
    css = (
        '/* header comment with { fake: "};" } */\n'
        '@import "extra.css";\n'
        '@font-face { font-family: "CustomBook"; src: url("f.ttf"); }\n'
        ".unused-1 { color: red; width: 999px; content: '{brace}'; }\n"
        ".keep {\n"
        "  color: #222 !important;\n"
        "  text-align: center !important;\n"
        '  content: "hello; {world}";\n'
        "  margin: 10px 40px;\n"
        "}\n"
        "code { font-family: 'CustomBook', monospace; font-size: 0.9em; }\n"
        "img { width: 300px; color: red; }\n"
        "@media screen and (min-width: 300px) {\n"
        "  .note { font-style: italic; background: #fff; }\n"
        "  .dead-media { font-weight: bold; }\n"
        "}\n"
        "@page { margin: 2em 4em; color: #000; }\n"
    )
    res = sanitize_stylesheet(css, CssOptions(), usage=usage)
    assert res.is_empty is False
    assert res.font_face_removed == 1
    assert ".unused-1" not in res.css_text
    assert ".dead-media" not in res.css_text
    assert '@import "extra.css";' in res.css_text
    assert "text-align:center !important" in res.css_text
    assert "margin:10px 15px" in res.css_text
    assert "code{font-family:monospace;font-size:0.9em}" in res.css_text
    assert "img{width:300px}" in res.css_text
    assert "@media screen and (min-width: 300px){.note{font-style:italic}}" in res.css_text
    assert "@page{margin:2em 1.5em}" in res.css_text

    # Unbalanced brace falls back cleanly to cssutils without crashing.
    malformed = ".keep { font-style: italic; color: #111; } .broken { color: red"
    fallback_res = sanitize_stylesheet(malformed, CssOptions(), usage=usage)
    assert ".keep{font-style:italic}" in fallback_res.css_text

    # Shared inline cache must isolate tag contexts (p vs code vs img) and local @font-face docs.
    shared_cache: InlineStyleCache = {}
    doc1 = parse_xhtml(
        b'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>C1</title></head><body>'
        b'<p style="width: 300px; font-style: italic;">A</p>'
        b'<img src="a.jpg" alt="a" style="width: 300px; font-style: italic;"/>'
        b'<code style="font-family: MyFont; font-weight: bold;">x</code>'
        b'<p style="font-family: MyFont; font-weight: bold;">y</p>'
        b'<p style="width: 300px; font-style: italic;">A2</p>'
        b"</body></html>"
    )
    res1 = sanitize_inline_styles(doc1, CssOptions(), style_cache=shared_cache)
    assert res1.properties_pruned >= 3
    out1 = serialize_xhtml(doc1, minify=True).decode("utf-8")
    assert '<p style="font-style:italic">A</p>' in out1
    assert '<p style="font-style:italic">A2</p>' in out1
    assert 'style="width:300px;font-style:italic"' in out1
    assert '<code style="font-family:monospace;font-weight:bold">x</code>' in out1
    assert '<p style="font-weight:bold">y</p>' in out1

    # Local @font-face in doc2 must not poison shared_cache for doc3 when keep-fonts is active.
    doc2 = parse_xhtml(
        b'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>C2</title>'
        b'<style>@font-face { font-family: "OnlyDoc2"; src: url("d2.ttf"); }</style>'
        b"</head><body>"
        b'<p style="font-family: OnlyDoc2, serif;">Keep in doc2</p>'
        b"</body></html>"
    )
    doc3 = parse_xhtml(
        b'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>C3</title></head><body>'
        b'<p style="font-family: OnlyDoc2, serif;">Strip in doc3</p>'
        b"</body></html>"
    )
    keep_opts = CssOptions(remove_embedded_fonts=False)
    shared_keep_cache: InlineStyleCache = {}
    sanitize_inline_styles(doc2, keep_opts, style_cache=shared_keep_cache)
    sanitize_inline_styles(doc3, keep_opts, style_cache=shared_keep_cache)
    assert "OnlyDoc2" in serialize_xhtml(doc2, minify=True).decode("utf-8")
    assert "OnlyDoc2" not in serialize_xhtml(doc3, minify=True).decode("utf-8")
