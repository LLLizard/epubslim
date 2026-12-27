"""Owned, JSON-serializable boundary contracts for epubslim.

This module is strictly pure Python (zero disk I/O, network, subprocess, or UI
dependencies) so it runs identically in local Python 3.12+ and Pyodide.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

VALID_FILENAME_FORMATS: frozenset[str] = frozenset(
    {"author-title", "title-author", "title", "original", "custom"}
)
VALID_METADATA_EDIT_KEYS: frozenset[str] = frozenset(
    {"title", "author", "language", "series", "series_index"}
)


class ContractValidationError(ValueError):
    """Raised when a boundary payload violates contract schema or value invariants."""


class DeviceId(StrEnum):
    """Supported pocket e-ink reader hardware targets."""

    X4_CLASSIC = "x4_classic"
    X4 = "x4"
    X3 = "x3"


class FirmwareTarget(StrEnum):
    """Supported reader firmware targets."""

    CROSSPOINT = "crosspoint"
    STOCK = "stock"


class PresetId(StrEnum):
    """Supported optimization presets."""

    CROSSPOINT_BALANCED = "crosspoint_balanced"
    STOCK_TEXT_ONLY = "stock_text_only"
    CROSSPOINT_NOVEL = "crosspoint_novel"
    LIGHT_NOVEL = "light_novel"
    CUSTOM = "custom"


class ImageMode(StrEnum):
    """Supported image optimization modes."""

    GRAYSCALE_JPEG = "grayscale_jpeg"
    INDEXED_PNG_AUTO = "indexed_png_auto"
    DITHERED_4LEVEL = "dithered_4level"
    COLOR_JPEG = "color_jpeg"
    STRIP_ALL = "strip_all"


class ErrorCode(StrEnum):
    """Canonical structured error codes across CLI, engine, and Web API."""

    OK = "OK"
    INVALID_OPTIONS = "INVALID_OPTIONS"
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    DRM_PROTECTED = "DRM_PROTECTED"
    CORRUPT_ARCHIVE = "CORRUPT_ARCHIVE"
    UNSAFE_ARCHIVE_PATH = "UNSAFE_ARCHIVE_PATH"
    MISSING_OPF = "MISSING_OPF"
    OUTPUT_COLLISION = "OUTPUT_COLLISION"
    IO_ERROR = "IO_ERROR"
    CANCELLED = "CANCELLED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class ConflictPolicy(StrEnum):
    """Pre-flight conflict handling policy for batch output planning."""

    FAIL = "fail"
    SKIP = "skip"
    OVERWRITE = "overwrite"
    RENAME = "rename"


class BatchAction(StrEnum):
    """Planned or executed action for an individual batch entry."""

    PROCESS = "process"
    SKIP = "skip"
    OVERWRITE = "overwrite"
    RENAME = "rename"
    CONFLICT = "conflict"


def _ensure_dict(data: Any, type_name: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ContractValidationError(
            f"{type_name} must be a JSON object, got {type(data).__name__}"
        )
    for key in data:
        if not isinstance(key, str):
            raise ContractValidationError(f"{type_name} keys must be strings")
    return data


def _check_keys(
    data: dict[str, Any],
    allowed: frozenset[str],
    type_name: str,
    *,
    required: frozenset[str] = frozenset(),
) -> None:
    unknown = sorted(set(data.keys()) - allowed)
    if unknown:
        raise ContractValidationError(
            f"{type_name} received unknown field(s): {', '.join(unknown)}"
        )
    missing = sorted(required - set(data.keys()))
    if missing:
        raise ContractValidationError(
            f"{type_name} missing required field(s): {', '.join(missing)}"
        )


def _parse_enum[E: StrEnum](value: Any, enum_cls: type[E], field_name: str) -> E:
    if isinstance(value, enum_cls):
        return value
    if not isinstance(value, str):
        raise ContractValidationError(f"{field_name} must be a string matching {enum_cls.__name__}")
    try:
        return enum_cls(value)
    except ValueError as exc:
        valid = ", ".join(member.value for member in enum_cls)
        raise ContractValidationError(
            f"Invalid {field_name}={value!r}; expected one of: {valid}"
        ) from exc


def _parse_bool(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise ContractValidationError(f"{field_name} must be a boolean")
    return value


def _parse_int(
    value: Any,
    field_name: str,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContractValidationError(f"{field_name} must be an integer")
    if min_value is not None and value < min_value:
        raise ContractValidationError(f"{field_name} must be >= {min_value}, got {value}")
    if max_value is not None and value > max_value:
        raise ContractValidationError(f"{field_name} must be <= {max_value}, got {value}")
    return value


def _parse_optional_int(
    value: Any,
    field_name: str,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int | None:
    if value is None:
        return None
    return _parse_int(value, field_name, min_value=min_value, max_value=max_value)


def _parse_float(
    value: Any,
    field_name: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractValidationError(f"{field_name} must be a number")
    result = float(value)
    if min_value is not None and result < min_value:
        raise ContractValidationError(f"{field_name} must be >= {min_value}, got {result}")
    if max_value is not None and result > max_value:
        raise ContractValidationError(f"{field_name} must be <= {max_value}, got {result}")
    return result


def _parse_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str):
        raise ContractValidationError(f"{field_name} must be a string")
    return value


def _parse_optional_str(value: Any, field_name: str) -> str | None:
    if value is None:
        return None
    return _parse_str(value, field_name)


@dataclass(frozen=True)
class DeviceProfile:
    """Hardware profile for a pocket e-ink reader."""

    id: DeviceId
    label: str
    width: int
    height: int
    max_dimension: int = 1024
    gray_levels: tuple[int, ...] = (0, 85, 170, 255)
    default_chapter_max_kb: int = 120
    supports_stock_images: bool = False

    def __post_init__(self) -> None:
        _parse_enum(self.id, DeviceId, "id")
        if not isinstance(self.label, str) or not self.label.strip():
            raise ContractValidationError("DeviceProfile.label must be a non-empty string")
        _parse_int(self.width, "width", min_value=1)
        _parse_int(self.height, "height", min_value=1)
        _parse_int(self.max_dimension, "max_dimension", min_value=1)
        _parse_int(self.default_chapter_max_kb, "default_chapter_max_kb", min_value=10)
        _parse_bool(self.supports_stock_images, "supports_stock_images")
        if not isinstance(self.gray_levels, tuple) or not self.gray_levels:
            raise ContractValidationError("gray_levels must be a non-empty tuple of ints")
        for level in self.gray_levels:
            _parse_int(level, "gray_levels[]", min_value=0, max_value=255)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id.value,
            "label": self.label,
            "width": self.width,
            "height": self.height,
            "max_dimension": self.max_dimension,
            "gray_levels": list(self.gray_levels),
            "default_chapter_max_kb": self.default_chapter_max_kb,
            "supports_stock_images": self.supports_stock_images,
        }

    @classmethod
    def from_dict(cls, data: Any) -> DeviceProfile:
        obj = _ensure_dict(data, "DeviceProfile")
        allowed = frozenset(
            {
                "id",
                "label",
                "width",
                "height",
                "max_dimension",
                "gray_levels",
                "default_chapter_max_kb",
                "supports_stock_images",
            }
        )
        required = frozenset({"id", "label", "width", "height"})
        _check_keys(obj, allowed, "DeviceProfile", required=required)
        raw_levels = obj.get("gray_levels", [0, 85, 170, 255])
        if not isinstance(raw_levels, (list, tuple)):
            raise ContractValidationError("DeviceProfile.gray_levels must be a list of integers")
        levels = tuple(
            _parse_int(v, "gray_levels[]", min_value=0, max_value=255) for v in raw_levels
        )
        return cls(
            id=_parse_enum(obj["id"], DeviceId, "id"),
            label=_parse_str(obj["label"], "label"),
            width=_parse_int(obj["width"], "width", min_value=1),
            height=_parse_int(obj["height"], "height", min_value=1),
            max_dimension=_parse_int(obj.get("max_dimension", 1024), "max_dimension", min_value=1),
            gray_levels=levels,
            default_chapter_max_kb=_parse_int(
                obj.get("default_chapter_max_kb", 120), "default_chapter_max_kb", min_value=10
            ),
            supports_stock_images=_parse_bool(
                obj.get("supports_stock_images", False), "supports_stock_images"
            ),
        )


@dataclass
class ImageOptions:
    """Image processing and media optimization options."""

    mode: ImageMode = ImageMode.GRAYSCALE_JPEG
    contrast_boost: bool = True
    contrast_factor: float = 1.25
    jpeg_quality: int = 80
    skip_small_baseline_jpeg: bool = True
    small_jpeg_max_kb: int = 40
    rasterize_inline_svg: bool = True
    remove_orphan_images: bool = True
    light_novel_mode: bool = False
    light_novel_rotate_left: bool = True
    generate_missing_cover: bool = True

    def __post_init__(self) -> None:
        self.mode = _parse_enum(self.mode, ImageMode, "images.mode")
        _parse_bool(self.contrast_boost, "images.contrast_boost")
        self.contrast_factor = _parse_float(
            self.contrast_factor, "images.contrast_factor", min_value=1.0, max_value=2.5
        )
        _parse_int(self.jpeg_quality, "images.jpeg_quality", min_value=40, max_value=95)
        _parse_bool(self.skip_small_baseline_jpeg, "images.skip_small_baseline_jpeg")
        _parse_int(self.small_jpeg_max_kb, "images.small_jpeg_max_kb", min_value=0)
        _parse_bool(self.rasterize_inline_svg, "images.rasterize_inline_svg")
        _parse_bool(self.remove_orphan_images, "images.remove_orphan_images")
        _parse_bool(self.light_novel_mode, "images.light_novel_mode")
        _parse_bool(self.light_novel_rotate_left, "images.light_novel_rotate_left")
        _parse_bool(self.generate_missing_cover, "images.generate_missing_cover")

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode.value,
            "contrast_boost": self.contrast_boost,
            "contrast_factor": self.contrast_factor,
            "jpeg_quality": self.jpeg_quality,
            "skip_small_baseline_jpeg": self.skip_small_baseline_jpeg,
            "small_jpeg_max_kb": self.small_jpeg_max_kb,
            "rasterize_inline_svg": self.rasterize_inline_svg,
            "remove_orphan_images": self.remove_orphan_images,
            "light_novel_mode": self.light_novel_mode,
            "light_novel_rotate_left": self.light_novel_rotate_left,
            "generate_missing_cover": self.generate_missing_cover,
        }

    @classmethod
    def from_dict(cls, data: Any) -> ImageOptions:
        obj = _ensure_dict(data, "ImageOptions")
        defaults = cls()
        allowed = frozenset(defaults.to_dict().keys())
        _check_keys(obj, allowed, "ImageOptions")
        return cls(
            mode=_parse_enum(obj.get("mode", defaults.mode), ImageMode, "images.mode"),
            contrast_boost=_parse_bool(
                obj.get("contrast_boost", defaults.contrast_boost), "images.contrast_boost"
            ),
            contrast_factor=_parse_float(
                obj.get("contrast_factor", defaults.contrast_factor),
                "images.contrast_factor",
                min_value=1.0,
                max_value=2.5,
            ),
            jpeg_quality=_parse_int(
                obj.get("jpeg_quality", defaults.jpeg_quality),
                "images.jpeg_quality",
                min_value=40,
                max_value=95,
            ),
            skip_small_baseline_jpeg=_parse_bool(
                obj.get("skip_small_baseline_jpeg", defaults.skip_small_baseline_jpeg),
                "images.skip_small_baseline_jpeg",
            ),
            small_jpeg_max_kb=_parse_int(
                obj.get("small_jpeg_max_kb", defaults.small_jpeg_max_kb),
                "images.small_jpeg_max_kb",
                min_value=0,
            ),
            rasterize_inline_svg=_parse_bool(
                obj.get("rasterize_inline_svg", defaults.rasterize_inline_svg),
                "images.rasterize_inline_svg",
            ),
            remove_orphan_images=_parse_bool(
                obj.get("remove_orphan_images", defaults.remove_orphan_images),
                "images.remove_orphan_images",
            ),
            light_novel_mode=_parse_bool(
                obj.get("light_novel_mode", defaults.light_novel_mode),
                "images.light_novel_mode",
            ),
            light_novel_rotate_left=_parse_bool(
                obj.get("light_novel_rotate_left", defaults.light_novel_rotate_left),
                "images.light_novel_rotate_left",
            ),
            generate_missing_cover=_parse_bool(
                obj.get("generate_missing_cover", defaults.generate_missing_cover),
                "images.generate_missing_cover",
            ),
        )


@dataclass
class CssOptions:
    """CSS sanitization options for 4.3-inch e-ink screens."""

    remove_unused_css: bool = True
    remove_embedded_fonts: bool = True
    strip_dangling_font_families: bool = True
    sanitize_for_small_screen: bool = True
    strip_colors: bool = True
    normalize_alignment: bool = True
    remove_layout_hacks: bool = True
    strip_inline_styles: bool = True
    prune_empty_stylesheets: bool = True

    def __post_init__(self) -> None:
        for attr in (
            "remove_unused_css",
            "remove_embedded_fonts",
            "strip_dangling_font_families",
            "sanitize_for_small_screen",
            "strip_colors",
            "normalize_alignment",
            "remove_layout_hacks",
            "strip_inline_styles",
            "prune_empty_stylesheets",
        ):
            _parse_bool(getattr(self, attr), f"css.{attr}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "remove_unused_css": self.remove_unused_css,
            "remove_embedded_fonts": self.remove_embedded_fonts,
            "strip_dangling_font_families": self.strip_dangling_font_families,
            "sanitize_for_small_screen": self.sanitize_for_small_screen,
            "strip_colors": self.strip_colors,
            "normalize_alignment": self.normalize_alignment,
            "remove_layout_hacks": self.remove_layout_hacks,
            "strip_inline_styles": self.strip_inline_styles,
            "prune_empty_stylesheets": self.prune_empty_stylesheets,
        }

    @classmethod
    def from_dict(cls, data: Any) -> CssOptions:
        obj = _ensure_dict(data, "CssOptions")
        defaults = cls()
        allowed = frozenset(defaults.to_dict().keys())
        _check_keys(obj, allowed, "CssOptions")
        kwargs = {
            key: _parse_bool(obj.get(key, getattr(defaults, key)), f"css.{key}") for key in allowed
        }
        return cls(**kwargs)


@dataclass
class DomOptions:
    """XHTML repair, DOM cleanup, table, and footnote options."""

    repair_xhtml: bool = True
    strip_unnecessary_attrs: bool = True
    unwrap_redundant_spans: bool = True
    clean_kepub_spans: bool = True
    strip_comments: bool = True
    minify_xhtml: bool = True
    chapter_page_breaks: bool = False
    strip_scripts_and_media: bool = True
    strip_adobe_xpgt: bool = True
    linearize_tables: bool = True
    normalize_footnotes: bool = True

    def __post_init__(self) -> None:
        for attr in (
            "repair_xhtml",
            "strip_unnecessary_attrs",
            "unwrap_redundant_spans",
            "clean_kepub_spans",
            "strip_comments",
            "minify_xhtml",
            "chapter_page_breaks",
            "strip_scripts_and_media",
            "strip_adobe_xpgt",
            "linearize_tables",
            "normalize_footnotes",
        ):
            _parse_bool(getattr(self, attr), f"dom.{attr}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "repair_xhtml": self.repair_xhtml,
            "strip_unnecessary_attrs": self.strip_unnecessary_attrs,
            "unwrap_redundant_spans": self.unwrap_redundant_spans,
            "clean_kepub_spans": self.clean_kepub_spans,
            "strip_comments": self.strip_comments,
            "minify_xhtml": self.minify_xhtml,
            "chapter_page_breaks": self.chapter_page_breaks,
            "strip_scripts_and_media": self.strip_scripts_and_media,
            "strip_adobe_xpgt": self.strip_adobe_xpgt,
            "linearize_tables": self.linearize_tables,
            "normalize_footnotes": self.normalize_footnotes,
        }

    @classmethod
    def from_dict(cls, data: Any) -> DomOptions:
        obj = _ensure_dict(data, "DomOptions")
        defaults = cls()
        allowed = frozenset(defaults.to_dict().keys())
        _check_keys(obj, allowed, "DomOptions")
        kwargs = {
            key: _parse_bool(obj.get(key, getattr(defaults, key)), f"dom.{key}") for key in allowed
        }
        return cls(**kwargs)


@dataclass
class StructureOptions:
    """Chapter splitting, TOC sync, language normalization, and ZIP storage options."""

    split_large_chapters: bool = True
    chapter_max_kb: int | None = None
    sync_toc_epub2_and_epub3: bool = True
    repair_broken_toc: bool = True
    normalize_language: bool = True
    default_language: str | None = None
    store_compressed_media_uncompressed: bool = True

    def __post_init__(self) -> None:
        _parse_bool(self.split_large_chapters, "structure.split_large_chapters")
        _parse_optional_int(self.chapter_max_kb, "structure.chapter_max_kb", min_value=10)
        _parse_bool(self.sync_toc_epub2_and_epub3, "structure.sync_toc_epub2_and_epub3")
        _parse_bool(self.repair_broken_toc, "structure.repair_broken_toc")
        _parse_bool(self.normalize_language, "structure.normalize_language")
        _parse_optional_str(self.default_language, "structure.default_language")
        _parse_bool(
            self.store_compressed_media_uncompressed,
            "structure.store_compressed_media_uncompressed",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "split_large_chapters": self.split_large_chapters,
            "chapter_max_kb": self.chapter_max_kb,
            "sync_toc_epub2_and_epub3": self.sync_toc_epub2_and_epub3,
            "repair_broken_toc": self.repair_broken_toc,
            "normalize_language": self.normalize_language,
            "default_language": self.default_language,
            "store_compressed_media_uncompressed": self.store_compressed_media_uncompressed,
        }

    @classmethod
    def from_dict(cls, data: Any) -> StructureOptions:
        obj = _ensure_dict(data, "StructureOptions")
        defaults = cls()
        allowed = frozenset(defaults.to_dict().keys())
        _check_keys(obj, allowed, "StructureOptions")
        return cls(
            split_large_chapters=_parse_bool(
                obj.get("split_large_chapters", defaults.split_large_chapters),
                "structure.split_large_chapters",
            ),
            chapter_max_kb=_parse_optional_int(
                obj.get("chapter_max_kb", defaults.chapter_max_kb),
                "structure.chapter_max_kb",
                min_value=10,
            ),
            sync_toc_epub2_and_epub3=_parse_bool(
                obj.get("sync_toc_epub2_and_epub3", defaults.sync_toc_epub2_and_epub3),
                "structure.sync_toc_epub2_and_epub3",
            ),
            repair_broken_toc=_parse_bool(
                obj.get("repair_broken_toc", defaults.repair_broken_toc),
                "structure.repair_broken_toc",
            ),
            normalize_language=_parse_bool(
                obj.get("normalize_language", defaults.normalize_language),
                "structure.normalize_language",
            ),
            default_language=_parse_optional_str(
                obj.get("default_language", defaults.default_language),
                "structure.default_language",
            ),
            store_compressed_media_uncompressed=_parse_bool(
                obj.get(
                    "store_compressed_media_uncompressed",
                    defaults.store_compressed_media_uncompressed,
                ),
                "structure.store_compressed_media_uncompressed",
            ),
        )


@dataclass
class TextCleanOptions:
    """Multilingual-safe text cleanup options (typography-preserving defaults)."""

    enabled: bool = True
    fix_encoding: bool = True
    fix_whitespace: bool = True
    fix_ocr_ligatures: bool = True
    fix_punctuation: bool = False
    normalize_quotes: bool = False
    normalize_unicode: bool = True

    def __post_init__(self) -> None:
        for attr in (
            "enabled",
            "fix_encoding",
            "fix_whitespace",
            "fix_ocr_ligatures",
            "fix_punctuation",
            "normalize_quotes",
            "normalize_unicode",
        ):
            _parse_bool(getattr(self, attr), f"text.{attr}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "fix_encoding": self.fix_encoding,
            "fix_whitespace": self.fix_whitespace,
            "fix_ocr_ligatures": self.fix_ocr_ligatures,
            "fix_punctuation": self.fix_punctuation,
            "normalize_quotes": self.normalize_quotes,
            "normalize_unicode": self.normalize_unicode,
        }

    @classmethod
    def from_dict(cls, data: Any) -> TextCleanOptions:
        obj = _ensure_dict(data, "TextCleanOptions")
        defaults = cls()
        allowed = frozenset(defaults.to_dict().keys())
        _check_keys(obj, allowed, "TextCleanOptions")
        kwargs = {
            key: _parse_bool(obj.get(key, getattr(defaults, key)), f"text.{key}") for key in allowed
        }
        return cls(**kwargs)


@dataclass
class MetadataOptions:
    """Metadata cleanup, edits, and output filename formatting options."""

    clean_store_metadata: bool = True
    filename_format: str = "author-title"
    filename_template: str = ""
    edits: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _parse_bool(self.clean_store_metadata, "metadata.clean_store_metadata")
        _parse_str(self.filename_format, "metadata.filename_format")
        if self.filename_format not in VALID_FILENAME_FORMATS:
            valid = ", ".join(sorted(VALID_FILENAME_FORMATS))
            raise ContractValidationError(
                f"Invalid metadata.filename_format={self.filename_format!r}; "
                f"expected one of: {valid}"
            )
        _parse_str(self.filename_template, "metadata.filename_template")
        if not isinstance(self.edits, dict):
            raise ContractValidationError("metadata.edits must be a JSON object of string pairs")
        unknown_edits = sorted(set(self.edits.keys()) - VALID_METADATA_EDIT_KEYS)
        if unknown_edits:
            raise ContractValidationError(
                f"metadata.edits received unknown key(s): {', '.join(unknown_edits)}"
            )
        for key, value in self.edits.items():
            _parse_str(key, "metadata.edits key")
            _parse_str(value, f"metadata.edits[{key!r}]")

    def to_dict(self) -> dict[str, Any]:
        return {
            "clean_store_metadata": self.clean_store_metadata,
            "filename_format": self.filename_format,
            "filename_template": self.filename_template,
            "edits": dict(self.edits),
        }

    @classmethod
    def from_dict(cls, data: Any) -> MetadataOptions:
        obj = _ensure_dict(data, "MetadataOptions")
        defaults = cls()
        allowed = frozenset(defaults.to_dict().keys())
        _check_keys(obj, allowed, "MetadataOptions")
        raw_edits = obj.get("edits", {})
        edits_dict = _ensure_dict(raw_edits, "metadata.edits")
        parsed_edits = {k: _parse_str(v, f"metadata.edits[{k!r}]") for k, v in edits_dict.items()}
        return cls(
            clean_store_metadata=_parse_bool(
                obj.get("clean_store_metadata", defaults.clean_store_metadata),
                "metadata.clean_store_metadata",
            ),
            filename_format=_parse_str(
                obj.get("filename_format", defaults.filename_format),
                "metadata.filename_format",
            ),
            filename_template=_parse_str(
                obj.get("filename_template", defaults.filename_template),
                "metadata.filename_template",
            ),
            edits=parsed_edits,
        )


@dataclass
class ProcessingOptions:
    """Top-level processing configuration passed to the engine pipeline."""

    device: DeviceId = DeviceId.X4_CLASSIC
    firmware: FirmwareTarget = FirmwareTarget.CROSSPOINT
    preset: PresetId = PresetId.CROSSPOINT_BALANCED
    images: ImageOptions = field(default_factory=ImageOptions)
    css: CssOptions = field(default_factory=CssOptions)
    dom: DomOptions = field(default_factory=DomOptions)
    structure: StructureOptions = field(default_factory=StructureOptions)
    text: TextCleanOptions = field(default_factory=TextCleanOptions)
    metadata: MetadataOptions = field(default_factory=MetadataOptions)
    original_filename: str = ""

    def __post_init__(self) -> None:
        self.device = _parse_enum(self.device, DeviceId, "device")
        self.firmware = _parse_enum(self.firmware, FirmwareTarget, "firmware")
        self.preset = _parse_enum(self.preset, PresetId, "preset")
        if not isinstance(self.images, ImageOptions):
            raise ContractValidationError("images must be an ImageOptions instance")
        if not isinstance(self.css, CssOptions):
            raise ContractValidationError("css must be a CssOptions instance")
        if not isinstance(self.dom, DomOptions):
            raise ContractValidationError("dom must be a DomOptions instance")
        if not isinstance(self.structure, StructureOptions):
            raise ContractValidationError("structure must be a StructureOptions instance")
        if not isinstance(self.text, TextCleanOptions):
            raise ContractValidationError("text must be a TextCleanOptions instance")
        if not isinstance(self.metadata, MetadataOptions):
            raise ContractValidationError("metadata must be a MetadataOptions instance")
        _parse_str(self.original_filename, "original_filename")

    def to_dict(self) -> dict[str, Any]:
        return {
            "device": self.device.value,
            "firmware": self.firmware.value,
            "preset": self.preset.value,
            "images": self.images.to_dict(),
            "css": self.css.to_dict(),
            "dom": self.dom.to_dict(),
            "structure": self.structure.to_dict(),
            "text": self.text.to_dict(),
            "metadata": self.metadata.to_dict(),
            "original_filename": self.original_filename,
        }

    @classmethod
    def from_dict(cls, data: Any) -> ProcessingOptions:
        obj = _ensure_dict(data, "ProcessingOptions")
        defaults = cls()
        allowed = frozenset(defaults.to_dict().keys())
        _check_keys(obj, allowed, "ProcessingOptions")
        return cls(
            device=_parse_enum(obj.get("device", defaults.device), DeviceId, "device"),
            firmware=_parse_enum(
                obj.get("firmware", defaults.firmware), FirmwareTarget, "firmware"
            ),
            preset=_parse_enum(obj.get("preset", defaults.preset), PresetId, "preset"),
            images=(ImageOptions.from_dict(obj["images"]) if "images" in obj else ImageOptions()),
            css=CssOptions.from_dict(obj["css"]) if "css" in obj else CssOptions(),
            dom=DomOptions.from_dict(obj["dom"]) if "dom" in obj else DomOptions(),
            structure=(
                StructureOptions.from_dict(obj["structure"])
                if "structure" in obj
                else StructureOptions()
            ),
            text=TextCleanOptions.from_dict(obj["text"]) if "text" in obj else TextCleanOptions(),
            metadata=(
                MetadataOptions.from_dict(obj["metadata"])
                if "metadata" in obj
                else MetadataOptions()
            ),
            original_filename=_parse_str(
                obj.get("original_filename", defaults.original_filename), "original_filename"
            ),
        )


@dataclass
class BookMetadata:
    """Snapshot of EPUB bibliographic metadata and cover preview."""

    title: str | None = None
    author: str | None = None
    series: str | None = None
    series_index: str | None = None
    year: str | None = None
    language: str | None = None
    cover_href: str | None = None
    cover_data_b64: str | None = None

    def __post_init__(self) -> None:
        for attr in (
            "title",
            "author",
            "series",
            "series_index",
            "year",
            "language",
            "cover_href",
            "cover_data_b64",
        ):
            _parse_optional_str(getattr(self, attr), f"metadata.{attr}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "author": self.author,
            "series": self.series,
            "series_index": self.series_index,
            "year": self.year,
            "language": self.language,
            "cover_href": self.cover_href,
            "cover_data_b64": self.cover_data_b64,
        }

    @classmethod
    def from_dict(cls, data: Any) -> BookMetadata:
        obj = _ensure_dict(data, "BookMetadata")
        defaults = cls()
        allowed = frozenset(defaults.to_dict().keys())
        _check_keys(obj, allowed, "BookMetadata")
        kwargs = {key: _parse_optional_str(obj.get(key), f"metadata.{key}") for key in allowed}
        return cls(**kwargs)


@dataclass
class BookDiagnostics:
    """Structural diagnostics computed during EPUB pre-flight inspection."""

    chapter_count: int = 0
    max_chapter_kb: float = 0.0
    image_count: int = 0
    font_count: int = 0
    has_toc_ncx: bool = False
    has_nav_xhtml: bool = False

    def __post_init__(self) -> None:
        _parse_int(self.chapter_count, "diagnostics.chapter_count", min_value=0)
        self.max_chapter_kb = _parse_float(
            self.max_chapter_kb, "diagnostics.max_chapter_kb", min_value=0.0
        )
        _parse_int(self.image_count, "diagnostics.image_count", min_value=0)
        _parse_int(self.font_count, "diagnostics.font_count", min_value=0)
        _parse_bool(self.has_toc_ncx, "diagnostics.has_toc_ncx")
        _parse_bool(self.has_nav_xhtml, "diagnostics.has_nav_xhtml")

    def to_dict(self) -> dict[str, Any]:
        return {
            "chapter_count": self.chapter_count,
            "max_chapter_kb": self.max_chapter_kb,
            "image_count": self.image_count,
            "font_count": self.font_count,
            "has_toc_ncx": self.has_toc_ncx,
            "has_nav_xhtml": self.has_nav_xhtml,
        }

    @classmethod
    def from_dict(cls, data: Any) -> BookDiagnostics:
        obj = _ensure_dict(data, "BookDiagnostics")
        defaults = cls()
        allowed = frozenset(defaults.to_dict().keys())
        _check_keys(obj, allowed, "BookDiagnostics")
        return cls(
            chapter_count=_parse_int(
                obj.get("chapter_count", 0), "diagnostics.chapter_count", min_value=0
            ),
            max_chapter_kb=_parse_float(
                obj.get("max_chapter_kb", 0.0), "diagnostics.max_chapter_kb", min_value=0.0
            ),
            image_count=_parse_int(
                obj.get("image_count", 0), "diagnostics.image_count", min_value=0
            ),
            font_count=_parse_int(obj.get("font_count", 0), "diagnostics.font_count", min_value=0),
            has_toc_ncx=_parse_bool(obj.get("has_toc_ncx", False), "diagnostics.has_toc_ncx"),
            has_nav_xhtml=_parse_bool(obj.get("has_nav_xhtml", False), "diagnostics.has_nav_xhtml"),
        )


@dataclass
class InspectionResult:
    """Result of inspecting an EPUB archive without mutating it."""

    filename: str
    file_size: int
    is_kepub: bool = False
    has_drm: bool = False
    metadata: BookMetadata = field(default_factory=BookMetadata)
    diagnostics: BookDiagnostics = field(default_factory=BookDiagnostics)
    error_code: ErrorCode = ErrorCode.OK
    error_message: str | None = None

    def __post_init__(self) -> None:
        _parse_str(self.filename, "filename")
        _parse_int(self.file_size, "file_size", min_value=0)
        _parse_bool(self.is_kepub, "is_kepub")
        _parse_bool(self.has_drm, "has_drm")
        if not isinstance(self.metadata, BookMetadata):
            raise ContractValidationError("metadata must be a BookMetadata instance")
        if not isinstance(self.diagnostics, BookDiagnostics):
            raise ContractValidationError("diagnostics must be a BookDiagnostics instance")
        self.error_code = _parse_enum(self.error_code, ErrorCode, "error_code")
        _parse_optional_str(self.error_message, "error_message")

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "file_size": self.file_size,
            "is_kepub": self.is_kepub,
            "has_drm": self.has_drm,
            "metadata": self.metadata.to_dict(),
            "diagnostics": self.diagnostics.to_dict(),
            "error_code": self.error_code.value,
            "error_message": self.error_message,
        }

    @classmethod
    def from_dict(cls, data: Any) -> InspectionResult:
        obj = _ensure_dict(data, "InspectionResult")
        allowed = frozenset(
            {
                "filename",
                "file_size",
                "is_kepub",
                "has_drm",
                "metadata",
                "diagnostics",
                "error_code",
                "error_message",
            }
        )
        _check_keys(obj, allowed, "InspectionResult", required=frozenset({"filename", "file_size"}))
        return cls(
            filename=_parse_str(obj["filename"], "filename"),
            file_size=_parse_int(obj["file_size"], "file_size", min_value=0),
            is_kepub=_parse_bool(obj.get("is_kepub", False), "is_kepub"),
            has_drm=_parse_bool(obj.get("has_drm", False), "has_drm"),
            metadata=(
                BookMetadata.from_dict(obj["metadata"]) if "metadata" in obj else BookMetadata()
            ),
            diagnostics=(
                BookDiagnostics.from_dict(obj["diagnostics"])
                if "diagnostics" in obj
                else BookDiagnostics()
            ),
            error_code=_parse_enum(obj.get("error_code", ErrorCode.OK), ErrorCode, "error_code"),
            error_message=_parse_optional_str(obj.get("error_message"), "error_message"),
        )


@dataclass(frozen=True)
class ProgressEvent:
    """Typed progress update emitted during pipeline execution."""

    step_id: str
    percent: int
    message: str

    def __post_init__(self) -> None:
        if not isinstance(self.step_id, str) or not self.step_id.strip():
            raise ContractValidationError("ProgressEvent.step_id must be a non-empty string")
        _parse_int(self.percent, "percent", min_value=0, max_value=100)
        _parse_str(self.message, "message")

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "percent": self.percent,
            "message": self.message,
        }

    @classmethod
    def from_dict(cls, data: Any) -> ProgressEvent:
        obj = _ensure_dict(data, "ProgressEvent")
        allowed = frozenset({"step_id", "percent", "message"})
        _check_keys(obj, allowed, "ProgressEvent", required=allowed)
        return cls(
            step_id=_parse_str(obj["step_id"], "step_id"),
            percent=_parse_int(obj["percent"], "percent", min_value=0, max_value=100),
            message=_parse_str(obj["message"], "message"),
        )


@dataclass
class TextFixStats:
    """Granular counters for text cleanup operations."""

    encoding_fixes: int = 0
    whitespace_fixes: int = 0
    ligature_fixes: int = 0
    punctuation_fixes: int = 0
    quote_fixes: int = 0
    unicode_normalizations: int = 0

    def __post_init__(self) -> None:
        for attr in (
            "encoding_fixes",
            "whitespace_fixes",
            "ligature_fixes",
            "punctuation_fixes",
            "quote_fixes",
            "unicode_normalizations",
        ):
            _parse_int(getattr(self, attr), f"text_fixes.{attr}", min_value=0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "encoding_fixes": self.encoding_fixes,
            "whitespace_fixes": self.whitespace_fixes,
            "ligature_fixes": self.ligature_fixes,
            "punctuation_fixes": self.punctuation_fixes,
            "quote_fixes": self.quote_fixes,
            "unicode_normalizations": self.unicode_normalizations,
        }

    @classmethod
    def from_dict(cls, data: Any) -> TextFixStats:
        obj = _ensure_dict(data, "TextFixStats")
        defaults = cls()
        allowed = frozenset(defaults.to_dict().keys())
        _check_keys(obj, allowed, "TextFixStats")
        kwargs = {
            key: _parse_int(obj.get(key, 0), f"text_fixes.{key}", min_value=0) for key in allowed
        }
        return cls(**kwargs)


@dataclass
class OptimizationStats:
    """Typed transform counters included in an OptimizationReport."""

    images_converted: int = 0
    images_skipped: int = 0
    images_stripped: int = 0
    images_split: int = 0
    orphan_images_removed: int = 0
    inline_svgs_processed: int = 0
    fonts_removed: int = 0
    css_rules_pruned: int = 0
    css_properties_pruned: int = 0
    css_files_pruned: int = 0
    chapters_split: int = 0
    spans_unwrapped: int = 0
    scripts_media_removed: int = 0
    tables_linearized: int = 0
    footnotes_normalized: int = 0
    toc_status: str = "unchanged"
    toc_repaired_links: int = 0
    metadata_items_stripped: int = 0
    cover_generated: bool = False
    cover_registered: bool = False
    text_fixes: TextFixStats = field(default_factory=TextFixStats)
    zip_stored_media_count: int = 0

    def __post_init__(self) -> None:
        int_attrs = (
            "images_converted",
            "images_skipped",
            "images_stripped",
            "images_split",
            "orphan_images_removed",
            "inline_svgs_processed",
            "fonts_removed",
            "css_rules_pruned",
            "css_properties_pruned",
            "css_files_pruned",
            "chapters_split",
            "spans_unwrapped",
            "scripts_media_removed",
            "tables_linearized",
            "footnotes_normalized",
            "toc_repaired_links",
            "metadata_items_stripped",
            "zip_stored_media_count",
        )
        for attr in int_attrs:
            _parse_int(getattr(self, attr), f"stats.{attr}", min_value=0)
        _parse_str(self.toc_status, "stats.toc_status")
        _parse_bool(self.cover_generated, "stats.cover_generated")
        _parse_bool(self.cover_registered, "stats.cover_registered")
        if not isinstance(self.text_fixes, TextFixStats):
            raise ContractValidationError("stats.text_fixes must be a TextFixStats instance")

    def to_dict(self) -> dict[str, Any]:
        return {
            "images_converted": self.images_converted,
            "images_skipped": self.images_skipped,
            "images_stripped": self.images_stripped,
            "images_split": self.images_split,
            "orphan_images_removed": self.orphan_images_removed,
            "inline_svgs_processed": self.inline_svgs_processed,
            "fonts_removed": self.fonts_removed,
            "css_rules_pruned": self.css_rules_pruned,
            "css_properties_pruned": self.css_properties_pruned,
            "css_files_pruned": self.css_files_pruned,
            "chapters_split": self.chapters_split,
            "spans_unwrapped": self.spans_unwrapped,
            "scripts_media_removed": self.scripts_media_removed,
            "tables_linearized": self.tables_linearized,
            "footnotes_normalized": self.footnotes_normalized,
            "toc_status": self.toc_status,
            "toc_repaired_links": self.toc_repaired_links,
            "metadata_items_stripped": self.metadata_items_stripped,
            "cover_generated": self.cover_generated,
            "cover_registered": self.cover_registered,
            "text_fixes": self.text_fixes.to_dict(),
            "zip_stored_media_count": self.zip_stored_media_count,
        }

    @classmethod
    def from_dict(cls, data: Any) -> OptimizationStats:
        obj = _ensure_dict(data, "OptimizationStats")
        defaults = cls()
        allowed = frozenset(defaults.to_dict().keys())
        _check_keys(obj, allowed, "OptimizationStats")
        return cls(
            images_converted=_parse_int(
                obj.get("images_converted", 0), "stats.images_converted", min_value=0
            ),
            images_skipped=_parse_int(
                obj.get("images_skipped", 0), "stats.images_skipped", min_value=0
            ),
            images_stripped=_parse_int(
                obj.get("images_stripped", 0), "stats.images_stripped", min_value=0
            ),
            images_split=_parse_int(obj.get("images_split", 0), "stats.images_split", min_value=0),
            orphan_images_removed=_parse_int(
                obj.get("orphan_images_removed", 0), "stats.orphan_images_removed", min_value=0
            ),
            inline_svgs_processed=_parse_int(
                obj.get("inline_svgs_processed", 0), "stats.inline_svgs_processed", min_value=0
            ),
            fonts_removed=_parse_int(
                obj.get("fonts_removed", 0), "stats.fonts_removed", min_value=0
            ),
            css_rules_pruned=_parse_int(
                obj.get("css_rules_pruned", 0), "stats.css_rules_pruned", min_value=0
            ),
            css_properties_pruned=_parse_int(
                obj.get("css_properties_pruned", 0), "stats.css_properties_pruned", min_value=0
            ),
            css_files_pruned=_parse_int(
                obj.get("css_files_pruned", 0), "stats.css_files_pruned", min_value=0
            ),
            chapters_split=_parse_int(
                obj.get("chapters_split", 0), "stats.chapters_split", min_value=0
            ),
            spans_unwrapped=_parse_int(
                obj.get("spans_unwrapped", 0), "stats.spans_unwrapped", min_value=0
            ),
            scripts_media_removed=_parse_int(
                obj.get("scripts_media_removed", 0), "stats.scripts_media_removed", min_value=0
            ),
            tables_linearized=_parse_int(
                obj.get("tables_linearized", 0), "stats.tables_linearized", min_value=0
            ),
            footnotes_normalized=_parse_int(
                obj.get("footnotes_normalized", 0), "stats.footnotes_normalized", min_value=0
            ),
            toc_status=_parse_str(obj.get("toc_status", "unchanged"), "stats.toc_status"),
            toc_repaired_links=_parse_int(
                obj.get("toc_repaired_links", 0), "stats.toc_repaired_links", min_value=0
            ),
            metadata_items_stripped=_parse_int(
                obj.get("metadata_items_stripped", 0), "stats.metadata_items_stripped", min_value=0
            ),
            cover_generated=_parse_bool(obj.get("cover_generated", False), "stats.cover_generated"),
            cover_registered=_parse_bool(
                obj.get("cover_registered", False), "stats.cover_registered"
            ),
            text_fixes=(
                TextFixStats.from_dict(obj["text_fixes"]) if "text_fixes" in obj else TextFixStats()
            ),
            zip_stored_media_count=_parse_int(
                obj.get("zip_stored_media_count", 0), "stats.zip_stored_media_count", min_value=0
            ),
        )


@dataclass
class OptimizationReport:
    """Final structured report produced by a single EPUB optimization run."""

    success: bool
    error_code: ErrorCode = ErrorCode.OK
    error_message: str | None = None
    original_size: int = 0
    optimized_size: int = 0
    output_filename: str = ""
    stats: OptimizationStats = field(default_factory=OptimizationStats)
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        _parse_bool(self.success, "success")
        self.error_code = _parse_enum(self.error_code, ErrorCode, "error_code")
        _parse_optional_str(self.error_message, "error_message")
        _parse_int(self.original_size, "original_size", min_value=0)
        _parse_int(self.optimized_size, "optimized_size", min_value=0)
        _parse_str(self.output_filename, "output_filename")
        if not isinstance(self.stats, OptimizationStats):
            raise ContractValidationError("stats must be an OptimizationStats instance")
        if not isinstance(self.warnings, list):
            raise ContractValidationError("warnings must be a list of strings")
        for item in self.warnings:
            _parse_str(item, "warnings[]")

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "error_code": self.error_code.value,
            "error_message": self.error_message,
            "original_size": self.original_size,
            "optimized_size": self.optimized_size,
            "output_filename": self.output_filename,
            "stats": self.stats.to_dict(),
            "warnings": list(self.warnings),
        }

    @classmethod
    def from_dict(cls, data: Any) -> OptimizationReport:
        obj = _ensure_dict(data, "OptimizationReport")
        allowed = frozenset(
            {
                "success",
                "error_code",
                "error_message",
                "original_size",
                "optimized_size",
                "output_filename",
                "stats",
                "warnings",
            }
        )
        _check_keys(obj, allowed, "OptimizationReport", required=frozenset({"success"}))
        raw_warnings = obj.get("warnings", [])
        if not isinstance(raw_warnings, list):
            raise ContractValidationError("warnings must be a list of strings")
        warnings = [_parse_str(w, "warnings[]") for w in raw_warnings]
        return cls(
            success=_parse_bool(obj["success"], "success"),
            error_code=_parse_enum(obj.get("error_code", ErrorCode.OK), ErrorCode, "error_code"),
            error_message=_parse_optional_str(obj.get("error_message"), "error_message"),
            original_size=_parse_int(obj.get("original_size", 0), "original_size", min_value=0),
            optimized_size=_parse_int(obj.get("optimized_size", 0), "optimized_size", min_value=0),
            output_filename=_parse_str(obj.get("output_filename", ""), "output_filename"),
            stats=(
                OptimizationStats.from_dict(obj["stats"]) if "stats" in obj else OptimizationStats()
            ),
            warnings=warnings,
        )


@dataclass(frozen=True)
class BatchPlanEntry:
    """Pre-flight planned action for a single input EPUB."""

    input_path: str
    planned_output_path: str
    action: BatchAction

    def __post_init__(self) -> None:
        _parse_str(self.input_path, "input_path")
        _parse_str(self.planned_output_path, "planned_output_path")
        _parse_enum(self.action, BatchAction, "action")

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_path": self.input_path,
            "planned_output_path": self.planned_output_path,
            "action": self.action.value,
        }

    @classmethod
    def from_dict(cls, data: Any) -> BatchPlanEntry:
        obj = _ensure_dict(data, "BatchPlanEntry")
        allowed = frozenset({"input_path", "planned_output_path", "action"})
        _check_keys(obj, allowed, "BatchPlanEntry", required=allowed)
        return cls(
            input_path=_parse_str(obj["input_path"], "input_path"),
            planned_output_path=_parse_str(obj["planned_output_path"], "planned_output_path"),
            action=_parse_enum(obj["action"], BatchAction, "action"),
        )


@dataclass
class BatchPlan:
    """Pre-flight batch execution plan with conflict resolution."""

    policy: ConflictPolicy = ConflictPolicy.FAIL
    entries: list[BatchPlanEntry] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.policy = _parse_enum(self.policy, ConflictPolicy, "policy")
        if not isinstance(self.entries, list):
            raise ContractValidationError("entries must be a list of BatchPlanEntry")
        for entry in self.entries:
            if not isinstance(entry, BatchPlanEntry):
                raise ContractValidationError("entries[] must be BatchPlanEntry instances")

    def to_dict(self) -> dict[str, Any]:
        return {
            "policy": self.policy.value,
            "entries": [entry.to_dict() for entry in self.entries],
        }

    @classmethod
    def from_dict(cls, data: Any) -> BatchPlan:
        obj = _ensure_dict(data, "BatchPlan")
        allowed = frozenset({"policy", "entries"})
        _check_keys(obj, allowed, "BatchPlan")
        raw_entries = obj.get("entries", [])
        if not isinstance(raw_entries, list):
            raise ContractValidationError("BatchPlan.entries must be a list")
        return cls(
            policy=_parse_enum(obj.get("policy", ConflictPolicy.FAIL), ConflictPolicy, "policy"),
            entries=[BatchPlanEntry.from_dict(e) for e in raw_entries],
        )


@dataclass
class BatchItemResult:
    """Execution outcome for one file inside a batch run."""

    input_path: str
    output_path: str | None = None
    action: BatchAction = BatchAction.PROCESS
    success: bool = True
    error_code: ErrorCode = ErrorCode.OK
    error_message: str | None = None
    original_size: int = 0
    optimized_size: int = 0

    def __post_init__(self) -> None:
        _parse_str(self.input_path, "input_path")
        _parse_optional_str(self.output_path, "output_path")
        self.action = _parse_enum(self.action, BatchAction, "action")
        _parse_bool(self.success, "success")
        self.error_code = _parse_enum(self.error_code, ErrorCode, "error_code")
        _parse_optional_str(self.error_message, "error_message")
        _parse_int(self.original_size, "original_size", min_value=0)
        _parse_int(self.optimized_size, "optimized_size", min_value=0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_path": self.input_path,
            "output_path": self.output_path,
            "action": self.action.value,
            "success": self.success,
            "error_code": self.error_code.value,
            "error_message": self.error_message,
            "original_size": self.original_size,
            "optimized_size": self.optimized_size,
        }

    @classmethod
    def from_dict(cls, data: Any) -> BatchItemResult:
        obj = _ensure_dict(data, "BatchItemResult")
        allowed = frozenset(
            {
                "input_path",
                "output_path",
                "action",
                "success",
                "error_code",
                "error_message",
                "original_size",
                "optimized_size",
            }
        )
        _check_keys(obj, allowed, "BatchItemResult", required=frozenset({"input_path"}))
        return cls(
            input_path=_parse_str(obj["input_path"], "input_path"),
            output_path=_parse_optional_str(obj.get("output_path"), "output_path"),
            action=_parse_enum(obj.get("action", BatchAction.PROCESS), BatchAction, "action"),
            success=_parse_bool(obj.get("success", True), "success"),
            error_code=_parse_enum(obj.get("error_code", ErrorCode.OK), ErrorCode, "error_code"),
            error_message=_parse_optional_str(obj.get("error_message"), "error_message"),
            original_size=_parse_int(obj.get("original_size", 0), "original_size", min_value=0),
            optimized_size=_parse_int(obj.get("optimized_size", 0), "optimized_size", min_value=0),
        )


@dataclass
class BatchSummary:
    """Aggregated summary of a batch optimization run."""

    total: int = 0
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0
    total_bytes_saved: int = 0
    results: list[BatchItemResult] = field(default_factory=list)

    def __post_init__(self) -> None:
        _parse_int(self.total, "total", min_value=0)
        _parse_int(self.succeeded, "succeeded", min_value=0)
        _parse_int(self.failed, "failed", min_value=0)
        _parse_int(self.skipped, "skipped", min_value=0)
        _parse_int(self.total_bytes_saved, "total_bytes_saved")
        if not isinstance(self.results, list):
            raise ContractValidationError("results must be a list of BatchItemResult")
        for item in self.results:
            if not isinstance(item, BatchItemResult):
                raise ContractValidationError("results[] must be BatchItemResult instances")

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "succeeded": self.succeeded,
            "failed": self.failed,
            "skipped": self.skipped,
            "total_bytes_saved": self.total_bytes_saved,
            "results": [item.to_dict() for item in self.results],
        }

    @classmethod
    def from_dict(cls, data: Any) -> BatchSummary:
        obj = _ensure_dict(data, "BatchSummary")
        allowed = frozenset(
            {"total", "succeeded", "failed", "skipped", "total_bytes_saved", "results"}
        )
        _check_keys(obj, allowed, "BatchSummary")
        raw_results = obj.get("results", [])
        if not isinstance(raw_results, list):
            raise ContractValidationError("BatchSummary.results must be a list")
        return cls(
            total=_parse_int(obj.get("total", 0), "total", min_value=0),
            succeeded=_parse_int(obj.get("succeeded", 0), "succeeded", min_value=0),
            failed=_parse_int(obj.get("failed", 0), "failed", min_value=0),
            skipped=_parse_int(obj.get("skipped", 0), "skipped", min_value=0),
            total_bytes_saved=_parse_int(obj.get("total_bytes_saved", 0), "total_bytes_saved"),
            results=[BatchItemResult.from_dict(r) for r in raw_results],
        )


__all__ = [
    "VALID_FILENAME_FORMATS",
    "VALID_METADATA_EDIT_KEYS",
    "BatchAction",
    "BatchItemResult",
    "BatchPlan",
    "BatchPlanEntry",
    "BatchSummary",
    "BookDiagnostics",
    "BookMetadata",
    "ConflictPolicy",
    "ContractValidationError",
    "CssOptions",
    "DeviceId",
    "DeviceProfile",
    "DomOptions",
    "ErrorCode",
    "FirmwareTarget",
    "ImageMode",
    "ImageOptions",
    "InspectionResult",
    "MetadataOptions",
    "OptimizationReport",
    "OptimizationStats",
    "PresetId",
    "ProcessingOptions",
    "ProgressEvent",
    "StructureOptions",
    "TextCleanOptions",
    "TextFixStats",
]
