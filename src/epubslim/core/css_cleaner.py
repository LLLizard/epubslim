"""Pure in-memory 4.3-inch e-ink CSS and embedded font sanitization.

Strictly pure domain logic: zero disk I/O, network, subprocess, or stdout/stderr output.
Parses CSS with cssutils (validate=False, loglevel=CRITICAL) so CSS3 multilingual and
modern layout properties are inspected without dropping rules or emitting warnings.
"""

from __future__ import annotations

import logging
import posixpath
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any, Final

import cssutils
from lxml import etree

from epubslim.core.contracts import CssOptions
from epubslim.core.xhtml import local_name

# Silence cssutils global logger so pure domain code never writes to stderr.
cssutils.log.setLevel(logging.CRITICAL)
cssutils.log.enabled = False

FONT_EXTS: Final[frozenset[str]] = frozenset({".ttf", ".otf", ".woff", ".woff2", ".eot"})

FONT_MEDIA_TYPES: Final[frozenset[str]] = frozenset(
    {
        "font/ttf",
        "font/otf",
        "font/woff",
        "font/woff2",
        "font/sfnt",
        "application/font-woff",
        "application/font-woff2",
        "application/vnd.ms-opentype",
        "application/x-font-ttf",
        "application/x-font-truetype",
        "application/x-font-opentype",
        "application/font-sfnt",
        "application/vnd.ms-fontobject",
    }
)

PROTECTED_MULTILINGUAL_PROPS: Final[frozenset[str]] = frozenset(
    {
        "direction",
        "writing-mode",
        "-epub-writing-mode",
        "-webkit-writing-mode",
        "-ms-writing-mode",
        "unicode-bidi",
        "text-orientation",
        "-webkit-text-orientation",
        "-epub-text-orientation",
    }
)

GENERIC_FONT_FAMILIES: Final[frozenset[str]] = frozenset(
    {
        "serif",
        "sans-serif",
        "monospace",
        "cursive",
        "fantasy",
        "system-ui",
        "ui-serif",
        "ui-sans-serif",
        "ui-monospace",
        "ui-rounded",
        "emoji",
        "math",
        "fangsong",
        "inherit",
        "initial",
        "unset",
        "revert",
    }
)

CODE_TAGS: Final[frozenset[str]] = frozenset({"code", "pre", "kbd", "samp", "tt"})

PRESERVE_WIDTH_TAGS: Final[frozenset[str]] = frozenset(
    {"img", "svg", "image", "hr", "table", "figure", "col", "colgroup"}
)

BODY_TEXT_TAGS: Final[frozenset[str]] = frozenset({"html", "body", "p"})

_COLOR_STRIP_PROPS: Final[frozenset[str]] = frozenset(
    {
        "color",
        "background",
        "background-color",
        "background-image",
        "text-shadow",
        "box-shadow",
        "-webkit-box-shadow",
        "-moz-box-shadow",
        "-webkit-text-fill-color",
    }
)

_LAYOUT_HACK_PROPS: Final[frozenset[str]] = frozenset(
    {
        "float",
        "column-count",
        "columns",
        "column-width",
        "column-gap",
        "column-rule",
        "-webkit-column-count",
        "-moz-column-count",
        "-webkit-columns",
        "-moz-columns",
        "widows",
        "orphans",
        "letter-spacing",
        "word-spacing",
    }
)

_STRIPPED_POSITION_VALUES: Final[frozenset[str]] = frozenset(
    {"fixed", "absolute", "sticky", "-webkit-sticky"}
)

_STRIPPED_DISPLAY_VALUES: Final[frozenset[str]] = frozenset(
    {"flex", "inline-flex", "grid", "inline-grid", "-webkit-flex", "-webkit-box"}
)

_WIDTH_PROPS: Final[frozenset[str]] = frozenset({"width", "min-width", "max-width"})

_HORIZONTAL_SPACING_PROPS: Final[frozenset[str]] = frozenset(
    {"margin-left", "margin-right", "padding-left", "padding-right"}
)

_ABSOLUTE_LENGTH_UNITS: Final[frozenset[str]] = frozenset({"px", "pt", "pc", "cm", "mm", "in"})

# Maximum allowed horizontal margin/padding magnitude per unit on 4.3" (480px) screens.
_MAX_HORIZONTAL_BY_UNIT: Final[dict[str, tuple[float, str]]] = {
    "em": (1.5, "1.5em"),
    "rem": (1.5, "1.5rem"),
    "px": (15.0, "15px"),
    "pt": (11.25, "11.25pt"),
    "%": (5.0, "5%"),
    "vw": (5.0, "5vw"),
    "cm": (0.4, "0.4cm"),
    "mm": (4.0, "4mm"),
    "in": (0.16, "0.16in"),
    "pc": (0.94, "0.94pc"),
}

_SYSTEM_FONT_KEYWORDS: Final[frozenset[str]] = frozenset(
    {
        "caption",
        "icon",
        "menu",
        "message-box",
        "small-caption",
        "status-bar",
        "inherit",
        "initial",
        "unset",
        "revert",
    }
)

_FONT_SIZE_KEYWORDS: Final[frozenset[str]] = frozenset(
    {
        "xx-small",
        "x-small",
        "small",
        "medium",
        "large",
        "x-large",
        "xx-large",
        "xxx-large",
        "smaller",
        "larger",
    }
)

_FONT_SIZE_LENGTH_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:0|(?:\d+(?:\.\d+)?|\.\d+)(?:em|rem|ex|ch|px|pt|pc|cm|mm|in|%|vw|vh|vmin|vmax))$",
    re.IGNORECASE,
)

_LENGTH_RE: Final[re.Pattern[str]] = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*([a-z%]+)?\s*$",
    re.IGNORECASE,
)
_PSEUDO_RE: Final[re.Pattern[str]] = re.compile(r":{1,2}[A-Za-z_-][A-Za-z0-9_-]*")
_COMBINATOR_SPLIT_RE: Final[re.Pattern[str]] = re.compile(r"\s*[>+~]\s*|\s+")
_COMPOUND_TOKEN_RE: Final[re.Pattern[str]] = re.compile(r"([.#]?[^\s.#]+)")
_TAG_NAME_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
_CSS_COMMENT_RE: Final[re.Pattern[str]] = re.compile(r"/\*.*?\*/", re.DOTALL)
_SIMPLE_PROP_NAME_RE: Final[re.Pattern[str]] = re.compile(r"^(?:--|-)?[A-Za-z_][A-Za-z0-9_-]*$")
_COMPLEX_DECL_CHARS: Final[frozenset[str]] = frozenset("'\"()\\{}!")

InlineStyleCache = dict[tuple[str, bool, bool, bool], tuple[str | None, int]]


@dataclass(frozen=True)
class DocumentUsage:
    """Used HTML tags, CSS classes, and element IDs collected across an EPUB."""

    tags: frozenset[str] = frozenset()
    classes: frozenset[str] = frozenset()
    ids: frozenset[str] = frozenset()


@dataclass
class CssCleanResult:
    """Result of sanitizing a single CSS stylesheet or embedded <style> block."""

    css_text: str = ""
    is_empty: bool = True
    rules_pruned: int = 0
    properties_pruned: int = 0
    font_face_removed: int = 0


@dataclass
class InlineStyleCleanResult:
    """Result of sanitizing inline style="..." attributes and <style> blocks in one XHTML doc."""

    properties_pruned: int = 0
    attrs_removed: int = 0
    style_blocks_pruned: int = 0
    rules_pruned: int = 0


@dataclass(frozen=True)
class FontPruneResult:
    """Result of pruning embedded font items from an OPF manifest."""

    removed_hrefs: tuple[str, ...] = ()
    removed_count: int = 0


def _make_css_parser() -> cssutils.CSSParser:
    return cssutils.CSSParser(
        loglevel=logging.CRITICAL,
        raiseExceptions=False,
        validate=False,
    )


_CSS_PARSER: Final[cssutils.CSSParser] = _make_css_parser()


def _unquote_percent(value: str) -> str:
    if "%" not in value:
        return value
    raw = bytearray()
    idx = 0
    length = len(value)
    while idx < length:
        if value[idx] == "%" and idx + 2 < length:
            hex_part = value[idx + 1 : idx + 3]
            if all(ch in "0123456789abcdefABCDEF" for ch in hex_part):
                raw.append(int(hex_part, 16))
                idx += 3
                continue
        raw.extend(value[idx].encode("utf-8"))
        idx += 1
    return raw.decode("utf-8", errors="replace")


def _remove_preserving_tail(el: etree._Element) -> None:
    parent = el.getparent()
    if parent is None:
        return
    tail = el.tail or ""
    if tail:
        prev = el.getprevious()
        if prev is not None:
            prev.tail = (prev.tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail
    parent.remove(el)


def collect_document_usage(docs: Sequence[etree._Element]) -> DocumentUsage:
    """Collect all lowercase tag names, CSS classes, and element IDs present in XHTML docs."""
    tags: set[str] = set()
    classes: set[str] = set()
    ids: set[str] = set()

    for doc in docs:
        for el in doc.iter():
            if not isinstance(el.tag, str):
                continue
            lname = local_name(el.tag).lower()
            if lname:
                tags.add(lname)
            raw_cls = el.get("class")
            if raw_cls:
                for token in raw_cls.split():
                    if token:
                        classes.add(token)
            raw_id = (el.get("id") or "").strip()
            if raw_id:
                ids.add(raw_id)

    return DocumentUsage(
        tags=frozenset(tags),
        classes=frozenset(classes),
        ids=frozenset(ids),
    )


def _split_top_level_commas(text: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    paren_depth = 0
    bracket_depth = 0
    in_quote: str | None = None
    escaped = False

    for ch in text:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\":
            buf.append(ch)
            escaped = True
            continue
        if in_quote is not None:
            buf.append(ch)
            if ch == in_quote:
                in_quote = None
            continue
        if ch in ("'", '"'):
            in_quote = ch
            buf.append(ch)
            continue
        if ch == "(":
            paren_depth += 1
            buf.append(ch)
            continue
        if ch == ")" and paren_depth > 0:
            paren_depth -= 1
            buf.append(ch)
            continue
        if ch == "[":
            bracket_depth += 1
            buf.append(ch)
            continue
        if ch == "]" and bracket_depth > 0:
            bracket_depth -= 1
            buf.append(ch)
            continue
        if ch == "," and paren_depth == 0 and bracket_depth == 0:
            part = "".join(buf).strip()
            if part:
                parts.append(part)
            buf.clear()
            continue
        buf.append(ch)

    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _strip_brackets_and_parens(selector: str) -> str:
    """Remove [...] attribute blocks and (...) functional pseudo arguments safely."""
    out: list[str] = []
    paren_depth = 0
    bracket_depth = 0
    in_quote: str | None = None
    escaped = False

    for ch in selector:
        if escaped:
            if paren_depth == 0 and bracket_depth == 0:
                out.append(ch)
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            if paren_depth == 0 and bracket_depth == 0:
                out.append(ch)
            continue
        if in_quote is not None:
            if ch == in_quote:
                in_quote = None
            continue
        if ch in ("'", '"'):
            in_quote = ch
            continue
        if ch == "[":
            bracket_depth += 1
            continue
        if ch == "]" and bracket_depth > 0:
            bracket_depth -= 1
            continue
        if ch == "(":
            paren_depth += 1
            continue
        if ch == ")" and paren_depth > 0:
            paren_depth -= 1
            continue
        if paren_depth == 0 and bracket_depth == 0:
            out.append(ch)

    return "".join(out)


def _selector_compounds(selector: str) -> list[str]:
    no_comments = _CSS_COMMENT_RE.sub("", selector)
    stripped = _strip_brackets_and_parens(no_comments)
    no_pseudos = _PSEUDO_RE.sub("", stripped)
    return [part.strip() for part in _COMBINATOR_SPLIT_RE.split(no_pseudos) if part.strip()]


def _extract_compound_parts(compound: str) -> tuple[str | None, list[str], list[str]]:
    tag: str | None = None
    classes: list[str] = []
    ids: list[str] = []

    for token in _COMPOUND_TOKEN_RE.findall(compound):
        if token.startswith("."):
            cls = token[1:].replace("\\", "")
            if cls:
                classes.append(cls)
        elif token.startswith("#"):
            elem_id = token[1:].replace("\\", "")
            if elem_id:
                ids.append(elem_id)
        else:
            raw_tag = token.rsplit("|", 1)[-1]
            if raw_tag != "*" and _TAG_NAME_RE.match(raw_tag):
                tag = raw_tag.lower()
    return tag, classes, ids


def _selector_matches_usage(selector: str, usage: DocumentUsage) -> bool:
    if not usage.tags:
        return False

    compounds = _selector_compounds(selector)
    if not compounds:
        # Attribute-only or :root / universal selector.
        return True

    for compound in compounds:
        tag, classes, ids = _extract_compound_parts(compound)
        if tag is not None and tag not in usage.tags:
            return False
        if any(cls not in usage.classes for cls in classes):
            return False
        if any(elem_id not in usage.ids for elem_id in ids):
            return False
    return True


def _selector_rightmost_tag(selector: str) -> str | None:
    compounds = _selector_compounds(selector)
    if not compounds:
        return None
    tag, _, _ = _extract_compound_parts(compounds[-1])
    return tag


def _selector_is_universal_or_body_text(selector: str) -> bool:
    compounds = _selector_compounds(selector)
    if not compounds:
        return False
    last = compounds[-1]
    if last == "*":
        return True
    tag, _, _ = _extract_compound_parts(last)
    return tag in BODY_TEXT_TAGS


def _selector_context(selectors: Sequence[str]) -> tuple[bool, bool, bool]:
    """Return (is_code_context, preserve_width, is_body_text_context) for a selector list."""
    tags = [_selector_rightmost_tag(sel) for sel in selectors]
    is_code = any(tag in CODE_TAGS for tag in tags if tag is not None)
    preserve_width = any(tag in PRESERVE_WIDTH_TAGS for tag in tags if tag is not None)
    is_body_text = any(_selector_is_universal_or_body_text(sel) for sel in selectors)
    return is_code, preserve_width, is_body_text


def _unquote_css_string(value: str) -> str:
    stripped = value.strip()
    if len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in ("'", '"'):
        return stripped[1:-1].strip()
    return stripped


def _parse_font_family_tokens(value: str) -> list[str]:
    raw_parts = _split_top_level_commas(value)
    return [_unquote_css_string(part) for part in raw_parts if _unquote_css_string(part)]


def _split_top_level_whitespace(text: str) -> list[tuple[str, int, int]]:
    """Split CSS value on top-level whitespace, returning (token, start, end) spans."""
    tokens: list[tuple[str, int, int]] = []
    start: int | None = None
    paren_depth = 0
    in_quote: str | None = None
    escaped = False

    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            if start is None:
                start = idx
            escaped = True
            continue
        if in_quote is not None:
            if ch == in_quote:
                in_quote = None
            continue
        if ch in ("'", '"'):
            if start is None:
                start = idx
            in_quote = ch
            continue
        if ch == "(":
            if start is None:
                start = idx
            paren_depth += 1
            continue
        if ch == ")" and paren_depth > 0:
            paren_depth -= 1
            continue
        if ch.isspace() and paren_depth == 0:
            if start is not None:
                tokens.append((text[start:idx], start, idx))
                start = None
            continue
        if start is None:
            start = idx

    if start is not None:
        tokens.append((text[start:], start, len(text)))
    return tokens


def _is_font_size_token(token: str) -> bool:
    low = token.lower()
    return low in _FONT_SIZE_KEYWORDS or _FONT_SIZE_LENGTH_RE.match(token) is not None


def _extract_font_shorthand_family(val: str) -> str | None:
    """Extract the trailing <font-family> portion from a CSS `font` shorthand value."""
    tokens = _split_top_level_whitespace(val)
    for idx, (tok, _, end) in enumerate(tokens):
        if "/" in tok:
            left, _, right = tok.partition("/")
            if not _is_font_size_token(left):
                continue
            if right:
                next_idx = idx + 1
            elif idx + 1 < len(tokens):
                next_idx = idx + 2
            else:
                return None
            if next_idx >= len(tokens):
                return None
            return val[tokens[next_idx][1] :].strip()

        if _is_font_size_token(tok):
            next_idx = idx + 1
            if next_idx < len(tokens):
                nxt_tok = tokens[next_idx][0]
                if nxt_tok == "/":
                    next_idx += 2
                elif nxt_tok.startswith("/"):
                    next_idx += 1
            if next_idx >= len(tokens):
                return None
            family_str = val[tokens[next_idx][1] :].strip()
            return family_str or None
        _ = end
    return None


def _sanitize_font_family_value(
    value: str,
    *,
    is_code_context: bool,
    kept_font_families: frozenset[str],
) -> tuple[str | None, bool]:
    """Return (new_value_or_None_to_strip, was_modified)."""
    tokens = _parse_font_family_tokens(value)
    if not tokens:
        return None, True

    lowered = [tok.lower() for tok in tokens]
    has_custom = any(
        tok not in GENERIC_FONT_FAMILIES and tok not in kept_font_families for tok in lowered
    )
    if not has_custom:
        return value, False

    if is_code_context or "monospace" in lowered:
        if lowered == ["monospace"]:
            return value, False
        return "monospace", True

    return None, True


def _is_zero_opacity(value: str) -> bool:
    cleaned = value.strip().lower()
    if cleaned.endswith("%"):
        try:
            return float(cleaned[:-1]) == 0.0
        except ValueError:
            return False
    try:
        return float(cleaned) == 0.0
    except ValueError:
        return False


def _parse_length(token: str) -> tuple[float, str] | None:
    match = _LENGTH_RE.match(token)
    if match is None:
        return None
    num = float(match.group(1))
    unit = (match.group(2) or "").lower()
    return num, unit


def _is_excessive_horizontal_length(token: str) -> tuple[bool, str]:
    """Check if a horizontal margin/padding token exceeds 4.3-inch bounds and return clamped str."""
    parsed = _parse_length(token)
    if parsed is None:
        return False, token
    num, unit = parsed
    if num == 0.0:
        return False, token
    limit_spec = _MAX_HORIZONTAL_BY_UNIT.get(unit)
    if limit_spec is None:
        return False, token
    max_abs, max_str = limit_spec
    if abs(num) > max_abs:
        clamped = f"-{max_str}" if num < 0 else max_str
        return True, clamped
    return False, token


def _clamp_box_shorthand_horizontal(value: str) -> tuple[str, bool]:
    """Clamp left/right components of shorthand margin/padding while preserving vertical values."""
    tokens = value.split()
    if len(tokens) not in (1, 2, 3, 4):
        return value, False

    if len(tokens) == 1:
        top = right = bottom = left = tokens[0]
    elif len(tokens) == 2:
        top, right = tokens
        bottom, left = top, right
    elif len(tokens) == 3:
        top, right, bottom = tokens
        left = right
    else:
        top, right, bottom, left = tokens

    right_excess, new_right = _is_excessive_horizontal_length(right)
    left_excess, new_left = _is_excessive_horizontal_length(left)
    if not right_excess and not left_excess:
        return value, False

    if top == bottom and new_right == new_left:
        if top == new_right:
            return top, True
        return f"{top} {new_right}", True
    if new_right == new_left:
        return f"{top} {new_right} {bottom}", True
    return f"{top} {new_right} {bottom} {new_left}", True


def _has_absolute_length_unit(value: str) -> bool:
    parsed = _parse_length(value)
    if parsed is None:
        return False
    _, unit = parsed
    return unit in _ABSOLUTE_LENGTH_UNITS


def _sanitize_property(
    name: str,
    value: str,
    priority: str,
    options: CssOptions,
    *,
    is_code_context: bool,
    preserve_width: bool,
    is_body_text_context: bool,
    kept_font_families: frozenset[str],
) -> tuple[str | None, str | None, bool]:
    """Sanitize a single CSS property.

    Returns (out_name, out_value, pruned_or_modified). When out_name is None, strip the property.
    """
    prop = name.strip().lower()
    val = " ".join(value.strip().split())
    if not prop or not val:
        return None, None, True

    # Always preserve multilingual RTL/vertical layout properties.
    if prop in PROTECTED_MULTILINGUAL_PROPS:
        return prop, val, False

    # Dangling custom font-family stripping.
    if options.strip_dangling_font_families:
        if prop == "font-family":
            new_val, changed = _sanitize_font_family_value(
                val,
                is_code_context=is_code_context,
                kept_font_families=kept_font_families,
            )
            if new_val is None:
                return None, None, True
            return prop, new_val, changed
        if prop == "font":
            low = val.lower()
            if low in _SYSTEM_FONT_KEYWORDS:
                return prop, val, False
            family_part = _extract_font_shorthand_family(val)
            if family_part is not None:
                new_family, changed = _sanitize_font_family_value(
                    family_part,
                    is_code_context=is_code_context,
                    kept_font_families=kept_font_families,
                )
                if not changed:
                    return prop, val, False
                if new_family == "monospace":
                    return "font-family", "monospace", True
                return None, None, True
            if is_code_context or "monospace" in low:
                return "font-family", "monospace", True
            if options.remove_embedded_fonts:
                return None, None, True

    if not options.sanitize_for_small_screen:
        return prop, val, False

    # Colors, backgrounds, shadows, and non-transparent opacity.
    if options.strip_colors:
        if prop in _COLOR_STRIP_PROPS:
            return None, None, True
        if prop == "opacity" and not _is_zero_opacity(val):
            return None, None, True

    # Strip forced justify alignment; preserve center/right/left.
    if (
        options.normalize_alignment
        and prop in {"text-align", "text-align-last"}
        and val.lower() in {"justify", "justify-all"}
    ):
        return None, None, True

    # Layout hacks incompatible with 4.3" reflowable e-ink rendering.
    if options.remove_layout_hacks:
        if prop in _LAYOUT_HACK_PROPS:
            return None, None, True
        if prop == "position" and val.lower() in _STRIPPED_POSITION_VALUES:
            return None, None, True
        if prop == "display" and val.lower() in _STRIPPED_DISPLAY_VALUES:
            return None, None, True

    # Strip widths on text blocks (keep on replaced/media elements like img/svg/hr/table).
    if prop in _WIDTH_PROPS and not preserve_width:
        return None, None, True

    # Strip excessive standalone horizontal margin/padding; clamp shorthand horizontal values.
    if prop in _HORIZONTAL_SPACING_PROPS:
        is_excessive, _ = _is_excessive_horizontal_length(val)
        if is_excessive:
            return None, None, True
    elif prop in {"margin", "padding"}:
        new_box, changed = _clamp_box_shorthand_horizontal(val)
        if changed:
            return prop, new_box, True

    # Strip rigid line-height (absolute units anywhere, or rigid values on body/p).
    if prop == "line-height" and (_has_absolute_length_unit(val) or is_body_text_context):
        return None, None, True

    # Strip absolute px/pt font-size on body/p (preserve relative em/% and heading sizes).
    if prop == "font-size" and is_body_text_context and _has_absolute_length_unit(val):
        return None, None, True

    _ = priority  # Priority (!important) is preserved by caller when property is kept.
    return prop, val, False


def _sanitize_style_declaration(
    style_decl: Any,
    options: CssOptions,
    *,
    is_code_context: bool,
    preserve_width: bool,
    is_body_text_context: bool,
    kept_font_families: frozenset[str],
) -> tuple[list[str], int]:
    kept_decls: list[str] = []
    pruned = 0

    for prop_obj in style_decl.getProperties(all=True):
        out_name, out_val, changed = _sanitize_property(
            str(prop_obj.name),
            str(prop_obj.value),
            str(prop_obj.priority or ""),
            options,
            is_code_context=is_code_context,
            preserve_width=preserve_width,
            is_body_text_context=is_body_text_context,
            kept_font_families=kept_font_families,
        )
        if changed:
            pruned += 1
        if out_name is not None and out_val is not None:
            prio = str(prop_obj.priority or "").strip()
            suffix = f" !{prio}" if prio else ""
            kept_decls.append(f"{out_name}:{out_val}{suffix}")

    return kept_decls, pruned


def _parse_simple_declarations(raw_css: str) -> list[tuple[str, str]] | None:
    """Fast-path parser for plain `prop: val; ...` blocks without quotes/parens/comments/!."""
    if "/*" in raw_css or any(ch in _COMPLEX_DECL_CHARS for ch in raw_css):
        return None

    decls: list[tuple[str, str]] = []
    for chunk in raw_css.split(";"):
        part = chunk.strip()
        if not part:
            continue
        if ":" not in part:
            return None
        raw_name, _, raw_val = part.partition(":")
        name = raw_name.strip()
        val = raw_val.strip()
        if not name or not val or _SIMPLE_PROP_NAME_RE.match(name) is None:
            return None
        decls.append((name, val))
    return decls


def _sanitize_raw_declaration(
    raw_css: str,
    options: CssOptions,
    *,
    is_code_context: bool,
    preserve_width: bool,
    is_body_text_context: bool,
    kept_font_families: frozenset[str],
) -> tuple[list[str], int]:
    """Sanitize a declaration block using pure-Python fast-path, falling back to cssutils."""
    simple_decls = _parse_simple_declarations(raw_css)
    if simple_decls is not None:
        kept_decls: list[str] = []
        pruned = 0
        for raw_name, raw_val in simple_decls:
            out_name, out_val, changed = _sanitize_property(
                raw_name,
                raw_val,
                "",
                options,
                is_code_context=is_code_context,
                preserve_width=preserve_width,
                is_body_text_context=is_body_text_context,
                kept_font_families=kept_font_families,
            )
            if changed:
                pruned += 1
            if out_name is not None and out_val is not None:
                kept_decls.append(f"{out_name}:{out_val}")
        return kept_decls, pruned

    decl = _CSS_PARSER.parseStyle(raw_css)
    return _sanitize_style_declaration(
        decl,
        options,
        is_code_context=is_code_context,
        preserve_width=preserve_width,
        is_body_text_context=is_body_text_context,
        kept_font_families=kept_font_families,
    )


def _strip_css_comments(css_text: str) -> str | None:
    """Strip CSS /* ... */ comments outside quoted strings; return None on unclosed constructs."""
    if "/*" not in css_text:
        return css_text

    out: list[str] = []
    idx = 0
    length = len(css_text)
    in_quote: str | None = None
    escaped = False

    while idx < length:
        ch = css_text[idx]
        if escaped:
            out.append(ch)
            escaped = False
            idx += 1
            continue
        if ch == "\\":
            out.append(ch)
            escaped = True
            idx += 1
            continue
        if in_quote is not None:
            out.append(ch)
            if ch == in_quote:
                in_quote = None
            idx += 1
            continue
        if ch in ("'", '"'):
            in_quote = ch
            out.append(ch)
            idx += 1
            continue
        if ch == "/" and idx + 1 < length and css_text[idx + 1] == "*":
            end_idx = css_text.find("*/", idx + 2)
            if end_idx == -1:
                return None
            out.append(" ")
            idx = end_idx + 2
            continue
        out.append(ch)
        idx += 1

    if in_quote is not None or escaped:
        return None
    return "".join(out)


def _scan_css_blocks(css_text: str) -> list[tuple[str, str, str | None]] | None:
    """Scan comment-free CSS into top-level at-statements and balanced { ... } blocks."""
    items: list[tuple[str, str, str | None]] = []
    length = len(css_text)
    idx = 0

    while idx < length:
        while idx < length and css_text[idx].isspace():
            idx += 1
        if idx >= length:
            break

        start = idx
        in_quote: str | None = None
        escaped = False
        paren_depth = 0
        bracket_depth = 0
        brace_open: int | None = None
        stmt_end: int | None = None

        while idx < length:
            ch = css_text[idx]
            if escaped:
                escaped = False
                idx += 1
                continue
            if ch == "\\":
                escaped = True
                idx += 1
                continue
            if in_quote is not None:
                if ch == in_quote:
                    in_quote = None
                idx += 1
                continue
            if ch in ("'", '"'):
                in_quote = ch
                idx += 1
                continue
            if ch == "(":
                paren_depth += 1
            elif ch == ")":
                if paren_depth == 0:
                    return None
                paren_depth -= 1
            elif ch == "[":
                bracket_depth += 1
            elif ch == "]":
                if bracket_depth == 0:
                    return None
                bracket_depth -= 1
            elif paren_depth == 0 and bracket_depth == 0:
                if ch == ";":
                    stmt_end = idx
                    idx += 1
                    break
                if ch == "{":
                    brace_open = idx
                    idx += 1
                    break
                if ch == "}":
                    return None
            idx += 1

        if in_quote is not None or escaped or paren_depth != 0 or bracket_depth != 0:
            return None

        if stmt_end is not None:
            stmt = css_text[start : stmt_end + 1].strip()
            if not stmt or stmt == ";":
                continue
            if not stmt.startswith("@"):
                return None
            items.append(("at_stmt", stmt, None))
            continue

        if brace_open is None:
            # Trailing non-whitespace without ';' or '{' -> defer to cssutils recovery.
            if css_text[start:].strip():
                return None
            break

        header = css_text[start:brace_open].strip()
        body_start = brace_open + 1
        brace_depth = 1
        in_quote = None
        escaped = False

        while idx < length and brace_depth > 0:
            ch = css_text[idx]
            if escaped:
                escaped = False
                idx += 1
                continue
            if ch == "\\":
                escaped = True
                idx += 1
                continue
            if in_quote is not None:
                if ch == in_quote:
                    in_quote = None
                idx += 1
                continue
            if ch in ("'", '"'):
                in_quote = ch
                idx += 1
                continue
            if ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth -= 1
                if brace_depth == 0:
                    break
            idx += 1

        if brace_depth != 0 or in_quote is not None or escaped:
            return None

        body = css_text[body_start:idx]
        idx += 1  # advance past closing '}'
        if not header:
            return None
        items.append(("block", header, body))

    return items


def _split_at_keyword(header: str) -> tuple[str, str]:
    """Split '@keyword rest...' into (lowercase_keyword, remainder)."""
    stripped = header.strip()
    if not stripped.startswith("@"):
        return "", stripped
    end = 1
    while end < len(stripped) and not stripped[end].isspace() and stripped[end] not in "(":
        end += 1
    return stripped[:end].lower(), stripped[end:].strip()


def _collect_declared_font_families_from_blocks(
    blocks: Sequence[tuple[str, str, str | None]],
) -> frozenset[str]:
    families: set[str] = set()
    for kind, header, body in blocks:
        if kind != "block" or body is None:
            continue
        kw, _ = _split_at_keyword(header)
        if kw == "@font-face":
            decl = _CSS_PARSER.parseStyle(body)
            raw_family = decl.getPropertyValue("font-family")
            if raw_family:
                for tok in _parse_font_family_tokens(str(raw_family)):
                    families.add(tok.lower())
    return frozenset(families)


def _sanitize_scanned_blocks(
    blocks: Sequence[tuple[str, str, str | None]],
    options: CssOptions,
    *,
    usage: DocumentUsage | None,
    kept_font_families: frozenset[str],
    result: CssCleanResult,
) -> tuple[list[str], bool] | None:
    """Sanitize scanned CSS blocks, skipping unused rules without cssutils parsing overhead."""
    out_rules: list[str] = []
    has_meaningful = False

    for kind, header, body in blocks:
        if kind == "at_stmt":
            kw, _ = _split_at_keyword(header)
            if kw == "@charset":
                continue
            if kw in {"@namespace", "@import"}:
                mini_sheet = _CSS_PARSER.parseString(header)
                if mini_sheet is None:
                    return None
                sub_rules, sub_meaningful = _sanitize_rule_list(
                    mini_sheet.cssRules,
                    options,
                    usage=usage,
                    kept_font_families=kept_font_families,
                    result=result,
                )
                out_rules.extend(sub_rules)
                if sub_meaningful:
                    has_meaningful = True
            continue

        assert body is not None
        if header.startswith("@"):
            kw, rest = _split_at_keyword(header)
            if kw == "@font-face":
                if options.remove_embedded_fonts:
                    result.font_face_removed += 1
                    result.rules_pruned += 1
                    continue
                decl = _CSS_PARSER.parseStyle(body)
                decls: list[str] = []
                for prop_obj in decl.getProperties(all=True):
                    pname = str(prop_obj.name).strip().lower()
                    pval = " ".join(str(prop_obj.value).strip().split())
                    if pname and pval:
                        decls.append(f"{pname}:{pval}")
                if decls:
                    out_rules.append(f"@font-face{{{';'.join(decls)}}}")
                    has_meaningful = True
                else:
                    result.rules_pruned += 1
                continue

            if kw == "@media":
                inner_blocks = _scan_css_blocks(body)
                if inner_blocks is None:
                    return None
                inner_res = _sanitize_scanned_blocks(
                    inner_blocks,
                    options,
                    usage=usage,
                    kept_font_families=kept_font_families,
                    result=result,
                )
                if inner_res is None:
                    return None
                inner_rules, inner_meaningful = inner_res
                if not inner_meaningful or not inner_rules:
                    result.rules_pruned += 1
                    continue
                media_text = " ".join(rest.split())
                out_rules.append(f"@media {media_text}{{{''.join(inner_rules)}}}")
                has_meaningful = True
                continue

            if kw == "@page":
                kept_decls, prop_pruned = _sanitize_raw_declaration(
                    body,
                    options,
                    is_code_context=False,
                    preserve_width=False,
                    is_body_text_context=False,
                    kept_font_families=kept_font_families,
                )
                result.properties_pruned += prop_pruned
                if not kept_decls:
                    result.rules_pruned += 1
                    continue
                sel_text = " ".join(rest.split())
                prefix = f"@page {sel_text}" if sel_text else "@page"
                out_rules.append(f"{prefix}{{{';'.join(kept_decls)}}}")
                has_meaningful = True
                continue

            # Other at-rules (@keyframes, @supports, etc.) are dropped as in _sanitize_rule_list.
            continue

        # Standard style rule: filter unused selectors BEFORE parsing declarations.
        raw_selectors = _split_top_level_commas(header)
        if not raw_selectors:
            return None
        if options.remove_unused_css and usage is not None:
            kept_selectors = [sel for sel in raw_selectors if _selector_matches_usage(sel, usage)]
        else:
            kept_selectors = raw_selectors

        if not kept_selectors:
            result.rules_pruned += 1
            continue

        is_code, preserve_width, is_body_text = _selector_context(kept_selectors)
        kept_decls, prop_pruned = _sanitize_raw_declaration(
            body,
            options,
            is_code_context=is_code,
            preserve_width=preserve_width,
            is_body_text_context=is_body_text,
            kept_font_families=kept_font_families,
        )
        result.properties_pruned += prop_pruned
        if not kept_decls:
            result.rules_pruned += 1
            continue

        selector_out = ",".join(" ".join(sel.split()) for sel in kept_selectors)
        out_rules.append(f"{selector_out}{{{';'.join(kept_decls)}}}")
        has_meaningful = True

    return out_rules, has_meaningful


def collect_declared_font_families(css_texts: Sequence[str]) -> frozenset[str]:
    """Collect lowercased font-family names declared by @font-face rules across CSS texts."""
    families: set[str] = set()
    for css_text in css_texts:
        if not css_text or "@font-face" not in css_text.lower():
            continue
        sheet = _CSS_PARSER.parseString(css_text)
        if sheet is not None:
            families.update(_collect_declared_font_families(sheet))
    return frozenset(families)


def _collect_declared_font_families(sheet: Any) -> frozenset[str]:
    families: set[str] = set()
    for rule in sheet.cssRules:
        if rule.type == cssutils.css.CSSRule.FONT_FACE_RULE:
            raw_family = rule.style.getPropertyValue("font-family")
            if raw_family:
                for tok in _parse_font_family_tokens(str(raw_family)):
                    families.add(tok.lower())
    return frozenset(families)


def _sanitize_rule_list(
    rules: Sequence[Any],
    options: CssOptions,
    *,
    usage: DocumentUsage | None,
    kept_font_families: frozenset[str],
    result: CssCleanResult,
) -> tuple[list[str], bool]:
    """Sanitize a list of cssutils rules.

    Returns (serialized_rule_strings, has_meaningful_rule).
    """
    out_rules: list[str] = []
    has_meaningful = False

    for rule in rules:
        rtype = rule.type

        if rtype in (cssutils.css.CSSRule.COMMENT, cssutils.css.CSSRule.CHARSET_RULE):
            continue

        if rtype == cssutils.css.CSSRule.NAMESPACE_RULE:
            text = str(rule.cssText).strip()
            if text:
                out_rules.append(text)
            continue

        if rtype == cssutils.css.CSSRule.IMPORT_RULE:
            text = str(rule.cssText).strip()
            if text:
                out_rules.append(text)
                has_meaningful = True
            continue

        if rtype == cssutils.css.CSSRule.FONT_FACE_RULE:
            if options.remove_embedded_fonts:
                result.font_face_removed += 1
                result.rules_pruned += 1
                continue
            decls: list[str] = []
            for prop_obj in rule.style.getProperties(all=True):
                pname = str(prop_obj.name).strip().lower()
                pval = " ".join(str(prop_obj.value).strip().split())
                if pname and pval:
                    decls.append(f"{pname}:{pval}")
            if decls:
                out_rules.append(f"@font-face{{{';'.join(decls)}}}")
                has_meaningful = True
            else:
                result.rules_pruned += 1
            continue

        if rtype == cssutils.css.CSSRule.STYLE_RULE:
            raw_selectors = _split_top_level_commas(str(rule.selectorText))
            if options.remove_unused_css and usage is not None:
                kept_selectors = [
                    sel for sel in raw_selectors if _selector_matches_usage(sel, usage)
                ]
            else:
                kept_selectors = raw_selectors

            if not kept_selectors:
                result.rules_pruned += 1
                continue

            is_code, preserve_width, is_body_text = _selector_context(kept_selectors)
            kept_decls, prop_pruned = _sanitize_style_declaration(
                rule.style,
                options,
                is_code_context=is_code,
                preserve_width=preserve_width,
                is_body_text_context=is_body_text,
                kept_font_families=kept_font_families,
            )
            result.properties_pruned += prop_pruned
            if not kept_decls:
                result.rules_pruned += 1
                continue

            selector_out = ",".join(" ".join(sel.split()) for sel in kept_selectors)
            out_rules.append(f"{selector_out}{{{';'.join(kept_decls)}}}")
            has_meaningful = True
            continue

        if rtype == cssutils.css.CSSRule.MEDIA_RULE:
            inner_rules, inner_meaningful = _sanitize_rule_list(
                rule.cssRules,
                options,
                usage=usage,
                kept_font_families=kept_font_families,
                result=result,
            )
            if not inner_meaningful or not inner_rules:
                result.rules_pruned += 1
                continue
            media_text = " ".join(str(rule.media.mediaText).split())
            out_rules.append(f"@media {media_text}{{{''.join(inner_rules)}}}")
            has_meaningful = True
            continue

        if rtype == cssutils.css.CSSRule.PAGE_RULE:
            kept_decls, prop_pruned = _sanitize_style_declaration(
                rule.style,
                options,
                is_code_context=False,
                preserve_width=False,
                is_body_text_context=False,
                kept_font_families=kept_font_families,
            )
            result.properties_pruned += prop_pruned
            if not kept_decls:
                result.rules_pruned += 1
                continue
            sel_text = " ".join(str(rule.selectorText or "").split())
            prefix = f"@page {sel_text}" if sel_text else "@page"
            out_rules.append(f"{prefix}{{{';'.join(kept_decls)}}}")
            has_meaningful = True
            continue

    return out_rules, has_meaningful


def sanitize_stylesheet(
    css_text: str,
    options: CssOptions,
    *,
    usage: DocumentUsage | None = None,
    declared_font_families: Collection[str] | None = None,
) -> CssCleanResult:
    """Sanitize a CSS stylesheet string for 4.3-inch e-ink screens deterministically."""
    result = CssCleanResult()
    if not css_text or not css_text.strip():
        return result

    extra_families = (
        frozenset(f.strip().lower() for f in declared_font_families if f.strip())
        if not options.remove_embedded_fonts and declared_font_families is not None
        else frozenset()
    )

    # Fast-path: scan top-level CSS blocks to skip unused rules and @font-face parsing overhead.
    comment_free = _strip_css_comments(css_text)
    blocks = _scan_css_blocks(comment_free) if comment_free is not None else None
    if blocks is not None:
        kept_font_families: frozenset[str] = (
            frozenset()
            if options.remove_embedded_fonts
            else _collect_declared_font_families_from_blocks(blocks) | extra_families
        )
        fast_result = CssCleanResult()
        scanned_out = _sanitize_scanned_blocks(
            blocks,
            options,
            usage=usage,
            kept_font_families=kept_font_families,
            result=fast_result,
        )
        if scanned_out is not None:
            out_rules, has_meaningful = scanned_out
            if not has_meaningful or not out_rules:
                fast_result.css_text = ""
                fast_result.is_empty = True
                return fast_result
            fast_result.css_text = "\n".join(out_rules) + "\n"
            fast_result.is_empty = False
            return fast_result

    # Conservative fallback to full cssutils parseString for malformed/unbalanced CSS.
    sheet = _CSS_PARSER.parseString(css_text)
    if sheet is None:
        return result

    if options.remove_embedded_fonts:
        kept_font_families = frozenset()
    else:
        kept_font_families = _collect_declared_font_families(sheet) | extra_families

    out_rules, has_meaningful = _sanitize_rule_list(
        sheet.cssRules,
        options,
        usage=usage,
        kept_font_families=kept_font_families,
        result=result,
    )
    if not has_meaningful or not out_rules:
        result.css_text = ""
        result.is_empty = True
        return result

    result.css_text = "\n".join(out_rules) + "\n"
    result.is_empty = False
    return result


def sanitize_inline_styles(
    doc: etree._Element,
    options: CssOptions,
    *,
    usage: DocumentUsage | None = None,
    declared_font_families: Collection[str] | None = None,
    style_cache: InlineStyleCache | None = None,
) -> InlineStyleCleanResult:
    """Sanitize inline style="..." attributes and embedded <style> blocks in-place."""
    result = InlineStyleCleanResult()

    style_els: list[etree._Element] = [
        el
        for el in doc.iter()
        if isinstance(el.tag, str)
        and el.getparent() is not None
        and local_name(el.tag).lower() == "style"
    ]

    if options.remove_embedded_fonts:
        kept_families: frozenset[str] = frozenset()
        active_cache: InlineStyleCache = style_cache if style_cache is not None else {}
    else:
        extra_families = (
            frozenset(f.strip().lower() for f in declared_font_families if f.strip())
            if declared_font_families is not None
            else frozenset()
        )
        local_families = (
            collect_declared_font_families(["".join(el.itertext()) for el in style_els])
            if style_els
            else frozenset()
        )
        kept_families = extra_families | local_families
        # Share the caller's cross-document cache only when this doc adds no local @font-face.
        active_cache = (
            style_cache if style_cache is not None and local_families <= extra_families else {}
        )

    # 1. Embedded <style> elements inside XHTML.
    for el in style_els:
        if el.getparent() is None:
            continue
        raw_css = el.text or ""
        css_res = sanitize_stylesheet(
            raw_css,
            options,
            usage=usage,
            declared_font_families=kept_families,
        )
        result.properties_pruned += css_res.properties_pruned
        result.rules_pruned += css_res.rules_pruned
        if css_res.is_empty and options.prune_empty_stylesheets:
            _remove_preserving_tail(el)
            result.style_blocks_pruned += 1
        else:
            el.text = css_res.css_text.strip()

    # 2. Inline style="..." attributes.
    if not options.strip_inline_styles:
        return result

    for el in doc.iter():
        if not isinstance(el.tag, str):
            continue
        raw_style = el.get("style")
        if raw_style is None:
            continue
        if not raw_style.strip():
            del el.attrib["style"]
            result.attrs_removed += 1
            continue

        tag = local_name(el.tag).lower()
        is_code = tag in CODE_TAGS
        preserve_width = tag in PRESERVE_WIDTH_TAGS
        is_body_text = tag in BODY_TEXT_TAGS
        cache_key = (raw_style, is_code, preserve_width, is_body_text)

        cached = active_cache.get(cache_key)
        if cached is not None:
            out_style, prop_pruned = cached
        else:
            kept_decls, prop_pruned = _sanitize_raw_declaration(
                raw_style,
                options,
                is_code_context=is_code,
                preserve_width=preserve_width,
                is_body_text_context=is_body_text,
                kept_font_families=kept_families,
            )
            out_style = ";".join(kept_decls) if kept_decls else None
            active_cache[cache_key] = (out_style, prop_pruned)

        result.properties_pruned += prop_pruned
        if out_style is None:
            del el.attrib["style"]
            result.attrs_removed += 1
        elif out_style != raw_style:
            el.set("style", out_style)

    return result


def prune_opf_fonts(opf_root: etree._Element) -> FontPruneResult:
    """Remove embedded font entries from the OPF manifest and return their unquoted hrefs."""
    manifest: etree._Element | None = None
    for el in opf_root.iter():
        if local_name(el.tag) == "manifest":
            manifest = el
            break

    if manifest is None:
        return FontPruneResult()

    removed_hrefs: list[str] = []
    removed_count = 0
    for item in list(manifest):
        if local_name(item.tag) != "item":
            continue
        href = (item.get("href") or "").strip()
        media_type = (item.get("media-type") or "").strip().lower()
        unquoted = _unquote_percent(href)
        _, ext = posixpath.splitext(unquoted.lower())

        is_font = (
            ext in FONT_EXTS or media_type in FONT_MEDIA_TYPES or media_type.startswith("font/")
        )
        if is_font:
            if unquoted:
                removed_hrefs.append(unquoted)
            manifest.remove(item)
            removed_count += 1

    return FontPruneResult(
        removed_hrefs=tuple(sorted(set(removed_hrefs))),
        removed_count=removed_count,
    )


def prune_opf_stylesheets(opf_root: etree._Element, empty_hrefs: Collection[str]) -> int:
    """Remove empty CSS stylesheet entries from the OPF manifest by OPF-relative href."""
    if not empty_hrefs:
        return 0

    normalized_targets = {
        posixpath.normpath(_unquote_percent(href).strip()).lstrip("./") for href in empty_hrefs
    }
    manifest: etree._Element | None = None
    for el in opf_root.iter():
        if local_name(el.tag) == "manifest":
            manifest = el
            break
    if manifest is None:
        return 0

    removed = 0
    for item in list(manifest):
        if local_name(item.tag) != "item":
            continue
        raw_href = (item.get("href") or "").strip()
        if not raw_href:
            continue
        norm_href = posixpath.normpath(_unquote_percent(raw_href)).lstrip("./")
        if norm_href in normalized_targets:
            manifest.remove(item)
            removed += 1
    return removed


def prune_xhtml_stylesheet_links(
    doc: etree._Element,
    doc_rel_path: str,
    removed_css_paths: Collection[str],
) -> int:
    """Remove <link rel="stylesheet"> tags whose resolved path matches any pruned CSS file."""
    if not removed_css_paths:
        return 0

    target_paths = {posixpath.normpath(p.strip()) for p in removed_css_paths}
    doc_dir = posixpath.dirname(posixpath.normpath(doc_rel_path))
    removed = 0

    for el in list(doc.iter()):
        if not isinstance(el.tag, str) or el.getparent() is None:
            continue
        if local_name(el.tag).lower() != "link":
            continue
        raw_href = (el.get("href") or "").strip()
        if not raw_href:
            continue
        rel_tokens = set((el.get("rel") or "").lower().split())
        link_type = (el.get("type") or "").strip().lower()
        unquoted = _unquote_percent(raw_href)
        _, ext = posixpath.splitext(unquoted.lower())
        if "stylesheet" not in rel_tokens and link_type != "text/css" and ext != ".css":
            continue

        resolved = posixpath.normpath(posixpath.join(doc_dir, unquoted) if doc_dir else unquoted)
        if resolved in target_paths:
            _remove_preserving_tail(el)
            removed += 1

    return removed


__all__ = [
    "BODY_TEXT_TAGS",
    "CODE_TAGS",
    "FONT_EXTS",
    "FONT_MEDIA_TYPES",
    "GENERIC_FONT_FAMILIES",
    "PRESERVE_WIDTH_TAGS",
    "PROTECTED_MULTILINGUAL_PROPS",
    "CssCleanResult",
    "DocumentUsage",
    "FontPruneResult",
    "InlineStyleCache",
    "InlineStyleCleanResult",
    "collect_declared_font_families",
    "collect_document_usage",
    "prune_opf_fonts",
    "prune_opf_stylesheets",
    "prune_xhtml_stylesheet_links",
    "sanitize_inline_styles",
    "sanitize_stylesheet",
]
