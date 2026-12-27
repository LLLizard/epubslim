"""Deterministic synthetic EPUB fixture factories for unit and E2E testing."""

from __future__ import annotations

import zipfile
from typing import Literal

from tests.testkit.builder import (
    AssetSpec,
    ChapterSpec,
    EpubSpec,
    NavEntry,
    RawEntrySpec,
    build_epub_bytes,
    make_jpeg_bytes,
    make_png_bytes,
    make_spread_jpeg_bytes,
)

_DUMMY_TTF_BYTES: bytes = b"\x00\x01\x00\x00\x00\x00" + b"FAKEFONT" * 32


def build_minimal_epub2(*, store_media_uncompressed: bool = False) -> bytes:
    """Clean EPUB 2.0 book with toc.ncx, cover, and Calibre series metadata."""
    cover = AssetSpec(
        href="images/cover.jpg",
        data=make_jpeg_bytes(480, 720, progressive=False),
        media_type="image/jpeg",
        id="cover-image",
    )
    extra_meta = (
        '    <meta name="calibre:series" content="Fondazione"/>\n'
        '    <meta name="calibre:series_index" content="1"/>'
    )
    spec = EpubSpec(
        version="2.0",
        title="Minimal EPUB 2",
        author="Isaac Asimov",
        language="en",
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Chapter 1",
                body_xhtml="<h1>Chapter 1</h1>\n<p>Opening paragraph in EPUB 2.</p>",
            ),
            ChapterSpec(
                href="text/ch02.xhtml",
                title="Chapter 2",
                body_xhtml="<h1>Chapter 2</h1>\n<p>Second chapter paragraph.</p>",
            ),
        ),
        assets=(cover,),
        cover_asset_id="cover-image",
        extra_metadata_xml=extra_meta,
        include_ncx=True,
        include_nav=False,
        store_media_uncompressed=store_media_uncompressed,
    )
    return build_epub_bytes(spec)


def build_minimal_epub3(*, store_media_uncompressed: bool = False) -> bytes:
    """Clean EPUB 3.0 book with nav.xhtml + toc.ncx, nested TOC, and cover."""
    cover = AssetSpec(
        href="images/cover.jpg",
        data=make_jpeg_bytes(480, 800, progressive=False),
        media_type="image/jpeg",
        id="cover-img",
        properties="cover-image",
    )
    spec = EpubSpec(
        version="3.0",
        title="Minimal EPUB 3",
        author="Ada Lovelace",
        language="en",
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Part One",
                body_xhtml=(
                    "<h1>Part One</h1>\n"
                    "<p>Clean EPUB 3 body text.</p>\n"
                    '<section id="sec-1-1"><h2>Section 1.1</h2><p>Nested section.</p></section>'
                ),
            ),
            ChapterSpec(
                href="text/ch02.xhtml",
                title="Part Two",
                body_xhtml="<h1>Part Two</h1>\n<p>Closing remarks.</p>",
            ),
        ),
        assets=(cover,),
        cover_asset_id="cover-img",
        nav_entries=(
            NavEntry(
                title="Part One",
                href="text/ch01.xhtml",
                children=(NavEntry(title="Section 1.1", href="text/ch01.xhtml#sec-1-1"),),
            ),
            NavEntry(title="Part Two", href="text/ch02.xhtml"),
        ),
        include_ncx=True,
        include_nav=True,
        store_media_uncompressed=store_media_uncompressed,
    )
    return build_epub_bytes(spec)


def build_malformed_html_epub() -> bytes:
    """EPUB with broken HTML, bare entities, scripts/media, XPGT, orphan image, and OS junk."""
    malformed_raw = (
        b"<html><head><title>Broken</title>"
        b'<script type="text/javascript">alert("x");</script>'
        b"</head><body>"
        b"<!-- stray comment -->"
        b"<h1>Broken Chapter"
        b"<p>Unclosed paragraph with &nbsp; and &mdash; entities.<br>"
        b'<audio src="../media/clip.mp3">Audio</audio>'
        b'<video src="../media/clip.mp4">Video</video>'
        b"</body></html>"
    )
    assets = (
        AssetSpec(
            href="media/clip.mp3",
            data=b"ID3FAKEAUDIO",
            media_type="audio/mpeg",
            id="audio-1",
        ),
        AssetSpec(
            href="media/clip.mp4",
            data=b"\x00\x00\x00\x18ftypmp42",
            media_type="video/mp4",
            id="video-1",
        ),
        AssetSpec(
            href="styles/page-template.xpgt",
            data=b"<ade:template xmlns:ade='http://ns.adobe.com/2006/ade'/>",
            media_type="application/vnd.adobe-page-template+xml",
            id="xpgt-1",
        ),
        AssetSpec(
            href="images/orphan.png",
            data=make_png_bytes(64, 64),
            media_type="image/png",
            id="orphan-img",
            in_manifest=True,
        ),
    )
    raw_entries = (
        RawEntrySpec(arcname=".DS_Store", data=b"\x00\x00\x00\x01Bud1"),
        RawEntrySpec(arcname="__MACOSX/._content.opf", data=b"appledouble"),
    )
    spec = EpubSpec(
        version="3.0",
        title="Malformed HTML Book",
        author="Legacy Exporter",
        language="en",
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Broken Chapter",
                raw_bytes=malformed_raw,
            ),
        ),
        assets=assets,
        raw_entries=raw_entries,
    )
    return build_epub_bytes(spec)


def build_mojibake_latin_epub() -> bytes:
    """Italian/European EPUB mixing UTF-8-as-Latin1/CP1252 mojibake, ligatures, and clean UTF-8."""
    body = (
        "<h1>Capitolo Primo</h1>\n"
        "<p>PerchÃ© lâ€™estate Ã¨ cosÃ¬ calda â€” disse davanti al caffÃ¨ di cittÃ\xa0.</p>\n"
        "<p>La ﬁgura segue il ﬂusso tipograﬁco con spazi   multipli.</p>\n"
        "<p>Testo pulito già valido: perché, caffè, naïve, über, Łódź, résumé, ¿cómo estás?</p>"
    )
    spec = EpubSpec(
        version="3.0",
        title="Racconti Italiani",
        author="Italo Calvino",
        language="it",
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Capitolo Primo",
                lang="it",
                body_xhtml=body,
            ),
        ),
    )
    return build_epub_bytes(spec)


def build_cjk_ruby_vertical_epub() -> bytes:
    """Japanese/CJK vertical EPUB with <ruby>/<rt> annotations and full-width punctuation."""
    css = (
        "html { writing-mode: vertical-rl; -webkit-writing-mode: vertical-rl; }\n"
        "body { font-family: serif; line-height: 1.8; }\n"
        "rt { font-size: 0.5em; }\n"
    )
    body = (
        "<h1>第一章</h1>\n"
        "<p><ruby><rb>漢字</rb><rt>かんじ</rt></ruby>と"
        "<ruby>東京<rt>とうきょう</rt></ruby>の物語。</p>\n"
        "<p>「こんにちは、世界。」— 縦書きの本文テスト。</p>"
    )
    spec = EpubSpec(
        version="3.0",
        title="縦書きのテスト",
        author="夏目漱石",
        language="ja",
        page_progression_direction="rtl",
        stylesheets=(
            AssetSpec(
                href="styles/vertical.css",
                data=css.encode("utf-8"),
                media_type="text/css",
                id="css-vertical",
            ),
        ),
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="第一章",
                lang="ja",
                body_xhtml=body,
            ),
        ),
    )
    return build_epub_bytes(spec)


def build_rtl_epub() -> bytes:
    """Arabic & Hebrew RTL EPUB with dir='rtl', direction: rtl, and nested LTR span."""
    css = "body { direction: rtl; text-align: right; }\n"
    body = (
        '<h1 dir="rtl">الفصل الأول</h1>\n'
        '<p dir="rtl">مرحبا بالعالم في كتاب إلكتروني مع '
        '<span dir="ltr">ISBN 978-0-123456-78-9</span>.</p>\n'
        '<p dir="rtl" xml:lang="he">שלום עולם ובדיקת כיוון מימין לשמאל.</p>'
    )
    spec = EpubSpec(
        version="3.0",
        title="كتاب تجريبي",
        author="نجيب محفوظ",
        language="ar",
        page_progression_direction="rtl",
        stylesheets=(
            AssetSpec(
                href="styles/rtl.css",
                data=css.encode("utf-8"),
                media_type="text/css",
                id="css-rtl",
            ),
        ),
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="الفصل الأول",
                lang="ar",
                direction="rtl",
                body_xhtml=body,
            ),
        ),
    )
    return build_epub_bytes(spec)


def build_kepub_epub() -> bytes:
    """Kobo .kepub.epub fixture with koboSpan wrappers and redundant nested spans/divs."""
    body = (
        '<h1><span class="koboSpan" id="kobo.1.1">Kobo Chapter</span></h1>\n'
        '<div class="wrapper"><div>'
        '<p><span class="koboSpan" id="kobo.2.1">First sentence in Kobo markup.</span> '
        '<span class="koboSpan" id="kobo.2.2"><span>Second nested sentence.</span></span></p>'
        "</div></div>"
    )
    extra_meta = '    <meta name="kobo:version" content="1.0"/>'
    spec = EpubSpec(
        version="3.0",
        title="Kobo Edition Book",
        author="Kobo Author",
        language="en",
        extra_metadata_xml=extra_meta,
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Kobo Chapter",
                body_xhtml=body,
            ),
        ),
    )
    return build_epub_bytes(spec)


def build_oversized_chapter_epub(target_kb: int = 160) -> bytes:
    """EPUB whose first chapter exceeds target_kb with internal #fragment links."""
    target_bytes = target_kb * 1024
    sections: list[str] = ["<h1>Oversized Chapter</h1>"]
    paragraph_unit = (
        "Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor "
        "incididunt ut labore et dolore magna aliqua. Ut enim ad minim veniam, quis nostrud "
        "exercitation ullamco laboris nisi ut aliquip ex ea commodo consequat."
    )
    section_idx = 0
    current_size = len(sections[0].encode("utf-8"))
    while current_size < target_bytes or section_idx < 12:
        section_idx += 1
        block = (
            f'<section id="part-{section_idx}">\n'
            f"  <h2>Section {section_idx}</h2>\n"
            f"  <p>{paragraph_unit}</p>\n"
            f"  <p>{paragraph_unit}</p>\n"
            f"  <p>{paragraph_unit}</p>\n"
            "</section>"
        )
        sections.append(block)
        current_size += len(block.encode("utf-8")) + 1

    ch2_body = (
        "<h1>References</h1>\n"
        '<p>Jump back to <a href="ch01.xhtml#part-1">Part 1</a> and '
        '<a href="ch01.xhtml#part-10">Part 10</a>.</p>'
    )
    spec = EpubSpec(
        version="3.0",
        title="Oversized Chapter Book",
        author="Verbose Writer",
        language="en",
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Oversized Chapter",
                body_xhtml="\n".join(sections),
            ),
            ChapterSpec(
                href="text/ch02.xhtml",
                title="References",
                body_xhtml=ch2_body,
            ),
        ),
        nav_entries=(
            NavEntry(
                title="Oversized Chapter",
                href="text/ch01.xhtml",
                children=(
                    NavEntry(title="Section 1", href="text/ch01.xhtml#part-1"),
                    NavEntry(title="Section 10", href="text/ch01.xhtml#part-10"),
                ),
            ),
            NavEntry(title="References", href="text/ch02.xhtml"),
        ),
    )
    return build_epub_bytes(spec)


def build_light_novel_spread_epub() -> bytes:
    """Light Novel EPUB with a 1200x800 double-page spread, portrait art, and progressive JPEG."""
    assets = (
        AssetSpec(
            href="images/cover.jpg",
            data=make_jpeg_bytes(480, 800, progressive=False),
            media_type="image/jpeg",
            id="cover-img",
            properties="cover-image",
        ),
        AssetSpec(
            href="images/spread.jpg",
            data=make_spread_jpeg_bytes(1200, 800),
            media_type="image/jpeg",
            id="img-spread",
        ),
        AssetSpec(
            href="images/portrait.jpg",
            data=make_jpeg_bytes(480, 760, progressive=False),
            media_type="image/jpeg",
            id="img-portrait",
        ),
        AssetSpec(
            href="images/progressive.jpg",
            data=make_jpeg_bytes(600, 800, progressive=True),
            media_type="image/jpeg",
            id="img-progressive",
        ),
    )
    body = (
        "<h1>Illustration Gallery</h1>\n"
        '<p><img src="../images/spread.jpg" alt="Double Page Spread"/></p>\n'
        '<p><img src="../images/portrait.jpg" alt="Portrait Illustration"/></p>\n'
        '<p><img src="../images/progressive.jpg" alt="Progressive Illustration"/></p>'
    )
    spec = EpubSpec(
        version="3.0",
        title="Light Novel Volume 1",
        author="LN Author",
        language="en",
        cover_asset_id="cover-img",
        assets=assets,
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Illustration Gallery",
                body_xhtml=body,
            ),
        ),
    )
    return build_epub_bytes(spec)


def build_broken_toc_epub() -> bytes:
    """EPUB 3 with broken TOC targets (missing file + missing fragment) and unindexed chapter."""
    spec = EpubSpec(
        version="3.0",
        title="Broken TOC Book",
        author="Editor",
        language="en",
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Chapter 1",
                body_xhtml='<h1 id="intro">Chapter 1</h1>\n<p>Valid chapter text.</p>',
            ),
            ChapterSpec(
                href="text/ch02.xhtml",
                title="Chapter 2",
                body_xhtml="<h1>Chapter 2</h1>\n<p>Present in spine but absent from TOC.</p>",
            ),
        ),
        nav_entries=(
            NavEntry(
                title="Chapter 1",
                href="text/ch01.xhtml#intro",
                children=(NavEntry(title="Missing Anchor", href="text/ch01.xhtml#missing-anchor"),),
            ),
            NavEntry(title="Missing File", href="text/does_not_exist.xhtml"),
        ),
        include_ncx=True,
        include_nav=True,
    )
    return build_epub_bytes(spec)


def build_drm_epub(kind: Literal["rights", "encryption"] = "encryption") -> bytes:
    """EPUB containing real DRM protection (rights.xml or encrypted chapter in encryption.xml)."""
    if kind == "rights":
        raw = RawEntrySpec(
            arcname="META-INF/rights.xml",
            data=(
                b'<?xml version="1.0" encoding="UTF-8"?>\n'
                b'<rights xmlns="http://ns.adobe.com/adept"><licenseToken/></rights>\n'
            ),
        )
    else:
        raw = RawEntrySpec(
            arcname="META-INF/encryption.xml",
            data=(
                b'<?xml version="1.0" encoding="UTF-8"?>\n'
                b'<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
                b'xmlns:enc="http://www.w3.org/2001/04/xmlenc#">\n'
                b"  <enc:EncryptedData>\n"
                b'    <enc:EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>\n'
                b'    <enc:CipherData><enc:CipherReference URI="OEBPS/text/ch01.xhtml"/>'
                b"</enc:CipherData>\n"
                b"  </enc:EncryptedData>\n"
                b"</encryption>\n"
            ),
        )
    spec = EpubSpec(
        version="3.0",
        title="DRM Protected Book",
        author="Publisher",
        language="en",
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Locked Chapter",
                body_xhtml="<h1>Locked Chapter</h1>\n<p>Encrypted payload placeholder.</p>",
            ),
        ),
        raw_entries=(raw,),
    )
    return build_epub_bytes(spec)


def build_font_obfuscation_epub() -> bytes:
    """Valid EPUB with IDPF font-only encryption.xml (must NOT trigger DRM rejection)."""
    font_asset = AssetSpec(
        href="fonts/book.ttf",
        data=_DUMMY_TTF_BYTES,
        media_type="font/ttf",
        id="font-book",
    )
    encryption_xml = RawEntrySpec(
        arcname="META-INF/encryption.xml",
        data=(
            b'<?xml version="1.0" encoding="UTF-8"?>\n'
            b'<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
            b'xmlns:enc="http://www.w3.org/2001/04/xmlenc#">\n'
            b"  <enc:EncryptedData>\n"
            b'    <enc:EncryptionMethod Algorithm="http://www.idpf.org/2008/embedding"/>\n'
            b'    <enc:CipherData><enc:CipherReference URI="OEBPS/fonts/book.ttf"/>'
            b"</enc:CipherData>\n"
            b"  </enc:EncryptedData>\n"
            b"</encryption>\n"
        ),
    )
    spec = EpubSpec(
        version="3.0",
        title="Obfuscated Font Book",
        author="Type Foundry",
        language="en",
        assets=(font_asset,),
        raw_entries=(encryption_xml,),
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Chapter 1",
                body_xhtml="<h1>Chapter 1</h1>\n<p>Readable text with obfuscated font.</p>",
            ),
        ),
    )
    return build_epub_bytes(spec)


def build_complex_css_tables_footnotes_epub() -> bytes:
    """EPUB with embedded fonts, desktop CSS hacks, empty CSS, wide table, and footnotes."""
    main_css = (
        '@font-face { font-family: "CustomBookFont"; src: url("../fonts/custom.ttf"); }\n'
        'body { font-family: "CustomBookFont", serif; color: #333333; background-color: #fafafa; '
        "text-align: justify; }\n"
        ".desktop-box { position: fixed; float: left; width: 900px; margin: 40px; }\n"
        ".never-used-selector { padding: 80px; border: 2px solid #000; }\n"
    )
    body = (
        "<h1>Complex Layout</h1>\n"
        '<p style="color: red; font-size: 18px;" class="desktop-box">'
        'Paragraph with footnote<a epub:type="noteref" href="#fn1">1</a> and '
        'legacy note<a href="#fn2">2</a>.</p>\n'
        "<table>\n"
        "  <thead>\n"
        "    <tr><th>Code</th><th>Region</th><th>Year</th><th>Metric</th><th>Notes</th></tr>\n"
        "  </thead>\n"
        "  <tbody>\n"
        "    <tr><td>A1</td><td>North</td><td>2024</td><td>42.5</td><td>Baseline</td></tr>\n"
        "    <tr><td>B2</td><td>South</td><td>2025</td><td>61.0</td><td>Updated</td></tr>\n"
        "  </tbody>\n"
        "</table>\n"
        '<aside epub:type="footnote" id="fn1"><p>EPUB 3 aside footnote text.</p></aside>\n'
        '<p><span id="fn2">Legacy inline span footnote target.</span></p>'
    )
    spec = EpubSpec(
        version="3.0",
        title="Complex Styling and Tables",
        author="Layout Designer",
        language="en",
        stylesheets=(
            AssetSpec(
                href="styles/main.css",
                data=main_css.encode("utf-8"),
                media_type="text/css",
                id="css-main",
            ),
            AssetSpec(
                href="styles/empty.css",
                data=b"/* empty stylesheet */\n",
                media_type="text/css",
                id="css-empty",
            ),
        ),
        assets=(
            AssetSpec(
                href="fonts/custom.ttf",
                data=_DUMMY_TTF_BYTES,
                media_type="font/ttf",
                id="font-custom",
            ),
        ),
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Complex Layout",
                body_xhtml=body,
            ),
        ),
    )
    return build_epub_bytes(spec)


def build_zip_slip_epub() -> bytes:
    """Malicious EPUB archive containing a path-traversal entry for zip-slip tests."""
    spec = EpubSpec(
        version="3.0",
        title="Zip Slip Archive",
        author="Security Test",
        language="en",
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Chapter 1",
                body_xhtml="<h1>Chapter 1</h1>\n<p>Benign text.</p>",
            ),
        ),
        raw_entries=(
            RawEntrySpec(
                arcname="../escaped.txt",
                data=b"should never be extracted",
                compress_type=zipfile.ZIP_DEFLATED,
            ),
        ),
    )
    return build_epub_bytes(spec)


def build_xxe_epub() -> bytes:
    """EPUB containing an XML external entity declaration to verify XXE-safe parsing."""
    xxe_xhtml = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<!DOCTYPE html [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>\n'
        b'<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en" lang="en">\n'
        b"<head><title>XXE Probe</title></head>\n"
        b"<body><h1>XXE Probe</h1><p>Payload: &xxe;</p></body>\n"
        b"</html>\n"
    )
    spec = EpubSpec(
        version="3.0",
        title="XXE Probe Book",
        author="Security Test",
        language="en",
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="XXE Probe",
                raw_bytes=xxe_xhtml,
            ),
        ),
    )
    return build_epub_bytes(spec)
