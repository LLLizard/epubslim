"""Pure offline unit tests for epubslim.core.image_processor (zero disk I/O)."""

from __future__ import annotations

import io

import pytest
from PIL import Image, ImageDraw
from tests.testkit import (
    assert_image_dimensions_within,
    assert_jpeg_is_baseline_sof0,
    get_flattened_image_data,
    make_spread_jpeg_bytes,
)

from epubslim.core.contracts import CssOptions, DeviceId, ImageMode, ImageOptions
from epubslim.core.css_cleaner import (
    collect_document_usage,
    sanitize_inline_styles,
    sanitize_stylesheet,
)
from epubslim.core.image_processor import (
    IMG_ALT_CAPTION_CLASS,
    LIGHT_NOVEL_MIN_ASPECT_RATIO,
    classify_line_art,
    collect_css_image_refs,
    collect_document_asset_refs,
    collect_xhtml_image_refs,
    collect_xhtml_img_refs,
    find_orphan_image_paths,
    generate_cover_image,
    is_baseline_jpeg,
    process_image_bytes,
    process_inline_svgs,
    register_cover_in_opf,
    register_split_images_in_opf,
    rewrite_css_image_hrefs,
    rewrite_xhtml_image_hrefs,
    rewrite_xhtml_split_images,
    split_landscape_spread_bytes,
    strip_interior_images,
    update_opf_image_manifest,
)
from epubslim.core.metadata import OPF_NS, collect_opf_manifest_paths, find_cover_id, parse_opf
from epubslim.core.profiles import get_device_profile
from epubslim.core.toc_sync import parse_ncx_bytes
from epubslim.core.xhtml import XHTML_NS, parse_xhtml

pytestmark = pytest.mark.unit

_NS = {"x": XHTML_NS, "opf": OPF_NS}


def _make_photo_gradient_bytes(width: int, height: int, *, fmt: str = "PNG") -> bytes:
    """Create a smooth photographic-like gradient with >16 luminance levels."""
    img = Image.new("RGB", (width, height))
    pixels = img.load()
    assert pixels is not None
    for y in range(height):
        for x in range(width):
            r = int((x * 255) / max(1, width - 1))
            g = int((y * 255) / max(1, height - 1))
            b = int(((x + y) * 255) / max(1, width + height - 2))
            pixels[x, y] = (r, g, b)
    buf = io.BytesIO()
    if fmt == "JPEG":
        img.save(buf, format="JPEG", quality=90, progressive=False)
    else:
        img.save(buf, format="PNG")
    return buf.getvalue()


def _make_lineart_diagram_bytes(width: int = 320, height: int = 240) -> bytes:
    """Create crisp black-and-gray line-art diagram on white background (<= 4 levels)."""
    img = Image.new("L", (width, height), color=255)
    draw = ImageDraw.Draw(img)
    draw.rectangle((20, 20, width - 20, height - 20), outline=0, width=4)
    draw.rectangle((60, 60, 140, 120), fill=170, outline=0, width=3)
    draw.line((140, 90, 220, 90), fill=0, width=3)
    draw.rectangle((220, 60, 280, 120), fill=85, outline=0, width=3)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_grayscale_jpeg_alpha_composite_resize_no_upscale_and_sof0() -> None:
    x4 = get_device_profile(DeviceId.X4_CLASSIC)
    x3 = get_device_profile(DeviceId.X3)

    # 1. Oversized RGBA PNG with transparent corner -> flattened to white, resized to X4 bounds.
    rgba = Image.new("RGBA", (960, 1600), (0, 0, 0, 0))
    draw = ImageDraw.Draw(rgba)
    draw.rectangle((240, 400, 720, 1200), fill=(30, 80, 160, 255))
    buf = io.BytesIO()
    rgba.save(buf, format="PNG")

    res = process_image_bytes(buf.getvalue(), ImageOptions(mode=ImageMode.GRAYSCALE_JPEG), x4)
    assert res.skipped is False
    assert res.used_indexed_png is False
    assert res.extension == ".jpg"
    assert res.media_type == "image/jpeg"
    assert (res.width, res.height) == (480, 800)
    assert is_baseline_jpeg(res.data) is True
    assert_jpeg_is_baseline_sof0(res.data)
    assert_image_dimensions_within(res.data, x4.width, x4.height)

    with Image.open(io.BytesIO(res.data)) as out_img:
        assert out_img.mode == "L"
        # Transparent top-left pixel composited onto pure white (255).
        assert out_img.getpixel((2, 2)) >= 250

    # 2. Small image must NEVER be upscaled.
    small = Image.new("RGB", (120, 90), (100, 120, 140))
    sbuf = io.BytesIO()
    small.save(sbuf, format="PNG")
    res_small = process_image_bytes(
        sbuf.getvalue(), ImageOptions(mode=ImageMode.GRAYSCALE_JPEG), x3
    )
    assert (res_small.width, res_small.height) == (120, 90)
    assert_jpeg_is_baseline_sof0(res_small.data)

    # 3. Progressive JPEG input is converted to baseline SOF0 grayscale JPEG.
    prog_buf = io.BytesIO()
    Image.new("L", (400, 300), 120).save(prog_buf, format="JPEG", quality=85, progressive=True)
    assert is_baseline_jpeg(prog_buf.getvalue()) is False
    res_prog = process_image_bytes(
        prog_buf.getvalue(), ImageOptions(mode=ImageMode.GRAYSCALE_JPEG), x4
    )
    assert res_prog.skipped is False
    assert is_baseline_jpeg(res_prog.data) is True
    assert_jpeg_is_baseline_sof0(res_prog.data)


def test_small_baseline_jpeg_fast_path() -> None:
    profile = get_device_profile(DeviceId.X4_CLASSIC)

    # Already grayscale baseline JPEG within bounds and <= 40 KB -> copied verbatim.
    small_gray_buf = io.BytesIO()
    Image.new("L", (320, 400), 140).save(
        small_gray_buf, format="JPEG", quality=80, progressive=False
    )
    raw_gray = small_gray_buf.getvalue()
    assert len(raw_gray) < 40 * 1024

    res_skip = process_image_bytes(
        raw_gray,
        ImageOptions(mode=ImageMode.GRAYSCALE_JPEG, skip_small_baseline_jpeg=True),
        profile,
    )
    assert res_skip.skipped is True
    assert res_skip.data == raw_gray

    # Disabled fast-path forces re-encode.
    res_no_skip = process_image_bytes(
        raw_gray,
        ImageOptions(mode=ImageMode.GRAYSCALE_JPEG, skip_small_baseline_jpeg=False),
        profile,
    )
    assert res_no_skip.skipped is False
    assert_jpeg_is_baseline_sof0(res_no_skip.data)

    # Small RGB baseline JPEG MUST NOT be skipped under GRAYSCALE_JPEG (must convert to L).
    rgb_buf = io.BytesIO()
    Image.new("RGB", (200, 200), (200, 40, 40)).save(
        rgb_buf, format="JPEG", quality=80, progressive=False
    )
    raw_rgb = rgb_buf.getvalue()
    res_rgb_in_gray = process_image_bytes(
        raw_rgb,
        ImageOptions(mode=ImageMode.GRAYSCALE_JPEG, skip_small_baseline_jpeg=True),
        profile,
    )
    assert res_rgb_in_gray.skipped is False
    with Image.open(io.BytesIO(res_rgb_in_gray.data)) as img_l:
        assert img_l.mode == "L"

    # Under COLOR_JPEG, small RGB baseline JPEG within bounds IS skipped unchanged.
    res_rgb_in_color = process_image_bytes(
        raw_rgb,
        ImageOptions(mode=ImageMode.COLOR_JPEG, skip_small_baseline_jpeg=True),
        profile,
    )
    assert res_rgb_in_color.skipped is True
    assert res_rgb_in_color.data == raw_rgb

    # Small grayscale baseline JPEG with non-1 EXIF orientation MUST NOT be skipped.
    rot_img = Image.new("L", (200, 100), 150)
    exif = rot_img.getexif()
    exif[274] = 6  # 90-degree clockwise rotation
    rot_buf = io.BytesIO()
    rot_img.save(rot_buf, format="JPEG", quality=80, progressive=False, exif=exif)
    res_rot = process_image_bytes(
        rot_buf.getvalue(),
        ImageOptions(mode=ImageMode.GRAYSCALE_JPEG, skip_small_baseline_jpeg=True),
        profile,
    )
    assert res_rot.skipped is False
    assert (res_rot.width, res_rot.height) == (100, 200)


def test_indexed_png_auto_classifies_lineart_vs_photo() -> None:
    profile = get_device_profile(DeviceId.X4_CLASSIC)
    opts = ImageOptions(mode=ImageMode.INDEXED_PNG_AUTO, skip_small_baseline_jpeg=False)

    # Line-art diagram -> classified True -> lossless 4-level indexed PNG.
    diagram_bytes = _make_lineart_diagram_bytes()
    with Image.open(io.BytesIO(diagram_bytes)) as d_img:
        assert classify_line_art(d_img) is True

    res_diag = process_image_bytes(diagram_bytes, opts, profile)
    assert res_diag.used_indexed_png is True
    assert res_diag.extension == ".png"
    assert res_diag.media_type == "image/png"
    with Image.open(io.BytesIO(res_diag.data)) as out_diag:
        assert out_diag.format == "PNG"
        assert out_diag.mode == "P"
        unique_l = set(get_flattened_image_data(out_diag.convert("L")))
        assert unique_l.issubset(set(profile.gray_levels))

    # Smooth photographic gradient -> classified False -> continuous 8-bit grayscale baseline JPEG.
    photo_bytes = _make_photo_gradient_bytes(320, 240, fmt="PNG")
    with Image.open(io.BytesIO(photo_bytes)) as p_img:
        assert classify_line_art(p_img.convert("L")) is False

    res_photo = process_image_bytes(photo_bytes, opts, profile)
    assert res_photo.used_indexed_png is False
    assert res_photo.extension == ".jpg"
    assert res_photo.media_type == "image/jpeg"
    assert_jpeg_is_baseline_sof0(res_photo.data)
    with Image.open(io.BytesIO(res_photo.data)) as out_photo:
        assert out_photo.mode == "L"


def test_dithered_4level_outputs_lossless_indexed_png_only() -> None:
    profile = get_device_profile(DeviceId.X4_CLASSIC)
    photo_bytes = _make_photo_gradient_bytes(400, 300, fmt="JPEG")

    res = process_image_bytes(
        photo_bytes,
        ImageOptions(mode=ImageMode.DITHERED_4LEVEL),
        profile,
    )
    assert res.skipped is False
    assert res.used_indexed_png is True
    assert res.extension == ".png"
    assert res.media_type == "image/png"
    assert res.data.startswith(b"\x89PNG\r\n\x1a\n")

    with Image.open(io.BytesIO(res.data)) as out_img:
        assert out_img.format == "PNG"
        assert out_img.mode == "P"
        gray_values = set(get_flattened_image_data(out_img.convert("L")))
        assert gray_values.issubset({0, 85, 170, 255})
        assert len(gray_values) == 4


def test_color_jpeg_preserves_rgb_baseline_and_bounds() -> None:
    x3 = get_device_profile(DeviceId.X3)
    raw = _make_photo_gradient_bytes(900, 1200, fmt="PNG")

    res = process_image_bytes(
        raw,
        ImageOptions(mode=ImageMode.COLOR_JPEG, jpeg_quality=82),
        x3,
    )
    assert res.skipped is False
    assert res.extension == ".jpg"
    assert res.media_type == "image/jpeg"
    assert_jpeg_is_baseline_sof0(res.data)
    assert_image_dimensions_within(res.data, x3.width, x3.height)
    with Image.open(io.BytesIO(res.data)) as out_img:
        assert out_img.mode == "RGB"


def test_inline_svg_unwrap_empty_removal_and_complex_warning() -> None:
    many_paths = "".join(f'<path d="M{i} 0 L{i + 1} 10"/>' for i in range(25))
    doc = parse_xhtml(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:xlink="http://www.w3.org/1999/xlink">'
        "<head><title>SVG</title></head>"
        "<body>"
        '<svg id="wrap1" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        "<title>Chapter Map</title>"
        '<image width="100" height="100" xlink:href="../images/map.png"/>'
        "</svg>"
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><defs/></svg>'
        '<svg id="simple-vec" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20">'
        '<circle cx="10" cy="10" r="8"/></svg>'
        f'<svg id="complex-vec" xmlns="http://www.w3.org/2000/svg">{many_paths}</svg>'
        "</body></html>"
    )

    res = process_inline_svgs(doc, rasterize_inline_svg=True)
    assert res.unwrapped_count == 1
    assert res.empty_removed == 1
    assert res.complex_svg_count == 1
    assert res.svgs_processed == 3

    imgs = doc.xpath("//x:img", namespaces=_NS)
    assert len(imgs) == 1
    assert imgs[0].get("id") == "wrap1"
    assert imgs[0].get("src") == "../images/map.png"
    assert imgs[0].get("alt") == "Chapter Map"

    # Empty SVG removed; simple and complex vector SVGs preserved (complex counted for warning).
    remaining_svgs = [
        el for el in doc.iter() if isinstance(el.tag, str) and el.tag.endswith("}svg")
    ]
    assert {el.get("id") for el in remaining_svgs} == {"simple-vec", "complex-vec"}


def test_strip_interior_images_preserves_cover_and_meaningful_alt() -> None:
    doc = parse_xhtml(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>Strip</title></head>"
        "<body>"
        '<div class="cover"><img src="../images/cover.jpg" alt="Book Cover"/></div>'
        '<figure><img src="../images/map.png" alt="Map of Northern Valley"/></figure>'
        '<p><img src="../images/ornament.png" alt="img01.png"/></p>'
        '<p id="keep-anchor"><img src="../images/empty.png" alt=""/></p>'
        '<p>Before <img src="../images/inline.jpg" alt="image"/> after.</p>'
        '<svg xmlns="http://www.w3.org/2000/svg"><title>Diagram of Orbit</title>'
        '<circle cx="5" cy="5" r="4"/></svg>'
        "</body></html>"
    )

    res = strip_interior_images(
        doc,
        "OEBPS/text/ch01.xhtml",
        cover_arc_path="OEBPS/images/cover.jpg",
        referenced_ids={"keep-anchor"},
    )
    assert res.elements_stripped == 5
    assert res.captions_preserved == 2
    assert res.containers_removed >= 1

    # Cover image survives untouched.
    imgs = doc.xpath("//x:img", namespaces=_NS)
    assert len(imgs) == 1
    assert imgs[0].get("src") == "../images/cover.jpg"

    # Meaningful alt texts preserved as subtle italic captions.
    captions = doc.xpath(f"//x:em[@class='{IMG_ALT_CAPTION_CLASS}']", namespaces=_NS)
    assert [c.text for c in captions] == ["Map of Northern Valley", "Diagram of Orbit"]

    # Tail preserved, referenced <p id="keep-anchor"> kept, unreferenced empty <p> dropped.
    assert doc.xpath("//x:p[@id='keep-anchor']", namespaces=_NS)
    full_text = " ".join("".join(doc.itertext()).split())
    assert "Before after." in full_text


def test_collect_and_rewrite_image_refs_xhtml_css_opf() -> None:
    doc = parse_xhtml(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>Refs</title>"
        '<style type="text/css">.bg{background:url("../images/bg%201.png")}</style></head>'
        "<body>"
        '<p><img src="../images/fig%20one.png" alt="Fig 1"/></p>'
        "<div style=\"background-image:url('../images/fig%20one.png')\">x</div>"
        "</body></html>"
    )
    css = ".banner { background: url('../images/banner.webp'); }\n"

    x_refs = collect_xhtml_image_refs(doc, "OEBPS/text/ch01.xhtml")
    c_refs = collect_css_image_refs(css, "OEBPS/styles/main.css")
    assert x_refs == {"OEBPS/images/bg 1.png", "OEBPS/images/fig one.png"}
    assert c_refs == {"OEBPS/images/banner.webp"}

    remap = {
        "OEBPS/images/fig one.png": "OEBPS/images/fig one.jpg",
        "OEBPS/images/bg 1.png": "OEBPS/images/bg 1.jpg",
        "OEBPS/images/banner.webp": "OEBPS/images/banner.jpg",
    }
    assert rewrite_xhtml_image_hrefs(doc, "OEBPS/text/ch01.xhtml", remap) == 3
    assert doc.xpath("//x:img/@src", namespaces=_NS) == ["../images/fig%20one.jpg"]
    updated_css, css_count = rewrite_css_image_hrefs(css, "OEBPS/styles/main.css", remap)
    assert css_count == 1
    assert "url('../images/banner.jpg')" in updated_css

    opf_root = parse_opf(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        b'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title></metadata>'
        b"<manifest>"
        b'<item id="i1" href="images/fig%20one.png" media-type="image/png"/>'
        b'<item id="orphan" href="images/unused.png" media-type="image/png"/>'
        b"</manifest><spine/></package>"
    )
    changes = update_opf_image_manifest(
        opf_root,
        "OEBPS/content.opf",
        {"OEBPS/images/fig one.png": ("OEBPS/images/fig one.jpg", "image/jpeg")},
        {"OEBPS/images/unused.png"},
    )
    assert changes == 2
    items = opf_root.xpath("//opf:manifest/opf:item", namespaces=_NS)
    assert len(items) == 1
    assert items[0].get("href") == "images/fig%20one.jpg"
    assert items[0].get("media-type") == "image/jpeg"


def test_generate_cover_image_and_dual_opf_registration() -> None:
    profile = get_device_profile(DeviceId.X4_CLASSIC)

    cover1 = generate_cover_image(
        "I Promessi Sposi — Edizione Illustrata",
        "Alessandro Manzoni",
        profile,
        jpeg_quality=80,
    )
    cover2 = generate_cover_image(
        "I Promessi Sposi — Edizione Illustrata",
        "Alessandro Manzoni",
        profile,
        jpeg_quality=80,
    )
    assert cover1 == cover2
    assert_jpeg_is_baseline_sof0(cover1)
    assert_image_dimensions_within(cover1, profile.width, profile.height)
    with Image.open(io.BytesIO(cover1)) as img:
        assert img.mode == "L"
        assert img.size == (profile.width, profile.height)
        # Ensure cover is not blank (border + rendered FreeType typography produce dark pixels).
        lo, hi = img.getextrema()
        assert isinstance(lo, int) and isinstance(hi, int)
        assert lo < 60 and hi > 230

    # Multilingual CJK / RTL titles must render without raising UnicodeEncodeError.
    cover_cjk = generate_cover_image("吾輩は猫である / مرحبا", "夏目漱石", profile)
    assert_jpeg_is_baseline_sof0(cover_cjk)

    # Register cover in both EPUB 2 (<meta name="cover">) and EPUB 3 (properties="cover-image").
    opf_root = parse_opf(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
        b'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Book</dc:title></metadata>'
        b"<manifest>"
        b'<item id="ch1" href="text/ch01.xhtml" media-type="application/xhtml+xml"/>'
        b"</manifest>"
        b'<spine><itemref idref="ch1"/></spine></package>'
    )
    reg = register_cover_in_opf(opf_root, "images/cover.jpg", media_type="image/jpeg")
    assert reg.registered is True
    assert reg.cover_id == "cover-image"
    assert find_cover_id(opf_root) == "cover-image"

    meta_covers = opf_root.xpath("//opf:metadata/opf:meta[@name='cover']", namespaces=_NS)
    assert len(meta_covers) == 1
    assert meta_covers[0].get("content") == "cover-image"

    item_covers = opf_root.xpath("//opf:manifest/opf:item[@id='cover-image']", namespaces=_NS)
    assert len(item_covers) == 1
    assert item_covers[0].get("href") == "images/cover.jpg"
    assert item_covers[0].get("media-type") == "image/jpeg"
    assert "cover-image" in (item_covers[0].get("properties") or "").split()


def _mean_luma(img_bytes: bytes) -> float:
    with Image.open(io.BytesIO(img_bytes)) as img:
        gray = img.convert("L")
        hist = gray.histogram()
        total = gray.width * gray.height
        return sum(val * count for val, count in enumerate(hist)) / max(1, total)


def test_split_landscape_spread_rtl_and_ltr_order() -> None:
    profile = get_device_profile(DeviceId.X4_CLASSIC)
    spread = make_spread_jpeg_bytes(1200, 800)

    # RTL order (light_novel_rotate_left=True): right dark half -> part1, left bright half -> part2.
    rtl_opts = ImageOptions(
        mode=ImageMode.GRAYSCALE_JPEG,
        light_novel_mode=True,
        light_novel_rotate_left=True,
        contrast_boost=False,
    )
    rtl_res = split_landscape_spread_bytes(spread, rtl_opts, profile, is_cover=False)
    assert rtl_res is not None
    assert rtl_res.part1.extension == ".jpg"
    assert rtl_res.part2.extension == ".jpg"
    assert_jpeg_is_baseline_sof0(rtl_res.part1.data)
    assert_jpeg_is_baseline_sof0(rtl_res.part2.data)
    assert_image_dimensions_within(rtl_res.part1.data, profile.width, profile.height)
    assert_image_dimensions_within(rtl_res.part2.data, profile.width, profile.height)
    assert rtl_res.part1.height > rtl_res.part1.width
    assert rtl_res.part2.height > rtl_res.part2.width
    assert _mean_luma(rtl_res.part1.data) < 95.0
    assert _mean_luma(rtl_res.part2.data) > 175.0

    # LTR order (rotate_left=False): left bright half -> part1, right dark half -> part2.
    ltr_opts = ImageOptions(
        mode=ImageMode.GRAYSCALE_JPEG,
        light_novel_mode=True,
        light_novel_rotate_left=False,
        contrast_boost=False,
    )
    ltr_res = split_landscape_spread_bytes(spread, ltr_opts, profile, is_cover=False)
    assert ltr_res is not None
    assert _mean_luma(ltr_res.part1.data) > 175.0
    assert _mean_luma(ltr_res.part2.data) < 95.0

    # Exact aspect ratio boundary: 1.24 does not split, 1.25 does split.
    assert LIGHT_NOVEL_MIN_ASPECT_RATIO == 1.25
    below_thresh = make_spread_jpeg_bytes(124, 100)
    at_thresh = make_spread_jpeg_bytes(125, 100)
    assert split_landscape_spread_bytes(below_thresh, rtl_opts, profile) is None
    assert split_landscape_spread_bytes(at_thresh, rtl_opts, profile) is not None


def test_split_landscape_spread_skips_cover_and_portrait() -> None:
    profile = get_device_profile(DeviceId.X4_CLASSIC)
    spread = make_spread_jpeg_bytes(1200, 800)
    portrait = _make_photo_gradient_bytes(480, 760, fmt="JPEG")
    ln_opts = ImageOptions(light_novel_mode=True)

    assert split_landscape_spread_bytes(spread, ln_opts, profile, is_cover=True) is None
    assert split_landscape_spread_bytes(portrait, ln_opts, profile, is_cover=False) is None
    assert (
        split_landscape_spread_bytes(spread, ImageOptions(light_novel_mode=False), profile) is None
    )
    assert (
        split_landscape_spread_bytes(
            spread,
            ImageOptions(mode=ImageMode.STRIP_ALL, light_novel_mode=True),
            profile,
        )
        is None
    )


def test_rewrite_xhtml_split_images_and_opf_manifest() -> None:
    doc = parse_xhtml(
        b'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>LN</title></head>'
        b'<body><p><img id="fig-spread" class="illus" width="1200" height="800" '
        b'src="../images/spread.jpg" alt="Double Page"/> after</p></body></html>'
    )
    img_refs = collect_xhtml_img_refs(doc, "OEBPS/text/ch01.xhtml")
    assert img_refs == {"OEBPS/images/spread.jpg"}

    rewritten = rewrite_xhtml_split_images(
        doc,
        "OEBPS/text/ch01.xhtml",
        {
            "OEBPS/images/spread.jpg": (
                "OEBPS/images/spread_part1.jpg",
                "OEBPS/images/spread_part2.jpg",
            )
        },
    )
    assert rewritten == 1

    imgs = doc.xpath("//x:img", namespaces=_NS)
    assert len(imgs) == 2
    assert imgs[0].get("src") == "../images/spread_part1.jpg"
    assert imgs[1].get("src") == "../images/spread_part2.jpg"
    assert imgs[0].get("id") == "fig-spread"
    assert imgs[1].get("id") is None
    assert imgs[0].get("alt") == "Double Page"
    assert imgs[1].get("alt") == "Double Page"
    assert imgs[0].get("class") == "illus"
    assert imgs[1].get("class") == "illus"
    assert imgs[0].get("width") is None and imgs[0].get("height") is None
    assert imgs[1].get("width") is None and imgs[1].get("height") is None
    assert imgs[0].tail is None
    assert imgs[1].tail == " after"

    opf_root = parse_opf(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        b'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>LN</dc:title></metadata>'
        b"<manifest>"
        b'<item id="ch1" href="text/ch01.xhtml" media-type="application/xhtml+xml"/>'
        b'<item id="img-spread" href="images/spread.jpg" media-type="image/jpeg"/>'
        b"</manifest>"
        b'<spine><itemref idref="ch1"/></spine></package>'
    )
    changes = register_split_images_in_opf(
        opf_root,
        "OEBPS/content.opf",
        {
            "OEBPS/images/spread.jpg": (
                ("OEBPS/images/spread_part1.jpg", "image/jpeg"),
                ("OEBPS/images/spread_part2.jpg", "image/jpeg"),
            ),
            "OEBPS/images/unlisted.jpg": (
                ("OEBPS/images/unlisted_part1.png", "image/png"),
                ("OEBPS/images/unlisted_part2.png", "image/png"),
            ),
        },
    )
    assert changes == 2

    items = opf_root.xpath("//opf:manifest/opf:item", namespaces=_NS)
    ids = [item.get("id") for item in items]
    hrefs = [item.get("href") for item in items]
    assert len(ids) == len(set(ids))
    assert "images/spread.jpg" not in hrefs
    assert "images/spread_part1.jpg" in hrefs
    assert "images/spread_part2.jpg" in hrefs
    assert "images/unlisted_part1.png" in hrefs
    assert "images/unlisted_part2.png" in hrefs


def test_find_orphan_image_paths_post_css_and_comments() -> None:
    doc = parse_xhtml(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>Post-CSS Orphans</title>"
        '<style type="text/css">'
        ".hdr { background-image: url('../images/style_bg.jpg'); color: #222; }"
        "</style></head>"
        "<body>"
        '<div class="hero" style="background: url(../images/inline_bg.jpg) no-repeat;">Hi</div>'
        '<p class="dual"><img src="../images/dual.jpg" alt="Dual"/></p>'
        "</body></html>"
    )
    raw_css = (
        "/* .commented { background-image: url('../images/commented_bg.jpg'); } */\n"
        ".hero { background: url('../images/css_bg.jpg') center; margin-top: 1em; }\n"
        ".dual { background-image: url('../images/dual.jpg'); }\n"
    )
    candidates = [
        "OEBPS/images/cover.jpg",
        "OEBPS/images/dual.jpg",
        "OEBPS/images/css_bg.jpg",
        "OEBPS/images/style_bg.jpg",
        "OEBPS/images/inline_bg.jpg",
        "OEBPS/images/commented_bg.jpg",
    ]

    # Before CSS sanitization, only the commented-out CSS image is unreferenced.
    pre_orphans = find_orphan_image_paths(
        candidates,
        [("OEBPS/text/ch01.xhtml", doc)],
        [("OEBPS/styles/main.css", raw_css)],
        cover_arc_path="OEBPS/images/cover.jpg",
    )
    assert pre_orphans == ("OEBPS/images/commented_bg.jpg",)

    # After Step 9 CSS + inline style sanitization strips background/background-image,
    # all CSS-only images become orphans while cover and dual <img> image stay protected.
    usage = collect_document_usage([doc])
    css_res = sanitize_stylesheet(raw_css, CssOptions(), usage=usage)
    sanitize_inline_styles(doc, CssOptions(), usage=usage)

    post_orphans = find_orphan_image_paths(
        candidates,
        [("OEBPS/text/ch01.xhtml", doc)],
        [("OEBPS/styles/main.css", css_res.css_text)],
        cover_arc_path="OEBPS/images/cover.jpg",
    )
    assert post_orphans == (
        "OEBPS/images/commented_bg.jpg",
        "OEBPS/images/css_bg.jpg",
        "OEBPS/images/inline_bg.jpg",
        "OEBPS/images/style_bg.jpg",
    )


def test_collect_opf_manifest_paths_and_document_asset_refs() -> None:
    opf_root = parse_opf(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        b'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>M</dc:title></metadata>'
        b"<manifest>"
        b'<item id="ch1" href="text/ch%2001.xhtml#top" media-type="application/xhtml+xml"/>'
        b'<item id="css" href="styles/main.css" media-type="text/css"/>'
        b'<item id="ext" href="https://example.com/remote.css" media-type="text/css"/>'
        b'<item id="bad" href="../../etc/passwd" media-type="text/plain"/>'
        b"</manifest><spine><itemref idref='ch1'/></spine></package>"
    )
    manifest_paths = collect_opf_manifest_paths(opf_root, "OEBPS/content.opf")
    assert manifest_paths == frozenset(
        {
            "OEBPS/content.opf",
            "OEBPS/text/ch 01.xhtml",
            "OEBPS/styles/main.css",
        }
    )

    doc = parse_xhtml(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>Assets</title>"
        '<link rel="stylesheet" href="../styles/linked%20extra.css"/>'
        '<style>@import "../styles/imported.css"; /* url("../images/ignored.png") */</style>'
        "</head><body>"
        '<p><img src="../images/fig.jpg" alt="f"/><a href="ch02.xhtml#s1">Next</a>'
        '<a href="https://example.org/x">Ext</a><a href="../../../escape.txt">Bad</a></p>'
        "</body></html>"
    )
    css = (
        '@import "sub/reset.css";\n'
        "/* background: url('../images/commented.jpg'); */\n"
        ".bullet { list-style-image: url('../images/dot.png'); }\n"
    )
    ncx_root = parse_ncx_bytes(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        b"<navMap><navPoint id='p1' playOrder='1'>"
        b"<navLabel><text>Ch 1</text></navLabel>"
        b"<content src='text/ch01.xhtml#h1'/>"
        b"</navPoint></navMap></ncx>"
    )
    refs = collect_document_asset_refs(
        [("OEBPS/text/ch01.xhtml", doc)],
        [("OEBPS/styles/main.css", css)],
        [("OEBPS/toc.ncx", ncx_root)],
    )
    assert refs == frozenset(
        {
            "OEBPS/styles/linked extra.css",
            "OEBPS/styles/imported.css",
            "OEBPS/styles/sub/reset.css",
            "OEBPS/images/fig.jpg",
            "OEBPS/images/dot.png",
            "OEBPS/text/ch01.xhtml",
            "OEBPS/text/ch02.xhtml",
        }
    )


def test_grayscale_resize_converts_before_thumbnail_without_quality_loss() -> None:
    profile = get_device_profile(DeviceId.X4_CLASSIC)

    # Oversized RGBA image with alpha border and colored center -> composited on white,
    # converted to 8-bit grayscale L, downscaled to exact 480x800 aspect, baseline SOF0.
    rgba = Image.new("RGBA", (1200, 1800), (0, 0, 0, 0))
    draw = ImageDraw.Draw(rgba)
    draw.rectangle((100, 150, 1100, 1650), fill=(40, 120, 200, 255))
    buf = io.BytesIO()
    rgba.save(buf, format="PNG")

    res = process_image_bytes(
        buf.getvalue(),
        ImageOptions(mode=ImageMode.GRAYSCALE_JPEG, contrast_boost=True),
        profile,
    )
    assert res.skipped is False
    assert (res.width, res.height) == (480, 720)
    assert_jpeg_is_baseline_sof0(res.data)
    assert_image_dimensions_within(res.data, profile.width, profile.height)
    with Image.open(io.BytesIO(res.data)) as out_img:
        assert out_img.mode == "L"
        assert out_img.getpixel((2, 2)) >= 250
        assert out_img.getpixel((240, 360)) < 180

    # EXIF orientation=6 (90 deg CW) must still be transposed accurately.
    exif = Image.Exif()
    exif[274] = 6
    rot_src = Image.new("RGB", (900, 300), (180, 180, 180))
    rot_buf = io.BytesIO()
    rot_src.save(rot_buf, format="JPEG", quality=90, exif=exif.tobytes())
    res_rot = process_image_bytes(
        rot_buf.getvalue(),
        ImageOptions(mode=ImageMode.GRAYSCALE_JPEG, skip_small_baseline_jpeg=False),
        profile,
    )
    # Transposed 300x900 downscaled to fit height 800 -> portrait (width < height).
    assert res_rot.height == 800
    assert res_rot.width < res_rot.height
    assert_jpeg_is_baseline_sof0(res_rot.data)

    # Small grayscale PNG (no upscale, orientation=1 fast-path without exif_transpose copy).
    small_l = Image.new("L", (200, 150), 110)
    small_buf = io.BytesIO()
    small_l.save(small_buf, format="PNG")
    res_small = process_image_bytes(
        small_buf.getvalue(),
        ImageOptions(mode=ImageMode.GRAYSCALE_JPEG),
        profile,
    )
    assert (res_small.width, res_small.height) == (200, 150)
    assert_jpeg_is_baseline_sof0(res_small.data)


def test_get_flattened_image_data_supports_pillow_10_to_14() -> None:
    # Real Pillow image returns flattened luminance values on both Pillow 10-12 and 12.1+/14.
    img = Image.new("L", (2, 2))
    img.putdata([0, 85, 170, 255])
    assert list(get_flattened_image_data(img)) == [0, 85, 170, 255]

    # When Pillow 12.1+/14 exposes get_flattened_data(), it must be preferred over getdata().
    class _Pillow14StyleImage:
        def get_flattened_data(self) -> list[int]:
            return [0, 85, 170, 255]

        def getdata(self) -> list[int]:
            raise AssertionError("Deprecated getdata() must not be called when new API exists")

    assert list(get_flattened_image_data(_Pillow14StyleImage())) == [0, 85, 170, 255]

    # When running on Pillow 10-12.0 without get_flattened_data(), fallback to getdata().
    class _Pillow11StyleImage:
        def getdata(self) -> list[int]:
            return [10, 20]

    assert list(get_flattened_image_data(_Pillow11StyleImage())) == [10, 20]
