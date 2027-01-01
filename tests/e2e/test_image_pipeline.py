"""End-to-end tests for image processing, SVG unwrap, orphans & cover generation."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from lxml import etree
from PIL import Image, ImageDraw
from tests.testkit import (
    AssetSpec,
    ChapterSpec,
    EpubSpec,
    RawEntrySpec,
    assert_image_dimensions_within,
    assert_jpeg_is_baseline_sof0,
    assert_opf_manifest_and_spine_valid,
    assert_toc_targets_resolve,
    assert_valid_epub_zip,
    assert_valid_xhtml_documents,
    build_epub_bytes,
    build_font_obfuscation_epub,
    get_flattened_image_data,
)

from epubslim.core.contracts import (
    CssOptions,
    DeviceId,
    ErrorCode,
    ImageMode,
    ImageOptions,
    PresetId,
    ProcessingOptions,
    ProgressEvent,
)
from epubslim.core.image_processor import IMG_ALT_CAPTION_CLASS
from epubslim.core.metadata import OPF_NS
from epubslim.core.profiles import get_device_profile, resolve_processing_options
from epubslim.core.xhtml import XHTML_NS
from epubslim.engine.pipeline import process_epub

pytestmark = pytest.mark.e2e

_NS = {"x": XHTML_NS, "opf": OPF_NS}


def _strict_parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)


def _make_gradient_png(width: int, height: int) -> bytes:
    img = Image.new("RGB", (width, height))
    px = img.load()
    assert px is not None
    for y in range(height):
        for x in range(width):
            px[x, y] = (
                int((x * 255) / max(1, width - 1)),
                int((y * 255) / max(1, height - 1)),
                int(((x + y) * 255) / max(1, width + height - 2)),
            )
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_diagram_png(width: int = 360, height: int = 240) -> bytes:
    img = Image.new("L", (width, height), color=255)
    draw = ImageDraw.Draw(img)
    draw.rectangle((16, 16, width - 16, height - 16), outline=0, width=4)
    draw.rectangle((48, 48, 148, 120), fill=170, outline=0, width=3)
    draw.line((148, 84, 230, 84), fill=0, width=3)
    draw.rectangle((230, 48, 310, 120), fill=85, outline=0, width=3)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_small_gray_baseline_jpeg(width: int = 240, height: int = 180) -> bytes:
    img = Image.new("L", (width, height), color=180)
    draw = ImageDraw.Draw(img)
    draw.rectangle((40, 40, 200, 140), fill=90)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80, progressive=False)
    return buf.getvalue()


def _build_rich_images_epub() -> tuple[bytes, bytes]:
    small_gray_jpg = _make_small_gray_baseline_jpeg()
    cover_png = _make_gradient_png(700, 1100)
    photo_png = _make_gradient_png(800, 600)
    diagram_png = _make_diagram_png(360, 240)
    svg_target_png = _make_diagram_png(300, 200)
    orphan_png = _make_diagram_png(120, 120)

    complex_paths = "".join(f'<path d="M{i} 0 L{i + 1} 10"/>' for i in range(24))

    ch1 = ChapterSpec(
        href="text/ch01.xhtml",
        title="Chapter 1",
        body_xhtml=(
            "<h1>Chapter 1</h1>"
            '<p><img src="../images/photo.png" alt="Sunset over the Alps"/></p>'
            '<p><img src="../images/small_gray.jpg" alt="Small baseline image"/></p>'
        ),
    )
    ch2 = ChapterSpec(
        href="text/ch02.xhtml",
        title="Chapter 2",
        body_xhtml=('<h1>Chapter 2</h1><p><img src="../images/diagram.png" alt="img02.png"/></p>'),
    )
    # Chapter 3 (> 2nd spine item!) contains inline <svg> image wrapper + complex vector <svg>.
    ch3_raw = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:xlink="http://www.w3.org/1999/xlink">'
        "<head><title>Chapter 3</title></head>"
        "<body><h1>Chapter 3</h1>"
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 200">'
        "<title>Chapter Three Diagram</title>"
        '<image width="300" height="200" xlink:href="../images/svg_wrapped.png"/>'
        "</svg>"
        f'<svg id="vec-complex" xmlns="http://www.w3.org/2000/svg">{complex_paths}</svg>'
        "</body></html>"
    ).encode()
    ch3 = ChapterSpec(href="text/ch03.xhtml", title="Chapter 3", raw_bytes=ch3_raw)

    spec = EpubSpec(
        version="3.0",
        title="Illustrated Test Book",
        author="Elena Verdi",
        language="en",
        chapters=(ch1, ch2, ch3),
        assets=(
            AssetSpec(
                href="images/cover.png",
                data=cover_png,
                media_type="image/png",
                id="cover-img",
                properties="cover-image",
            ),
            AssetSpec(
                href="images/photo.png",
                data=photo_png,
                media_type="image/png",
                id="img-photo",
            ),
            AssetSpec(
                href="images/small_gray.jpg",
                data=small_gray_jpg,
                media_type="image/jpeg",
                id="img-small-gray",
            ),
            AssetSpec(
                href="images/diagram.png",
                data=diagram_png,
                media_type="image/png",
                id="img-diagram",
            ),
            AssetSpec(
                href="images/svg_wrapped.png",
                data=svg_target_png,
                media_type="image/png",
                id="img-svg-wrapped",
            ),
            AssetSpec(
                href="images/orphan.png",
                data=orphan_png,
                media_type="image/png",
                id="img-orphan",
            ),
        ),
        cover_asset_id="cover-img",
    )
    return build_epub_bytes(spec), small_gray_jpg


def test_pipeline_image_modes_fastpath_svg_unwrap_and_orphans(tmp_path: Path) -> None:
    raw_epub, small_gray_bytes = _build_rich_images_epub()
    src = tmp_path / "illustrated.epub"
    src.write_bytes(raw_epub)
    x4 = get_device_profile(DeviceId.X4_CLASSIC)

    # 1. Default grayscale_jpeg: fast-path skips small_gray.jpg, converts others to baseline L JPEG,
    #    removes orphan.png, unwraps <svg> in ch03, warns on complex vector <svg>, deterministic.
    out_gray1 = tmp_path / "gray1.epub"
    out_gray2 = tmp_path / "gray2.epub"
    events: list[ProgressEvent] = []
    rep1 = process_epub(src, out_gray1, ProcessingOptions(), events.append)
    rep2 = process_epub(src, out_gray2, ProcessingOptions())

    assert rep1.success is True
    assert rep2.success is True
    assert rep1.error_code is ErrorCode.OK
    assert rep1.stats.images_skipped == 1
    assert rep1.stats.images_converted == 4
    assert rep1.stats.orphan_images_removed == 1
    assert rep1.stats.inline_svgs_processed == 2
    assert rep1.stats.cover_generated is False
    assert any("complex inline vector <svg>" in w for w in rep1.warnings)
    assert any(e.step_id == "process_images" for e in events)
    assert [e.percent for e in events] == sorted(e.percent for e in events)
    assert out_gray1.read_bytes() == out_gray2.read_bytes()

    gray_bytes = out_gray1.read_bytes()
    assert_valid_epub_zip(gray_bytes, require_stored_media=True)
    opf_summary = assert_opf_manifest_and_spine_valid(gray_bytes)
    assert_valid_xhtml_documents(gray_bytes)
    assert_toc_targets_resolve(gray_bytes)
    assert opf_summary.cover_href == "OEBPS/images/cover.jpg"

    with zipfile.ZipFile(out_gray1, "r") as zf:
        names = set(zf.namelist())
        assert "OEBPS/images/orphan.png" not in names
        assert "OEBPS/images/photo.png" not in names
        assert "OEBPS/images/photo.jpg" in names
        assert "OEBPS/images/diagram.jpg" in names
        assert "OEBPS/images/svg_wrapped.jpg" in names
        assert "OEBPS/images/cover.jpg" in names
        # Fast-path image copied byte-for-byte unchanged.
        assert zf.read("OEBPS/images/small_gray.jpg") == small_gray_bytes

        for jpg_name in (
            "OEBPS/images/cover.jpg",
            "OEBPS/images/photo.jpg",
            "OEBPS/images/diagram.jpg",
            "OEBPS/images/svg_wrapped.jpg",
        ):
            payload = zf.read(jpg_name)
            assert_jpeg_is_baseline_sof0(payload)
            assert_image_dimensions_within(payload, x4.width, x4.height)
            with Image.open(io.BytesIO(payload)) as img:
                assert img.mode == "L"

        # Chapter 3 single-image <svg> was unwrapped to <img> and href rewritten to .jpg.
        ch3_doc = etree.fromstring(zf.read("OEBPS/text/ch03.xhtml"), parser=_strict_parser())
        ch3_imgs = ch3_doc.xpath("//x:img", namespaces=_NS)
        assert len(ch3_imgs) == 1
        assert ch3_imgs[0].get("src") == "../images/svg_wrapped.jpg"
        assert ch3_imgs[0].get("alt") == "Chapter Three Diagram"

    # 2. indexed_png_auto (illustrated_novel preset): diagrams stay indexed PNG, photos become JPEG.
    out_auto = tmp_path / "auto.epub"
    rep_auto = process_epub(
        src,
        out_auto,
        resolve_processing_options(PresetId.ILLUSTRATED_NOVEL, DeviceId.X4_CLASSIC),
    )
    assert rep_auto.success is True
    assert_valid_epub_zip(out_auto.read_bytes(), require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out_auto.read_bytes())
    with zipfile.ZipFile(out_auto, "r") as zf:
        auto_names = set(zf.namelist())
        assert "OEBPS/images/photo.jpg" in auto_names
        assert "OEBPS/images/diagram.png" in auto_names
        assert "OEBPS/images/svg_wrapped.png" in auto_names
        with Image.open(io.BytesIO(zf.read("OEBPS/images/diagram.png"))) as d_out:
            assert d_out.format == "PNG"
            assert d_out.mode == "P"
            assert set(get_flattened_image_data(d_out.convert("L"))).issubset({0, 85, 170, 255})
        assert_jpeg_is_baseline_sof0(zf.read("OEBPS/images/photo.jpg"))

    # 3. dithered_4level: ALL images become lossless 4-level indexed PNG (never JPEG).
    out_dither = tmp_path / "dither.epub"
    rep_dither = process_epub(
        src,
        out_dither,
        ProcessingOptions(images=ImageOptions(mode=ImageMode.DITHERED_4LEVEL)),
    )
    assert rep_dither.success is True
    assert_valid_epub_zip(out_dither.read_bytes(), require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out_dither.read_bytes())
    with zipfile.ZipFile(out_dither, "r") as zf:
        dither_names = [n for n in zf.namelist() if n.startswith("OEBPS/images/")]
        assert dither_names
        assert all(n.endswith(".png") for n in dither_names)
        for img_name in dither_names:
            with Image.open(io.BytesIO(zf.read(img_name))) as p_img:
                assert p_img.format == "PNG"
                assert p_img.mode == "P"
                assert set(get_flattened_image_data(p_img.convert("L"))).issubset({0, 85, 170, 255})

    # 4. color_jpeg on X3: RGB baseline JPEG within 528x792 bounds.
    out_color = tmp_path / "color_x3.epub"
    x3 = get_device_profile(DeviceId.X3)
    rep_color = process_epub(
        src,
        out_color,
        ProcessingOptions(
            device=DeviceId.X3,
            images=ImageOptions(mode=ImageMode.COLOR_JPEG, skip_small_baseline_jpeg=False),
        ),
    )
    assert rep_color.success is True
    assert_valid_epub_zip(out_color.read_bytes(), require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out_color.read_bytes())
    with zipfile.ZipFile(out_color, "r") as zf:
        photo_rgb = zf.read("OEBPS/images/photo.jpg")
        assert_jpeg_is_baseline_sof0(photo_rgb)
        assert_image_dimensions_within(photo_rgb, x3.width, x3.height)
        with Image.open(io.BytesIO(photo_rgb)) as rgb_img:
            assert rgb_img.mode == "RGB"


def test_pipeline_strip_all_retains_cover_and_generates_missing_cover_epub2_epub3(
    tmp_path: Path,
) -> None:
    # 1. Stock Text-Only (strip_all): strips all interior images, preserves meaningful alt text,
    #    retains and optimizes the cover image.
    raw_epub, _ = _build_rich_images_epub()
    src = tmp_path / "stock_src.epub"
    out_stock = tmp_path / "stock_out.epub"
    src.write_bytes(raw_epub)

    rep_stock = process_epub(
        src,
        out_stock,
        resolve_processing_options(PresetId.TEXT_ONLY, DeviceId.X4_CLASSIC),
    )
    assert rep_stock.success is True
    assert rep_stock.stats.images_stripped == 5
    assert rep_stock.stats.images_converted == 1
    assert rep_stock.stats.cover_generated is False

    stock_bytes = out_stock.read_bytes()
    assert_valid_epub_zip(stock_bytes, require_stored_media=True)
    stock_opf = assert_opf_manifest_and_spine_valid(stock_bytes)
    assert_valid_xhtml_documents(stock_bytes)
    assert_toc_targets_resolve(stock_bytes)
    assert stock_opf.cover_href == "OEBPS/images/cover.jpg"

    with zipfile.ZipFile(out_stock, "r") as zf:
        img_entries = [n for n in zf.namelist() if n.startswith("OEBPS/images/")]
        assert img_entries == ["OEBPS/images/cover.jpg"]
        assert_jpeg_is_baseline_sof0(zf.read("OEBPS/images/cover.jpg"))

        ch1_doc = etree.fromstring(zf.read("OEBPS/text/ch01.xhtml"), parser=_strict_parser())
        assert not ch1_doc.xpath("//x:img", namespaces=_NS)
        captions = ch1_doc.xpath(f"//x:em[@class='{IMG_ALT_CAPTION_CLASS}']", namespaces=_NS)
        assert [c.text for c in captions] == ["Sunset over the Alps", "Small baseline image"]

        ch2_doc = etree.fromstring(zf.read("OEBPS/text/ch02.xhtml"), parser=_strict_parser())
        assert not ch2_doc.xpath("//x:img", namespaces=_NS)
        assert not ch2_doc.xpath(f"//x:em[@class='{IMG_ALT_CAPTION_CLASS}']", namespaces=_NS)

        ch3_doc = etree.fromstring(zf.read("OEBPS/text/ch03.xhtml"), parser=_strict_parser())
        assert not ch3_doc.xpath("//x:img", namespaces=_NS)
        assert not [
            el for el in ch3_doc.iter() if isinstance(el.tag, str) and el.tag.endswith("}svg")
        ]

    # 2. Missing cover generation + dual EPUB 2 & EPUB 3 OPF registration.
    no_cover_spec = EpubSpec(
        version="2.0",
        title="No Cover Chronicle",
        author="Marco Rossi",
        language="it",
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Capitolo 1",
                body_xhtml="<h1>Capitolo 1</h1><p>Solo testo senza copertina.</p>",
            ),
        ),
        include_ncx=True,
        include_nav=False,
    )
    nc_src = tmp_path / "nocover.epub"
    nc_out = tmp_path / "nocover_out.epub"
    nc_src.write_bytes(build_epub_bytes(no_cover_spec))

    rep_nc = process_epub(nc_src, nc_out, ProcessingOptions())
    assert rep_nc.success is True
    assert rep_nc.stats.cover_generated is True
    assert rep_nc.stats.cover_registered is True
    assert rep_nc.stats.zip_stored_media_count == 1

    nc_bytes = nc_out.read_bytes()
    assert_valid_epub_zip(nc_bytes, require_stored_media=True)
    nc_opf = assert_opf_manifest_and_spine_valid(nc_bytes)
    assert_valid_xhtml_documents(nc_bytes)
    assert_toc_targets_resolve(nc_bytes)
    assert nc_opf.cover_href == "OEBPS/images/cover.jpg"

    with zipfile.ZipFile(nc_out, "r") as zf:
        cover_bytes = zf.read("OEBPS/images/cover.jpg")
        assert_jpeg_is_baseline_sof0(cover_bytes)
        assert_image_dimensions_within(cover_bytes, 480, 800)

        opf_root = etree.fromstring(zf.read("OEBPS/content.opf"), parser=_strict_parser())
        meta_covers = opf_root.xpath("//opf:metadata/opf:meta[@name='cover']", namespaces=_NS)
        assert len(meta_covers) == 1
        assert meta_covers[0].get("content") == "cover-image"

        cover_items = opf_root.xpath("//opf:manifest/opf:item[@id='cover-image']", namespaces=_NS)
        assert len(cover_items) == 1
        assert "cover-image" in (cover_items[0].get("properties") or "").split()


def test_pipeline_prunes_post_css_orphan_images_and_reconciles_stats(tmp_path: Path) -> None:
    cover_png = _make_gradient_png(500, 750)
    css_bg_png = _make_gradient_png(300, 200)
    small_style_bg_jpg = _make_small_gray_baseline_jpeg(200, 150)
    inline_bg_png = _make_diagram_png(220, 160)
    dual_img_png = _make_diagram_png(260, 180)
    pre_orphan_png = _make_diagram_png(120, 120)

    css_text = (
        b".banner { background: url('../images/css_bg.png') no-repeat; margin-top: 0.5em; }\n"
        b".dual { background-image: url('../images/dual_img.png'); }\n"
    )

    ch1 = ChapterSpec(
        href="text/ch01.xhtml",
        title="Chapter 1",
        extra_head=(
            '<link rel="stylesheet" type="text/css" href="../styles/main.css"/>'
            '<style type="text/css">'
            ".panel { background-image: url('../images/style_bg.jpg'); }"
            "</style>"
        ),
        body_xhtml=(
            "<h1>Chapter 1</h1>"
            '<div class="banner">Banner text</div>'
            '<div class="panel">Panel text</div>'
            "<div style=\"background-image: url('../images/inline_bg.png');\">Inline bg</div>"
            '<div class="dual"><img src="../images/dual_img.png" alt="Kept Figure"/></div>'
        ),
    )

    spec = EpubSpec(
        version="3.0",
        title="Post-CSS Orphan Regression",
        author="Giulia Bianchi",
        language="en",
        chapters=(ch1,),
        stylesheets=(AssetSpec(href="styles/main.css", data=css_text, media_type="text/css"),),
        assets=(
            AssetSpec(
                href="images/cover.png",
                data=cover_png,
                media_type="image/png",
                id="cover-img",
                properties="cover-image",
            ),
            AssetSpec(href="images/css_bg.png", data=css_bg_png, media_type="image/png"),
            AssetSpec(
                href="images/style_bg.jpg",
                data=small_style_bg_jpg,
                media_type="image/jpeg",
            ),
            AssetSpec(href="images/inline_bg.png", data=inline_bg_png, media_type="image/png"),
            AssetSpec(href="images/dual_img.png", data=dual_img_png, media_type="image/png"),
            AssetSpec(href="images/pre_orphan.png", data=pre_orphan_png, media_type="image/png"),
        ),
        cover_asset_id="cover-img",
    )

    src = tmp_path / "post_css_orphans.epub"
    src.write_bytes(build_epub_bytes(spec))

    # 1. Default options: background/background-image stripped in Step 9 -> all 3 CSS-only images
    #    plus the pre-existing orphan are removed from ZIP & OPF; cover + dual <img> survive;
    #    converted/skipped counters are reconciled (no double counting).
    out_default = tmp_path / "default_out.epub"
    rep = process_epub(src, out_default, ProcessingOptions())
    assert rep.success is True
    assert rep.stats.orphan_images_removed == 4
    assert rep.stats.images_converted == 2  # cover + dual_img only
    assert rep.stats.images_skipped == 0

    out_bytes = out_default.read_bytes()
    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    opf = assert_opf_manifest_and_spine_valid(out_bytes)
    assert_valid_xhtml_documents(out_bytes)
    assert_toc_targets_resolve(out_bytes)

    with zipfile.ZipFile(out_default, "r") as zf:
        img_names = sorted(n for n in zf.namelist() if n.startswith("OEBPS/images/"))
        assert img_names == ["OEBPS/images/cover.jpg", "OEBPS/images/dual_img.jpg"]
    manifest_imgs = sorted(p for p in opf.manifest_hrefs.values() if p.startswith("OEBPS/images/"))
    assert manifest_imgs == ["OEBPS/images/cover.jpg", "OEBPS/images/dual_img.jpg"]

    # 2. When small-screen CSS sanitization is disabled, background URLs stay referenced -> kept.
    out_keep_css = tmp_path / "keep_css_out.epub"
    rep_keep_css = process_epub(
        src,
        out_keep_css,
        ProcessingOptions(css=CssOptions(sanitize_for_small_screen=False)),
    )
    assert rep_keep_css.success is True
    assert rep_keep_css.stats.orphan_images_removed == 1  # only pre_orphan.png
    with zipfile.ZipFile(out_keep_css, "r") as zf:
        kept_imgs = {n for n in zf.namelist() if n.startswith("OEBPS/images/")}
        assert kept_imgs == {
            "OEBPS/images/cover.jpg",
            "OEBPS/images/css_bg.jpg",
            "OEBPS/images/dual_img.jpg",
            "OEBPS/images/inline_bg.jpg",
            "OEBPS/images/style_bg.jpg",
        }

    # 3. When remove_orphan_images=False, neither pre-CSS nor post-CSS orphans are pruned.
    out_no_prune = tmp_path / "no_prune_out.epub"
    rep_no_prune = process_epub(
        src,
        out_no_prune,
        ProcessingOptions(images=ImageOptions(remove_orphan_images=False)),
    )
    assert rep_no_prune.success is True
    assert rep_no_prune.stats.orphan_images_removed == 0
    with zipfile.ZipFile(out_no_prune, "r") as zf:
        all_imgs = {n for n in zf.namelist() if n.startswith("OEBPS/images/")}
        assert len(all_imgs) == 6


def test_pipeline_repackaging_excludes_extra_manifest_junk_and_preserves_valid_files(
    tmp_path: Path,
) -> None:
    cover_png = _make_gradient_png(480, 720)
    inline_unmanifested_jpg = _make_small_gray_baseline_jpeg(220, 160)

    spec = EpubSpec(
        version="3.0",
        title="Extra Manifest Junk Test",
        author="Luca Neri",
        language="en",
        chapters=(
            ChapterSpec(
                href="text/ch01.xhtml",
                title="Chapter 1",
                extra_head='<link rel="stylesheet" type="text/css" href="../styles/main.css"/>',
                body_xhtml=(
                    "<h1>Chapter 1</h1>"
                    "<p>Clean body content.</p>"
                    '<p><img src="../images/referenced_extra.jpg" alt="Referenced"/></p>'
                ),
            ),
        ),
        stylesheets=(
            AssetSpec(
                href="styles/main.css",
                data=b"p { margin-top: 0.5em; }\n",
                media_type="text/css",
            ),
        ),
        assets=(
            AssetSpec(
                href="images/cover.png",
                data=cover_png,
                media_type="image/png",
                id="cover-img",
                properties="cover-image",
            ),
            # Referenced in XHTML <img> even though absent from OPF manifest: must survive.
            AssetSpec(
                href="images/referenced_extra.jpg",
                data=inline_unmanifested_jpg,
                media_type="image/jpeg",
                in_manifest=False,
            ),
        ),
        cover_asset_id="cover-img",
        raw_entries=(
            RawEntrySpec("OEBPS/styles/stray.css", b"body { color: red; }\n"),
            RawEntrySpec("OEBPS/notes_orphan.txt", b"stray backup notes"),
            RawEntrySpec("iTunesMetadata.plist", b"<plist><dict/></plist>"),
            RawEntrySpec("iTunesArtwork", b"\x89PNG\r\n\x1a\njunk"),
            RawEntrySpec("calibre_bookmarks.txt", b"bookmark=1"),
            RawEntrySpec("META-INF/calibre_bookmarks.txt", b"bookmark=2"),
            RawEntrySpec(
                "META-INF/com.apple.ibooks.display-options.xml",
                b'<?xml version="1.0" encoding="UTF-8"?>'
                b"<display_options><platform name='*'/></display_options>",
            ),
            RawEntrySpec(".DS_Store", b"macos-junk"),
        ),
    )

    src = tmp_path / "extra_junk.epub"
    out = tmp_path / "extra_junk_out.epub"
    src.write_bytes(build_epub_bytes(spec))

    rep = process_epub(src, out, ProcessingOptions())
    assert rep.success is True

    out_bytes = out.read_bytes()
    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out_bytes)
    assert_valid_xhtml_documents(out_bytes)
    assert_toc_targets_resolve(out_bytes)

    with zipfile.ZipFile(out, "r") as zf:
        names = set(zf.namelist())
        # All unreferenced extra-manifest orphans and reader/OS junk excluded.
        assert "OEBPS/styles/stray.css" not in names
        assert "OEBPS/notes_orphan.txt" not in names
        assert "iTunesMetadata.plist" not in names
        assert "iTunesArtwork" not in names
        assert "calibre_bookmarks.txt" not in names
        assert "META-INF/calibre_bookmarks.txt" not in names
        assert ".DS_Store" not in names

        # mimetype, legitimate META-INF files, OPF/manifest files, and referenced extra preserved.
        assert "mimetype" in names
        assert "META-INF/container.xml" in names
        assert "META-INF/com.apple.ibooks.display-options.xml" in names
        assert "OEBPS/content.opf" in names
        assert "OEBPS/styles/main.css" in names
        assert "OEBPS/text/ch01.xhtml" in names
        assert "OEBPS/images/cover.jpg" in names
        assert "OEBPS/images/referenced_extra.jpg" in names

    # Legitimate META-INF/encryption.xml is preserved when embedded fonts are kept.
    obf_src = tmp_path / "obf_fonts.epub"
    obf_out = tmp_path / "obf_fonts_out.epub"
    obf_src.write_bytes(build_font_obfuscation_epub())
    rep_obf = process_epub(
        obf_src,
        obf_out,
        ProcessingOptions(css=CssOptions(remove_embedded_fonts=False)),
    )
    assert rep_obf.success is True
    with zipfile.ZipFile(obf_out, "r") as zf:
        assert "META-INF/encryption.xml" in zf.namelist()
