"""Pure in-memory e-ink image optimization, inline SVG handling, and cover generation.

Strictly pure domain logic: zero disk I/O, network, subprocess, stdout/stderr, or
forbidden OS/URL imports. Runs identically in local Python 3.12+ and Pyodide.
Never imports or invokes PIL.ImageMath.
"""

from __future__ import annotations

import io
import posixpath
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from lxml import etree
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from epubslim.core.contracts import DeviceProfile, ImageMode, ImageOptions
from epubslim.core.metadata import OPF_NS
from epubslim.core.xhtml import SVG_NS, XLINK_NS, XML_NS, local_name, xhtml_tag

RASTER_IMAGE_EXTS: Final[frozenset[str]] = frozenset(
    {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
)

IMAGE_ASSET_EXTS: Final[frozenset[str]] = RASTER_IMAGE_EXTS | frozenset({".svg"})

IMG_ALT_CAPTION_CLASS: Final[str] = "epubslim-img-alt"
LIGHT_NOVEL_MIN_ASPECT_RATIO: Final[float] = 1.25

MAX_SIMPLE_SVG_PRIMITIVES: Final[int] = 20
MAX_SIMPLE_SVG_BYTES: Final[int] = 8 * 1024

_EXIF_ORIENTATION_TAG: Final[int] = 274

_NON_BASELINE_SOF_MARKERS: Final[frozenset[int]] = frozenset(
    {0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)

_SVG_VECTOR_TAGS: Final[frozenset[str]] = frozenset(
    {
        "path",
        "circle",
        "ellipse",
        "rect",
        "line",
        "polyline",
        "polygon",
        "text",
        "tspan",
        "textpath",
        "use",
        "foreignobject",
    }
)

_GENERIC_ALT_WORDS: Final[frozenset[str]] = frozenset(
    {
        "image",
        "img",
        "figure",
        "fig",
        "illustration",
        "picture",
        "photo",
        "photograph",
        "graphic",
        "icon",
        "cover",
        "cover image",
        "book cover",
        "blank",
        "spacer",
        "divider",
        "separator",
        "ornament",
        "logo",
    }
)

_EMPTY_CONTAINER_TAGS: Final[frozenset[str]] = frozenset(
    {"p", "div", "figure", "span", "center", "section"}
)

_FILENAME_LIKE_ALT_RE: Final[re.Pattern[str]] = re.compile(
    r"^[A-Za-z0-9._/-]+\.(?:jpe?g|png|gif|webp|svg|bmp|tiff?)$", re.IGNORECASE
)
_GENERIC_NUMBERED_ALT_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:image|img|fig(?:ure)?|illus(?:tration)?|photo|pic(?:ture)?|page)\s*[-_#]?\s*\d+$",
    re.IGNORECASE,
)
_PERCENT_HEX_RE: Final[re.Pattern[str]] = re.compile(r"(?:%[0-9A-Fa-f]{2})+")
_CSS_COMMENT_RE: Final[re.Pattern[str]] = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_URL_RE: Final[re.Pattern[str]] = re.compile(
    r"""url\(\s*(?P<quote>['"]?)(?P<url>[^'")]+?)(?P=quote)\s*\)""",
    re.IGNORECASE,
)
_CSS_IMPORT_RE: Final[re.Pattern[str]] = re.compile(
    r"""@import\s+(?:url\(\s*)?(?P<quote>['"]?)(?P<url>[^'")\s;]+?)(?P=quote)\s*\)?""",
    re.IGNORECASE,
)
_EXTERNAL_SCHEME_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


@dataclass(frozen=True)
class ImageProcessResult:
    """Result of optimizing a single in-memory raster image."""

    data: bytes
    extension: str
    media_type: str
    width: int
    height: int
    skipped: bool = False
    used_indexed_png: bool = False


@dataclass(frozen=True)
class SplitSpreadResult:
    """Result of splitting a landscape double-page spread into two portrait halves."""

    part1: ImageProcessResult
    part2: ImageProcessResult


@dataclass
class InlineSvgResult:
    """Counters for inline <svg> processing on a single XHTML document."""

    svgs_processed: int = 0
    unwrapped_count: int = 0
    empty_removed: int = 0
    complex_svg_count: int = 0


@dataclass
class StripImagesResult:
    """Counters for stripping interior images on a single XHTML document."""

    elements_stripped: int = 0
    captions_preserved: int = 0
    containers_removed: int = 0


@dataclass(frozen=True)
class CoverRegistrationResult:
    """Result of registering a generated cover in OPF (EPUB 2 + EPUB 3)."""

    cover_id: str
    cover_href: str
    registered: bool


def _unquote_percent(value: str) -> str:
    if "%" not in value:
        return value

    def _decode(match: re.Match[str]) -> str:
        hex_str = match.group(0).replace("%", "")
        try:
            return bytes.fromhex(hex_str).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return match.group(0)

    return _PERCENT_HEX_RE.sub(_decode, value)


def _quote_href_path(path: str) -> str:
    return path.replace("%", "%25").replace(" ", "%20").replace("#", "%23").replace("?", "%3F")


def _resolve_relative_path(base_file_path: str, raw_href: str) -> str | None:
    cleaned = raw_href.strip()
    if not cleaned or cleaned.startswith("#"):
        return None
    if _EXTERNAL_SCHEME_RE.match(cleaned):
        return None

    path_part = cleaned.split("#", 1)[0].split("?", 1)[0].strip()
    if not path_part:
        return None
    unquoted = _unquote_percent(path_part)
    if unquoted.startswith("/") or "\x00" in unquoted or "\\" in unquoted:
        return None

    base_dir = posixpath.dirname(posixpath.normpath(base_file_path))
    joined = posixpath.join(base_dir, unquoted) if base_dir and base_dir != "." else unquoted
    normalized = posixpath.normpath(joined)
    if normalized in {"", "."} or normalized == ".." or normalized.startswith("../"):
        return None
    return normalized


def _make_relative_href(from_file_path: str, to_arc_path: str) -> str:
    from_dir = posixpath.dirname(posixpath.normpath(from_file_path))
    target = posixpath.normpath(to_arc_path)
    rel = posixpath.relpath(target, from_dir) if from_dir and from_dir != "." else target
    return _quote_href_path(rel)


def _remove_preserving_tail(el: etree._Element) -> None:
    parent = el.getparent()
    if parent is None:
        return
    if el.tail:
        prev = el.getprevious()
        if prev is not None:
            prev.tail = (prev.tail or "") + el.tail
        else:
            parent.text = (parent.text or "") + el.tail
    parent.remove(el)


def _replace_preserving_tail(old_el: etree._Element, new_el: etree._Element) -> None:
    parent = old_el.getparent()
    if parent is None:
        return
    new_el.tail = old_el.tail
    idx = parent.index(old_el)
    parent.remove(old_el)
    parent.insert(idx, new_el)


def is_baseline_jpeg(raw_bytes: bytes) -> bool:
    """Return True iff raw_bytes is a baseline (SOF0) JPEG without progressive SOF2 markers."""
    length = len(raw_bytes)
    if length < 4 or raw_bytes[:2] != b"\xff\xd8":
        return False

    pos = 2
    found_sof0 = False

    while pos < length:
        if raw_bytes[pos] != 0xFF:
            return False
        while pos < length and raw_bytes[pos] == 0xFF:
            pos += 1
        if pos >= length:
            break

        marker = raw_bytes[pos]
        pos += 1

        if marker in {0xD9, 0xDA}:  # EOI or SOS (compressed scan payload follows)
            break
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:  # standalone markers
            continue

        if marker == 0xC0:
            found_sof0 = True
        elif marker in _NON_BASELINE_SOF_MARKERS:
            return False

        if pos + 2 > length:
            return False
        seg_len = int.from_bytes(raw_bytes[pos : pos + 2], "big")
        if seg_len < 2 or pos + seg_len > length:
            return False
        pos += seg_len

    return found_sof0


def _effective_bounds(profile: DeviceProfile) -> tuple[int, int]:
    return (
        min(profile.width, profile.max_dimension),
        min(profile.height, profile.max_dimension),
    )


def _flatten_alpha_to_white(
    img: Image.Image,
    *,
    target_grayscale: bool = False,
) -> Image.Image:
    has_alpha = img.mode in {"RGBA", "LA", "PA", "RGBa", "La"} or (
        img.mode == "P" and "transparency" in img.info
    )
    target_mode = "L" if target_grayscale else "RGB"
    if has_alpha:
        rgba = img.convert("RGBA")
        white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(white_bg, rgba).convert(target_mode)
    if img.mode == target_mode:
        return img
    return img.convert(target_mode)


def _apply_contrast(gray: Image.Image, options: ImageOptions) -> Image.Image:
    if not options.contrast_boost:
        return gray
    enhanced = ImageOps.autocontrast(gray, cutoff=1)
    if options.contrast_factor != 1.0:
        enhanced = ImageEnhance.Contrast(enhanced).enhance(options.contrast_factor)
    return enhanced


def classify_line_art(gray_img: Image.Image) -> bool:
    """Classify whether an 8-bit grayscale image is line-art/diagram vs photographic content.

    Returns True when the image has <= 16 active quantized luminance levels (32-bin histogram)
    and sharp edge characteristics (or predominantly flat uniform regions with few levels).
    """
    gray = gray_img if gray_img.mode == "L" else gray_img.convert("L")
    total_pixels = gray.width * gray.height
    if total_pixels <= 0:
        return False

    hist = gray.histogram()
    min_bin_pixels = max(1, int(total_pixels * 0.002))
    active_bins = 0
    for bin_idx in range(32):
        start = bin_idx * 8
        if sum(hist[start : start + 8]) >= min_bin_pixels:
            active_bins += 1

    if active_bins > 16:
        return False

    if gray.width < 3 or gray.height < 3:
        return active_bins <= 8

    edges = gray.filter(ImageFilter.FIND_EDGES)
    ehist = edges.histogram()
    flat_pixels = sum(ehist[:4])
    soft_grad_pixels = sum(ehist[4:32])
    sharp_edge_pixels = sum(ehist[32:])

    if sharp_edge_pixels > 0 and sharp_edge_pixels >= soft_grad_pixels:
        return True
    return (flat_pixels / total_pixels) >= 0.85 and active_bins <= 8


def _encode_baseline_jpeg(img: Image.Image, *, quality: int) -> bytes:
    buf = io.BytesIO()
    img.save(
        buf,
        format="JPEG",
        quality=quality,
        progressive=False,
        optimize=True,
    )
    return buf.getvalue()


def _encode_indexed_png(
    gray_img: Image.Image,
    gray_levels: tuple[int, ...],
    *,
    dither: bool,
) -> bytes:
    levels = tuple(sorted(set(gray_levels)))
    if not levels:
        levels = (0, 85, 170, 255)
    num_levels = len(levels)

    exact_palette: list[int] = []
    for level in levels:
        exact_palette.extend((level, level, level))

    if not dither:
        lut: list[int] = []
        for value in range(256):
            best_idx = min(range(num_levels), key=lambda idx: abs(levels[idx] - value))
            lut.append(best_idx)
        indexed = gray_img.point(lut, mode="P")
        indexed.putpalette(exact_palette)
    else:
        padded_palette = list(exact_palette)
        pad_level = levels[0]
        while len(padded_palette) < 768:
            padded_palette.extend((pad_level, pad_level, pad_level))
        pal_img = Image.new("P", (1, 1))
        pal_img.putpalette(padded_palette)
        quantized = gray_img.convert("RGB").quantize(
            palette=pal_img,
            dither=Image.Dither.FLOYDSTEINBERG,
        )
        # Remap any indices >= num_levels (which share levels[0]) back to index 0
        # so the PNG PLTE chunk stays compact at exact len(levels) entries.
        remap_lut = [idx if idx < num_levels else 0 for idx in range(256)]
        indexed = quantized.point(remap_lut, mode="P")
        indexed.putpalette(exact_palette)

    buf = io.BytesIO()
    indexed.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _encode_processed_image(
    work: Image.Image,
    options: ImageOptions,
    profile: DeviceProfile,
    *,
    effective_mode: ImageMode,
) -> ImageProcessResult:
    max_w, max_h = _effective_bounds(profile)

    if effective_mode is ImageMode.COLOR_JPEG:
        rgb = work if work.mode == "RGB" else work.convert("RGB")
        if rgb.width > max_w or rgb.height > max_h:
            rgb.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
        out_w, out_h = rgb.size
        jpeg_bytes = _encode_baseline_jpeg(rgb, quality=options.jpeg_quality)
        return ImageProcessResult(
            data=jpeg_bytes,
            extension=".jpg",
            media_type="image/jpeg",
            width=out_w,
            height=out_h,
            skipped=False,
            used_indexed_png=False,
        )

    # Convert to single-channel 8-bit grayscale BEFORE LANCZOS downscaling (3x less work).
    gray = work if work.mode == "L" else work.convert("L")
    if gray.width > max_w or gray.height > max_h:
        gray.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    out_w, out_h = gray.size

    if effective_mode is ImageMode.DITHERED_4LEVEL:
        gray = _apply_contrast(gray, options)
        png_bytes = _encode_indexed_png(gray, profile.gray_levels, dither=True)
        return ImageProcessResult(
            data=png_bytes,
            extension=".png",
            media_type="image/png",
            width=out_w,
            height=out_h,
            skipped=False,
            used_indexed_png=True,
        )

    if effective_mode is ImageMode.INDEXED_PNG_AUTO:
        if classify_line_art(gray):
            gray = _apply_contrast(gray, options)
            png_bytes = _encode_indexed_png(gray, profile.gray_levels, dither=False)
            return ImageProcessResult(
                data=png_bytes,
                extension=".png",
                media_type="image/png",
                width=out_w,
                height=out_h,
                skipped=False,
                used_indexed_png=True,
            )
        gray = _apply_contrast(gray, options)
        jpeg_bytes = _encode_baseline_jpeg(gray, quality=options.jpeg_quality)
        return ImageProcessResult(
            data=jpeg_bytes,
            extension=".jpg",
            media_type="image/jpeg",
            width=out_w,
            height=out_h,
            skipped=False,
            used_indexed_png=False,
        )

    # Default: GRAYSCALE_JPEG (continuous 8-bit grayscale baseline JPEG, never dithered).
    gray = _apply_contrast(gray, options)
    jpeg_bytes = _encode_baseline_jpeg(gray, quality=options.jpeg_quality)
    return ImageProcessResult(
        data=jpeg_bytes,
        extension=".jpg",
        media_type="image/jpeg",
        width=out_w,
        height=out_h,
        skipped=False,
        used_indexed_png=False,
    )


def process_image_bytes(
    raw_bytes: bytes,
    options: ImageOptions,
    profile: DeviceProfile,
    *,
    is_cover: bool = False,
) -> ImageProcessResult:
    """Optimize a single raster image according to ImageMode and DeviceProfile bounds."""
    if not raw_bytes:
        raise ValueError("Image payload is empty")

    if options.mode is ImageMode.STRIP_ALL:
        if not is_cover:
            raise ValueError("Non-cover images are stripped in strip_all mode")
        effective_mode = ImageMode.GRAYSCALE_JPEG
    else:
        effective_mode = options.mode

    max_w, max_h = _effective_bounds(profile)

    with Image.open(io.BytesIO(raw_bytes)) as opened:
        opened.load()
        orig_format = opened.format
        orig_mode = opened.mode
        orig_w, orig_h = opened.size
        exif = opened.getexif()
        orientation = int(exif.get(_EXIF_ORIENTATION_TAG, 1)) if exif else 1

        # Smart small baseline JPEG fast-path: copy unchanged to avoid generational loss.
        if (
            options.skip_small_baseline_jpeg
            and effective_mode
            in {ImageMode.GRAYSCALE_JPEG, ImageMode.INDEXED_PNG_AUTO, ImageMode.COLOR_JPEG}
            and len(raw_bytes) <= options.small_jpeg_max_kb * 1024
            and is_baseline_jpeg(raw_bytes)
            and orig_format == "JPEG"
            and orig_w <= max_w
            and orig_h <= max_h
            and orientation == 1
        ):
            mode_matches = (
                orig_mode == "L"
                if effective_mode in {ImageMode.GRAYSCALE_JPEG, ImageMode.INDEXED_PNG_AUTO}
                else orig_mode in {"RGB", "L"}
            )
            if mode_matches:
                return ImageProcessResult(
                    data=raw_bytes,
                    extension=".jpg",
                    media_type="image/jpeg",
                    width=orig_w,
                    height=orig_h,
                    skipped=True,
                    used_indexed_png=False,
                )

        transposed = ImageOps.exif_transpose(opened) if orientation != 1 else opened
        target_gray = effective_mode is not ImageMode.COLOR_JPEG
        work = _flatten_alpha_to_white(transposed, target_grayscale=target_gray)
        return _encode_processed_image(work, options, profile, effective_mode=effective_mode)


def split_landscape_spread_bytes(
    raw_bytes: bytes,
    options: ImageOptions,
    profile: DeviceProfile,
    *,
    is_cover: bool = False,
) -> SplitSpreadResult | None:
    """Split a landscape double-page spread into two portrait halves in reading order.

    Returns None when light_novel_mode is disabled, the image is the cover, image mode is
    strip_all, or the EXIF-transposed aspect ratio is below LIGHT_NOVEL_MIN_ASPECT_RATIO.
    """
    if not raw_bytes:
        raise ValueError("Image payload is empty")
    if is_cover or not options.light_novel_mode or options.mode is ImageMode.STRIP_ALL:
        return None

    with Image.open(io.BytesIO(raw_bytes)) as opened:
        opened.load()
        exif = opened.getexif()
        orientation = int(exif.get(_EXIF_ORIENTATION_TAG, 1)) if exif else 1
        transposed = ImageOps.exif_transpose(opened) if orientation != 1 else opened
        width, height = transposed.size
        if height <= 0 or width < 2 or (width / height) < LIGHT_NOVEL_MIN_ASPECT_RATIO:
            return None
        target_gray = options.mode is not ImageMode.COLOR_JPEG
        work = _flatten_alpha_to_white(transposed, target_grayscale=target_gray)

        mid = width // 2
        left_half = work.crop((0, 0, mid, height))
        right_half = work.crop((mid, 0, width, height))

    if options.light_novel_rotate_left:
        # RTL reading order for Japanese manga / light novels: right page first, then left page.
        first_half, second_half = right_half, left_half
    else:
        # LTR reading order: left page first, then right page.
        first_half, second_half = left_half, right_half

    part1 = _encode_processed_image(first_half, options, profile, effective_mode=options.mode)
    part2 = _encode_processed_image(second_half, options, profile, effective_mode=options.mode)
    return SplitSpreadResult(part1=part1, part2=part2)


def _extract_svg_alt_text(svg_el: etree._Element) -> str:
    aria_label = (svg_el.get("aria-label") or "").strip()
    if aria_label:
        return aria_label
    for tag_name in ("title", "desc"):
        for child in svg_el.iter():
            if isinstance(child.tag, str) and local_name(child.tag).lower() == tag_name:
                text = " ".join("".join(child.itertext()).split())
                if text:
                    return text
    return ""


def _get_svg_image_href(image_el: etree._Element) -> str:
    return (image_el.get(f"{{{XLINK_NS}}}href") or image_el.get("href") or "").strip()


def _set_svg_image_href(image_el: etree._Element, new_href: str) -> None:
    xlink_key = f"{{{XLINK_NS}}}href"
    if xlink_key in image_el.attrib:
        image_el.set(xlink_key, new_href)
    if "href" in image_el.attrib:
        image_el.set("href", new_href)
    if xlink_key not in image_el.attrib and "href" not in image_el.attrib:
        image_el.set(xlink_key, new_href)


def _is_nested_svg(svg_el: etree._Element) -> bool:
    parent = svg_el.getparent()
    while parent is not None:
        if isinstance(parent.tag, str) and local_name(parent.tag).lower() == "svg":
            return True
        parent = parent.getparent()
    return False


def process_inline_svgs(
    doc: etree._Element,
    *,
    rasterize_inline_svg: bool = True,
) -> InlineSvgResult:
    """Unwrap single-image <svg> wrappers across all chapters and handle vector/empty SVGs."""
    result = InlineSvgResult()
    if not rasterize_inline_svg:
        return result

    top_svgs = [
        el
        for el in doc.iter()
        if isinstance(el.tag, str)
        and local_name(el.tag).lower() == "svg"
        and not _is_nested_svg(el)
    ]

    for svg_el in top_svgs:
        if svg_el.getparent() is None:
            continue

        image_els: list[etree._Element] = []
        vector_count = 0
        for desc in svg_el.iter():
            if desc is svg_el or not isinstance(desc.tag, str):
                continue
            lname = local_name(desc.tag).lower()
            if lname == "image":
                image_els.append(desc)
            elif lname in _SVG_VECTOR_TAGS:
                vector_count += 1

        if not image_els and vector_count == 0:
            _remove_preserving_tail(svg_el)
            result.svgs_processed += 1
            result.empty_removed += 1
            continue

        if len(image_els) == 1 and vector_count == 0:
            href = _get_svg_image_href(image_els[0])
            if not href:
                _remove_preserving_tail(svg_el)
                result.svgs_processed += 1
                result.empty_removed += 1
                continue

            alt = _extract_svg_alt_text(svg_el)
            img_el = etree.Element(xhtml_tag("img"))
            img_el.set("src", href)
            img_el.set("alt", alt)
            svg_id = svg_el.get("id")
            if svg_id:
                img_el.set("id", svg_id)
            _replace_preserving_tail(svg_el, img_el)
            result.svgs_processed += 1
            result.unwrapped_count += 1
            continue

        serialized_len = len(etree.tostring(svg_el, encoding="utf-8", method="xml"))
        if vector_count > MAX_SIMPLE_SVG_PRIMITIVES or serialized_len > MAX_SIMPLE_SVG_BYTES:
            result.svgs_processed += 1
            result.complex_svg_count += 1

    return result


def _is_meaningful_alt(alt: str) -> bool:
    cleaned = " ".join(alt.split()).strip()
    if len(cleaned) < 2:
        return False
    lower = cleaned.lower()
    if lower in _GENERIC_ALT_WORDS:
        return False
    if _FILENAME_LIKE_ALT_RE.match(cleaned):
        return False
    if _GENERIC_NUMBERED_ALT_RE.match(cleaned):
        return False
    return any(ch.isalpha() for ch in cleaned)


def _prune_empty_ancestors(
    start_parent: etree._Element | None,
    referenced_ids: Collection[str],
) -> int:
    removed = 0
    curr = start_parent
    while curr is not None:
        parent = curr.getparent()
        if parent is None or not isinstance(curr.tag, str):
            break
        lname = local_name(curr.tag).lower()
        if lname not in _EMPTY_CONTAINER_TAGS:
            break
        if len(curr) > 0:
            break
        if (curr.text or "").strip():
            break
        el_id = curr.get("id")
        if el_id and el_id in referenced_ids:
            break
        _remove_preserving_tail(curr)
        removed += 1
        curr = parent
    return removed


def strip_interior_images(
    doc: etree._Element,
    doc_rel_path: str,
    *,
    cover_arc_path: str | None = None,
    referenced_ids: Collection[str] = (),
) -> StripImagesResult:
    """Strip interior <img> and <svg> elements while keeping the cover and meaningful alt text."""
    result = StripImagesResult()
    cover_norm = posixpath.normpath(cover_arc_path) if cover_arc_path else None
    cover_lower = cover_norm.lower() if cover_norm else None

    # 1. Process <img> elements.
    for img_el in list(doc.iter()):
        if img_el.getparent() is None or not isinstance(img_el.tag, str):
            continue
        if local_name(img_el.tag).lower() != "img":
            continue

        src = (img_el.get("src") or "").strip()
        resolved = _resolve_relative_path(doc_rel_path, src) if src else None
        if resolved is not None and cover_lower is not None and resolved.lower() == cover_lower:
            continue

        parent = img_el.getparent()
        alt = (img_el.get("alt") or "").strip()
        el_id = img_el.get("id")

        if _is_meaningful_alt(alt):
            caption = etree.Element(xhtml_tag("em"))
            caption.set("class", IMG_ALT_CAPTION_CLASS)
            caption.text = " ".join(alt.split())
            if el_id:
                caption.set("id", el_id)
            _replace_preserving_tail(img_el, caption)
            result.elements_stripped += 1
            result.captions_preserved += 1
        else:
            _remove_preserving_tail(img_el)
            result.elements_stripped += 1
            result.containers_removed += _prune_empty_ancestors(parent, referenced_ids)

    # 2. Process any remaining top-level <svg> elements (e.g. vector diagrams).
    top_svgs = [
        el
        for el in doc.iter()
        if isinstance(el.tag, str)
        and local_name(el.tag).lower() == "svg"
        and not _is_nested_svg(el)
    ]
    for svg_el in top_svgs:
        if svg_el.getparent() is None:
            continue
        # Preserve an <svg> if it specifically wraps the cover image.
        wraps_cover = False
        if cover_lower is not None:
            for desc in svg_el.iter():
                if isinstance(desc.tag, str) and local_name(desc.tag).lower() == "image":
                    href = _get_svg_image_href(desc)
                    resolved = _resolve_relative_path(doc_rel_path, href) if href else None
                    if resolved is not None and resolved.lower() == cover_lower:
                        wraps_cover = True
                        break
        if wraps_cover:
            continue

        parent = svg_el.getparent()
        alt = _extract_svg_alt_text(svg_el)
        el_id = svg_el.get("id")
        if _is_meaningful_alt(alt):
            caption = etree.Element(xhtml_tag("em"))
            caption.set("class", IMG_ALT_CAPTION_CLASS)
            caption.text = " ".join(alt.split())
            if el_id:
                caption.set("id", el_id)
            _replace_preserving_tail(svg_el, caption)
            result.elements_stripped += 1
            result.captions_preserved += 1
        else:
            _remove_preserving_tail(svg_el)
            result.elements_stripped += 1
            result.containers_removed += _prune_empty_ancestors(parent, referenced_ids)

    return result


def _collect_css_all_refs(css_text: str, css_rel_path: str) -> set[str]:
    """Collect all normalized local archive paths referenced by url(...) or @import in CSS."""
    stripped = _CSS_COMMENT_RE.sub("", css_text)
    refs: set[str] = set()
    for match in _CSS_URL_RE.finditer(stripped):
        resolved = _resolve_relative_path(css_rel_path, match.group("url").strip())
        if resolved is not None:
            refs.add(resolved)
    for match in _CSS_IMPORT_RE.finditer(stripped):
        resolved = _resolve_relative_path(css_rel_path, match.group("url").strip())
        if resolved is not None:
            refs.add(resolved)
    return refs


def collect_css_image_refs(css_text: str, css_rel_path: str) -> set[str]:
    """Collect normalized archive paths referenced by url(...) declarations in CSS text."""
    stripped = _CSS_COMMENT_RE.sub("", css_text)
    refs: set[str] = set()
    for match in _CSS_URL_RE.finditer(stripped):
        raw_url = match.group("url").strip()
        resolved = _resolve_relative_path(css_rel_path, raw_url)
        if resolved is None:
            continue
        _, ext = posixpath.splitext(resolved.lower())
        if ext in IMAGE_ASSET_EXTS:
            refs.add(resolved)
    return refs


def find_orphan_image_paths(
    image_arc_paths: Collection[str],
    xhtml_docs: Sequence[tuple[str, etree._Element]],
    css_docs: Sequence[tuple[str, str]],
    *,
    cover_arc_path: str | None = None,
) -> tuple[str, ...]:
    """Return sorted archive paths of images unreferenced by XHTML, CSS, or cover metadata."""
    referenced: set[str] = set()
    for doc_rel, doc in xhtml_docs:
        referenced.update(collect_xhtml_image_refs(doc, doc_rel))
    for css_rel, css_text in css_docs:
        referenced.update(collect_css_image_refs(css_text, css_rel))
    if cover_arc_path:
        referenced.add(posixpath.normpath(cover_arc_path))

    referenced_lower = {p.lower() for p in referenced}
    orphans: list[str] = []
    for arc_path in sorted(image_arc_paths):
        norm = posixpath.normpath(arc_path)
        if norm not in referenced and norm.lower() not in referenced_lower:
            orphans.append(arc_path)
    return tuple(orphans)


def collect_document_asset_refs(
    xhtml_docs: Sequence[tuple[str, etree._Element]],
    css_docs: Sequence[tuple[str, str]],
    ncx_docs: Sequence[tuple[str, etree._Element]] = (),
) -> frozenset[str]:
    """Collect all normalized local archive paths referenced by XHTML, CSS, and NCX documents."""
    refs: set[str] = set()

    for doc_rel, doc in xhtml_docs:
        for el in doc.iter():
            if not isinstance(el.tag, str):
                continue
            lname = local_name(el.tag).lower()

            if lname in {"img", "source"}:
                raw = (el.get("src") or "").strip()
                resolved = _resolve_relative_path(doc_rel, raw) if raw else None
                if resolved is not None:
                    refs.add(resolved)
            elif lname == "image":
                raw = _get_svg_image_href(el)
                resolved = _resolve_relative_path(doc_rel, raw) if raw else None
                if resolved is not None:
                    refs.add(resolved)
            elif lname == "object":
                raw = (el.get("data") or "").strip()
                resolved = _resolve_relative_path(doc_rel, raw) if raw else None
                if resolved is not None:
                    refs.add(resolved)
            elif lname in {"link", "a", "area"}:
                raw = (el.get("href") or "").strip()
                resolved = _resolve_relative_path(doc_rel, raw) if raw else None
                if resolved is not None:
                    refs.add(resolved)
            elif lname == "style" and el.text:
                refs.update(_collect_css_all_refs(el.text, doc_rel))

            inline_style = el.get("style")
            if inline_style and "url(" in inline_style.lower():
                refs.update(_collect_css_all_refs(inline_style, doc_rel))

    for css_rel, css_text in css_docs:
        if css_text:
            refs.update(_collect_css_all_refs(css_text, css_rel))

    for ncx_rel, ncx_root in ncx_docs:
        for el in ncx_root.iter():
            if not isinstance(el.tag, str) or local_name(el.tag).lower() != "content":
                continue
            raw = (el.get("src") or "").strip()
            resolved = _resolve_relative_path(ncx_rel, raw) if raw else None
            if resolved is not None:
                refs.add(resolved)

    return frozenset(refs)


def collect_xhtml_img_refs(doc: etree._Element, doc_rel_path: str) -> set[str]:
    """Collect normalized archive paths referenced strictly by <img src='...'> elements."""
    refs: set[str] = set()
    for el in doc.iter():
        if not isinstance(el.tag, str) or local_name(el.tag).lower() != "img":
            continue
        src = (el.get("src") or "").strip()
        resolved = _resolve_relative_path(doc_rel_path, src)
        if resolved is not None:
            refs.add(resolved)
    return refs


def collect_xhtml_image_refs(doc: etree._Element, doc_rel_path: str) -> set[str]:
    """Collect normalized archive paths of all images referenced by an XHTML document."""
    refs: set[str] = set()
    for el in doc.iter():
        if not isinstance(el.tag, str):
            continue
        lname = local_name(el.tag).lower()

        if lname == "img":
            src = (el.get("src") or "").strip()
            resolved = _resolve_relative_path(doc_rel_path, src)
            if resolved is not None:
                refs.add(resolved)
        elif lname == "image":
            href = _get_svg_image_href(el)
            resolved = _resolve_relative_path(doc_rel_path, href)
            if resolved is not None:
                refs.add(resolved)
        elif lname == "object":
            data_attr = (el.get("data") or "").strip()
            resolved = _resolve_relative_path(doc_rel_path, data_attr)
            if resolved is not None:
                _, ext = posixpath.splitext(resolved.lower())
                if ext in IMAGE_ASSET_EXTS:
                    refs.add(resolved)
        elif lname == "link":
            rel_tokens = set((el.get("rel") or "").lower().split())
            if "icon" in rel_tokens:
                href = (el.get("href") or "").strip()
                resolved = _resolve_relative_path(doc_rel_path, href)
                if resolved is not None:
                    refs.add(resolved)
        elif lname == "style" and el.text:
            refs.update(collect_css_image_refs(el.text, doc_rel_path))

        inline_style = el.get("style")
        if inline_style and "url(" in inline_style.lower():
            refs.update(collect_css_image_refs(inline_style, doc_rel_path))

    return refs


def rewrite_css_image_hrefs(
    css_text: str,
    css_rel_path: str,
    path_remap: Mapping[str, str],
) -> tuple[str, int]:
    """Rewrite CSS url(...) image paths according to an archive-path remap table."""
    if not path_remap or "url(" not in css_text.lower():
        return css_text, 0

    norm_map = {posixpath.normpath(k): posixpath.normpath(v) for k, v in path_remap.items()}
    lower_map = {k.lower(): v for k, v in norm_map.items()}
    rewritten_count = 0

    def _sub(match: re.Match[str]) -> str:
        nonlocal rewritten_count
        raw_url = match.group("url").strip()
        resolved = _resolve_relative_path(css_rel_path, raw_url)
        if resolved is None:
            return match.group(0)
        new_arc = norm_map.get(resolved) or lower_map.get(resolved.lower())
        if new_arc is None or new_arc == resolved:
            return match.group(0)
        quote = match.group("quote")
        new_rel = _make_relative_href(css_rel_path, new_arc)
        rewritten_count += 1
        return f"url({quote}{new_rel}{quote})"

    return _CSS_URL_RE.sub(_sub, css_text), rewritten_count


def rewrite_xhtml_image_hrefs(
    doc: etree._Element,
    doc_rel_path: str,
    path_remap: Mapping[str, str],
) -> int:
    """Rewrite image hrefs in <img>, <image>, <object>, <style>, and inline style attributes."""
    if not path_remap:
        return 0

    norm_map = {posixpath.normpath(k): posixpath.normpath(v) for k, v in path_remap.items()}
    lower_map = {k.lower(): v for k, v in norm_map.items()}
    rewritten = 0

    def _lookup(raw_href: str) -> str | None:
        resolved = _resolve_relative_path(doc_rel_path, raw_href)
        if resolved is None:
            return None
        new_arc = norm_map.get(resolved) or lower_map.get(resolved.lower())
        if new_arc is None or new_arc == resolved:
            return None
        return _make_relative_href(doc_rel_path, new_arc)

    for el in doc.iter():
        if not isinstance(el.tag, str):
            continue
        lname = local_name(el.tag).lower()

        if lname == "img":
            src = (el.get("src") or "").strip()
            new_rel = _lookup(src) if src else None
            if new_rel is not None:
                el.set("src", new_rel)
                rewritten += 1
        elif lname == "image":
            href = _get_svg_image_href(el)
            new_rel = _lookup(href) if href else None
            if new_rel is not None:
                _set_svg_image_href(el, new_rel)
                rewritten += 1
        elif lname == "object":
            data_attr = (el.get("data") or "").strip()
            new_rel = _lookup(data_attr) if data_attr else None
            if new_rel is not None:
                el.set("data", new_rel)
                rewritten += 1
        elif lname == "style" and el.text and "url(" in el.text.lower():
            updated_css, count = rewrite_css_image_hrefs(el.text, doc_rel_path, norm_map)
            if count > 0:
                el.text = updated_css
                rewritten += count

        inline_style = el.get("style")
        if inline_style and "url(" in inline_style.lower():
            updated_style, count = rewrite_css_image_hrefs(inline_style, doc_rel_path, norm_map)
            if count > 0:
                el.set("style", updated_style)
                rewritten += count

    return rewritten


def rewrite_xhtml_split_images(
    doc: etree._Element,
    doc_rel_path: str,
    split_map: Mapping[str, tuple[str, str]],
) -> int:
    """Rewrite each <img> pointing to a split spread into two sequential <img> tags."""
    if not split_map:
        return 0

    norm_map = {
        posixpath.normpath(k): (posixpath.normpath(v[0]), posixpath.normpath(v[1]))
        for k, v in split_map.items()
    }
    lower_map = {k.lower(): v for k, v in norm_map.items()}
    rewritten = 0
    xml_id_key = f"{{{XML_NS}}}id"

    for el in list(doc.iter()):
        if not isinstance(el.tag, str) or local_name(el.tag).lower() != "img":
            continue
        parent = el.getparent()
        if parent is None:
            continue

        src = (el.get("src") or "").strip()
        resolved = _resolve_relative_path(doc_rel_path, src) if src else None
        if resolved is None:
            continue

        parts = norm_map.get(resolved) or lower_map.get(resolved.lower())
        if parts is None:
            continue

        part1_arc, part2_arc = parts
        part1_rel = _make_relative_href(doc_rel_path, part1_arc)
        part2_rel = _make_relative_href(doc_rel_path, part2_arc)

        # Strip obsolete landscape width/height attributes so portrait halves render undistorted.
        for dim_attr in ("width", "height"):
            if dim_attr in el.attrib:
                del el.attrib[dim_attr]

        part2_el = etree.Element(el.tag)
        for attr_key, attr_val in el.attrib.items():
            if attr_key in {"id", xml_id_key, "src", "width", "height"}:
                continue
            part2_el.set(attr_key, attr_val)

        el.set("src", part1_rel)
        part2_el.set("src", part2_rel)

        part2_el.tail = el.tail
        el.tail = None
        parent.insert(parent.index(el) + 1, part2_el)
        rewritten += 1

    return rewritten


def _sanitize_xml_id(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip("-")
    if not cleaned:
        return "img"
    if not (cleaned[0].isalpha() or cleaned[0] == "_"):
        return f"img-{cleaned}"
    return cleaned


def register_split_images_in_opf(
    opf_root: etree._Element,
    opf_rel_path: str,
    split_entries: Mapping[str, tuple[tuple[str, str], tuple[str, str]]],
) -> int:
    """Replace each split spread's OPF manifest entry with two unique items for both halves."""
    if not split_entries:
        return 0

    manifest: etree._Element | None = None
    for el in opf_root.iter():
        if local_name(el.tag) == "manifest":
            manifest = el
            break
    if manifest is None:
        return 0

    norm_entries: dict[str, tuple[tuple[str, str], tuple[str, str]]] = {
        posixpath.normpath(k): (
            (posixpath.normpath(v[0][0]), v[0][1]),
            (posixpath.normpath(v[1][0]), v[1][1]),
        )
        for k, v in split_entries.items()
    }
    lower_to_canonical = {k.lower(): k for k in norm_entries}

    used_ids: set[str] = {
        (item.get("id") or "").strip()
        for item in manifest
        if local_name(item.tag) == "item" and (item.get("id") or "").strip()
    }

    def _alloc_id(base: str) -> str:
        safe = _sanitize_xml_id(base)
        candidate = safe
        suffix = 2
        while candidate in used_ids:
            candidate = f"{safe}-{suffix}"
            suffix += 1
        used_ids.add(candidate)
        return candidate

    opf_ns = (
        f"{{{OPF_NS}}}" if isinstance(manifest.tag, str) and manifest.tag.startswith("{") else ""
    )

    handled: set[str] = set()
    changes = 0

    for item in list(manifest):
        if local_name(item.tag) != "item":
            continue
        raw_href = (item.get("href") or "").strip()
        if not raw_href:
            continue
        resolved = _resolve_relative_path(opf_rel_path, raw_href)
        if resolved is None:
            continue
        canonical = (
            resolved if resolved in norm_entries else lower_to_canonical.get(resolved.lower())
        )
        if canonical is None:
            continue

        (p1_arc, p1_mt), (p2_arc, p2_mt) = norm_entries[canonical]
        orig_id = (item.get("id") or "").strip() or _sanitize_xml_id(
            posixpath.splitext(posixpath.basename(canonical))[0]
        )

        item1 = etree.Element(f"{opf_ns}item")
        item1.set("id", _alloc_id(f"{orig_id}-part1"))
        item1.set("href", _make_relative_href(opf_rel_path, p1_arc))
        item1.set("media-type", p1_mt)

        item2 = etree.Element(f"{opf_ns}item")
        item2.set("id", _alloc_id(f"{orig_id}-part2"))
        item2.set("href", _make_relative_href(opf_rel_path, p2_arc))
        item2.set("media-type", p2_mt)

        idx = manifest.index(item)
        manifest.remove(item)
        manifest.insert(idx, item1)
        manifest.insert(idx + 1, item2)
        handled.add(canonical)
        changes += 1

    # Register any split image that existed on disk without a pre-existing manifest entry.
    for canonical, ((p1_arc, p1_mt), (p2_arc, p2_mt)) in norm_entries.items():
        if canonical in handled:
            continue
        base_id = _sanitize_xml_id(posixpath.splitext(posixpath.basename(canonical))[0])
        item1 = etree.SubElement(manifest, f"{opf_ns}item")
        item1.set("id", _alloc_id(f"{base_id}-part1"))
        item1.set("href", _make_relative_href(opf_rel_path, p1_arc))
        item1.set("media-type", p1_mt)

        item2 = etree.SubElement(manifest, f"{opf_ns}item")
        item2.set("id", _alloc_id(f"{base_id}-part2"))
        item2.set("href", _make_relative_href(opf_rel_path, p2_arc))
        item2.set("media-type", p2_mt)
        changes += 1

    return changes


def update_opf_image_manifest(
    opf_root: etree._Element,
    opf_rel_path: str,
    path_remap: Mapping[str, tuple[str, str]],
    removed_arc_paths: Collection[str],
) -> int:
    """Update remapped image href/media-type entries and prune removed images in OPF manifest."""
    manifest: etree._Element | None = None
    for el in opf_root.iter():
        if local_name(el.tag) == "manifest":
            manifest = el
            break
    if manifest is None:
        return 0

    removed_norm = {posixpath.normpath(p) for p in removed_arc_paths}
    removed_lower = {p.lower() for p in removed_norm}
    remap_norm = {
        posixpath.normpath(k): (posixpath.normpath(v[0]), v[1]) for k, v in path_remap.items()
    }
    remap_lower = {k.lower(): v for k, v in remap_norm.items()}

    changes = 0
    for item in list(manifest):
        if local_name(item.tag) != "item":
            continue
        raw_href = (item.get("href") or "").strip()
        if not raw_href:
            continue
        resolved = _resolve_relative_path(opf_rel_path, raw_href)
        if resolved is None:
            continue

        if resolved in removed_norm or resolved.lower() in removed_lower:
            manifest.remove(item)
            changes += 1
            continue

        mapped = remap_norm.get(resolved) or remap_lower.get(resolved.lower())
        if mapped is not None:
            new_arc, new_media_type = mapped
            new_href = _make_relative_href(opf_rel_path, new_arc)
            item.set("href", new_href)
            item.set("media-type", new_media_type)
            changes += 1

    return changes


def _load_scalable_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except (TypeError, OSError, ValueError):
        return ImageFont.load_default()


def _measure_text_safe(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> tuple[int, int]:
    try:
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        return int(right - left), int(bottom - top)
    except UnicodeEncodeError:
        safe_text = text.encode("latin-1", errors="replace").decode("latin-1")
        left, top, right, bottom = draw.textbbox((0, 0), safe_text, font=font)
        return int(right - left), int(bottom - top)


def _draw_text_safe(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    *,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: int,
) -> None:
    try:
        draw.text(xy, text, font=font, fill=fill)
    except UnicodeEncodeError:
        safe_text = text.encode("latin-1", errors="replace").decode("latin-1")
        draw.text(xy, safe_text, font=font, fill=fill)


def _wrap_text_to_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> list[str]:
    words = text.split()
    if not words:
        return []

    lines: list[str] = []
    current = ""

    def _break_long_token(token: str) -> list[str]:
        parts: list[str] = []
        chunk = ""
        for ch in token:
            candidate = chunk + ch
            w, _ = _measure_text_safe(draw, candidate, font)
            if w <= max_width or not chunk:
                chunk = candidate
            else:
                parts.append(chunk)
                chunk = ch
        if chunk:
            parts.append(chunk)
        return parts

    for word in words:
        candidate = f"{current} {word}".strip() if current else word
        w, _ = _measure_text_safe(draw, candidate, font)
        if w <= max_width:
            current = candidate
            continue

        if current:
            lines.append(current)
            current = ""

        word_w, _ = _measure_text_safe(draw, word, font)
        if word_w <= max_width:
            current = word
        else:
            broken = _break_long_token(word)
            lines.extend(broken[:-1])
            current = broken[-1] if broken else ""

    if current:
        lines.append(current)
    return lines


def _fit_wrapped_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    sizes: tuple[int, ...],
    max_width: int,
    max_lines: int,
) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, list[str]]:
    chosen_font = _load_scalable_font(sizes[-1])
    chosen_lines: list[str] = []
    for size in sizes:
        font = _load_scalable_font(size)
        lines = _wrap_text_to_width(draw, text, font, max_width)
        chosen_font = font
        chosen_lines = lines
        if len(lines) <= max_lines:
            break
    if len(chosen_lines) > max_lines:
        trimmed = chosen_lines[:max_lines]
        trimmed[-1] = trimmed[-1].rstrip(" .") + "..."
        chosen_lines = trimmed
    return chosen_font, chosen_lines


def generate_cover_image(
    title: str | None,
    author: str | None,
    profile: DeviceProfile,
    *,
    jpeg_quality: int = 80,
) -> bytes:
    """Generate a deterministic, scalable FreeType typographic cover as baseline grayscale JPEG."""
    width, height = _effective_bounds(profile)
    canvas = Image.new("L", (width, height), color=250)
    draw = ImageDraw.Draw(canvas)

    outer = max(16, min(width, height) // 20)
    inner = outer + 10
    draw.rectangle((outer, outer, width - outer - 1, height - outer - 1), outline=35, width=3)
    draw.rectangle((inner, inner, width - inner - 1, height - inner - 1), outline=140, width=1)

    content_margin = inner + 24
    content_width = max(80, width - 2 * content_margin)

    clean_title = " ".join((title or "").split()) or "Untitled"
    clean_author = " ".join((author or "").split())

    title_font, title_lines = _fit_wrapped_text(
        draw, clean_title, (40, 34, 28, 22), content_width, max_lines=6
    )
    _, title_sample_h = _measure_text_safe(draw, "Ag", title_font)
    title_line_step = max(title_sample_h + 10, 24)
    title_block_h = len(title_lines) * title_line_step

    author_font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None
    author_lines: list[str] = []
    author_line_step = 0
    author_block_h = 0
    if clean_author:
        author_font, author_lines = _fit_wrapped_text(
            draw, clean_author, (24, 20, 16), content_width, max_lines=3
        )
        _, author_sample_h = _measure_text_safe(draw, "Ag", author_font)
        author_line_step = max(author_sample_h + 8, 18)
        author_block_h = len(author_lines) * author_line_step

    divider_gap = 36 if clean_author else 0
    total_h = title_block_h + (divider_gap * 2 + author_block_h if clean_author else 0)
    start_y = max(inner + 36, (height - total_h) // 2 - height // 14)

    curr_y = start_y
    for line in title_lines:
        line_w, _ = _measure_text_safe(draw, line, title_font)
        x = (width - line_w) / 2.0
        _draw_text_safe(draw, (x, float(curr_y)), line, font=title_font, fill=20)
        curr_y += title_line_step

    if clean_author and author_font is not None:
        rule_y = curr_y + divider_gap // 2
        rule_half = content_width // 4
        center_x = width // 2
        draw.line((center_x - rule_half, rule_y, center_x + rule_half, rule_y), fill=90, width=2)
        curr_y = rule_y + divider_gap // 2 + 8
        for line in author_lines:
            line_w, _ = _measure_text_safe(draw, line, author_font)
            x = (width - line_w) / 2.0
            _draw_text_safe(draw, (x, float(curr_y)), line, font=author_font, fill=65)
            curr_y += author_line_step

    return _encode_baseline_jpeg(canvas, quality=jpeg_quality)


def register_cover_in_opf(
    opf_root: etree._Element,
    cover_href: str,
    *,
    media_type: str = "image/jpeg",
    preferred_id: str = "cover-image",
) -> CoverRegistrationResult:
    """Register a cover image in OPF for both EPUB 2 (<meta name='cover'>) and EPUB 3."""
    manifest: etree._Element | None = None
    metadata: etree._Element | None = None
    for el in opf_root.iter():
        lname = local_name(el.tag)
        if lname == "manifest" and manifest is None:
            manifest = el
        elif lname == "metadata" and metadata is None:
            metadata = el

    if manifest is None or metadata is None:
        return CoverRegistrationResult(cover_id="", cover_href=cover_href, registered=False)

    existing_ids: set[str] = set()
    for item in manifest:
        if local_name(item.tag) != "item":
            continue
        item_id = (item.get("id") or "").strip()
        if item_id:
            existing_ids.add(item_id)
        props = (item.get("properties") or "").split()
        if "cover-image" in props:
            remaining_props = [p for p in props if p != "cover-image"]
            if remaining_props:
                item.set("properties", " ".join(remaining_props))
            else:
                del item.attrib["properties"]

    cover_id = preferred_id
    if cover_id in existing_ids:
        cover_id = "epubslim-cover-image"
        suffix = 2
        while cover_id in existing_ids:
            cover_id = f"epubslim-cover-image-{suffix}"
            suffix += 1

    opf_ns = (
        f"{{{OPF_NS}}}" if isinstance(manifest.tag, str) and manifest.tag.startswith("{") else ""
    )
    item_el = etree.SubElement(manifest, f"{opf_ns}item")
    item_el.set("id", cover_id)
    item_el.set("href", _quote_href_path(cover_href))
    item_el.set("media-type", media_type)
    item_el.set("properties", "cover-image")

    existing_cover_metas = [
        el
        for el in metadata
        if isinstance(el.tag, str)
        and local_name(el.tag) == "meta"
        and (el.get("name") or "").strip().lower() == "cover"
    ]
    if existing_cover_metas:
        existing_cover_metas[0].set("content", cover_id)
        for dup in existing_cover_metas[1:]:
            metadata.remove(dup)
    else:
        meta_ns = (
            f"{{{OPF_NS}}}"
            if isinstance(metadata.tag, str) and metadata.tag.startswith("{")
            else ""
        )
        meta_el = etree.SubElement(metadata, f"{meta_ns}meta")
        meta_el.set("name", "cover")
        meta_el.set("content", cover_id)

    return CoverRegistrationResult(
        cover_id=cover_id,
        cover_href=cover_href,
        registered=True,
    )


__all__ = [
    "IMAGE_ASSET_EXTS",
    "IMG_ALT_CAPTION_CLASS",
    "LIGHT_NOVEL_MIN_ASPECT_RATIO",
    "MAX_SIMPLE_SVG_BYTES",
    "MAX_SIMPLE_SVG_PRIMITIVES",
    "RASTER_IMAGE_EXTS",
    "SVG_NS",
    "CoverRegistrationResult",
    "ImageProcessResult",
    "InlineSvgResult",
    "SplitSpreadResult",
    "StripImagesResult",
    "classify_line_art",
    "collect_css_image_refs",
    "collect_document_asset_refs",
    "collect_xhtml_image_refs",
    "collect_xhtml_img_refs",
    "find_orphan_image_paths",
    "generate_cover_image",
    "is_baseline_jpeg",
    "process_image_bytes",
    "process_inline_svgs",
    "register_cover_in_opf",
    "register_split_images_in_opf",
    "rewrite_css_image_hrefs",
    "rewrite_xhtml_image_hrefs",
    "rewrite_xhtml_split_images",
    "split_landscape_spread_bytes",
    "strip_interior_images",
    "update_opf_image_manifest",
]
