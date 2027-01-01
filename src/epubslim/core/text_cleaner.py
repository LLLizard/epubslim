"""Pure in-memory multilingual text cleanup and XHTML xml:lang propagation.

Strictly pure domain logic: zero disk I/O, network, subprocess, or OS path imports.
Guarantees zero corruption of valid UTF-8 CJK, Cyrillic, Greek, Arabic, Hebrew,
Devanagari, and European accented scripts. Typography (typographic quotes, dashes,
ellipses, NBSP) is preserved by default unless explicitly opted in.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

from lxml import etree

from epubslim.core.contracts import TextCleanOptions, TextFixStats
from epubslim.core.metadata import normalize_language_tag
from epubslim.core.xhtml import PRESERVE_WHITESPACE_TAGS, XML_NS, local_name

_SKIP_TEXT_TAGS: Final[frozenset[str]] = PRESERVE_WHITESPACE_TAGS | frozenset({"svg", "math"})


def _build_cp1252_latin1_byte_map() -> dict[str, int]:
    """Map Unicode chars produced by CP1252/Latin-1 mis-decoding back to raw bytes 0x80..0xFF."""
    mapping: dict[str, int] = {}
    for byte_val in range(0x80, 0x100):
        mapping[chr(byte_val)] = byte_val
        if byte_val < 0xA0:
            try:
                cp_char = bytes([byte_val]).decode("cp1252")
                mapping[cp_char] = byte_val
            except UnicodeDecodeError:
                pass
    return mapping


_CHAR_TO_BYTE: Final[dict[str, int]] = _build_cp1252_latin1_byte_map()
_CONT_CHAR_CLASS: Final[str] = "".join(
    re.escape(ch)
    for ch, b in sorted(_CHAR_TO_BYTE.items(), key=lambda kv: (kv[1], kv[0]))
    if 0x80 <= b <= 0xBF
)
_E2_SECOND_CHAR_CLASS: Final[str] = "".join(
    re.escape(ch)
    for ch, b in sorted(_CHAR_TO_BYTE.items(), key=lambda kv: (kv[1], kv[0]))
    if 0x80 <= b <= 0x84
)

# 3-byte UTF-8 punctuation/symbols mis-decoded as CP1252/Latin-1 (e.g. quotes, dashes, ellipsis,
# euro) plus corrupted/truncated CP1252 0x9D right double quote.
_MOJIBAKE_3BYTE_RE: Final[re.Pattern[str]] = re.compile(
    rf"â[{_E2_SECOND_CHAR_CLASS}][{_CONT_CHAR_CLASS}]"
    rf"|â€\ufffd"
    rf"|â€(?![{_CONT_CHAR_CLASS}])"
)

# 2-byte UTF-8 European Latin sequences mis-decoded as CP1252/Latin-1 (lead bytes 0xC2..0xC5).
_MOJIBAKE_2BYTE_RE: Final[re.Pattern[str]] = re.compile(rf"[ÂÃÄÅ][{_CONT_CHAR_CLASS}]")
_MOJIBAKE_TRIGGER_CHARS: Final[tuple[str, ...]] = ("â", "Â", "Ã", "Ä", "Å")
_MOJIBAKE_2BYTE_TRIGGER_CHARS: Final[tuple[str, ...]] = ("Â", "Ã", "Ä", "Å")

# Continuation characters that are also common closing/typographic punctuation or NBSP in text.
_AMBIGUOUS_PUNCT_CONT: Final[frozenset[str]] = frozenset(
    "\u00a0\u201d\u00bb\u2026\u2019\u201c\u2018\u2014\u2013"
)
_OPENING_QUOTES: Final[frozenset[str]] = frozenset("\u201c\u00ab\u201e\u2018")
_NBSP_PUNCT_FOLLOWERS: Final[frozenset[str]] = frozenset(":;\u00bb\u201d\u2019")

# OCR typographic presentation-form ligatures (strictly excluding orthographic œ/æ/ß).
_OCR_LIGATURES: Final[dict[str, str]] = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "st",
    "\ufb06": "st",
}
_OCR_LIGATURE_RE: Final[re.Pattern[str]] = re.compile("[\ufb00-\ufb06]")

# Whitespace cleanup patterns (strictly preserving \u00a0 NBSP, \u3000 CJK space, ZWNJ/ZWJ, bidi).
_WS_TRIGGER_RE: Final[re.Pattern[str]] = re.compile(
    r"[\ufeff\x00-\x08\x0b\x0c\x0e-\x1f\x7f\r\t]|  "
)
_STRAY_CONTROL_RE: Final[re.Pattern[str]] = re.compile(r"[\ufeff\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_CRLF_RE: Final[re.Pattern[str]] = re.compile(r"\r\n?")
_MULTI_SPACE_TAB_RE: Final[re.Pattern[str]] = re.compile(r"[ \t]{2,}|\t")
_PUNCT_TRIGGER_CHARS: Final[tuple[str, ...]] = (",", ";", ":", ".", "!", "?")

# Opt-in typographic quote/dash/ellipsis/NBSP -> ASCII map (preserving CJK brackets).
_QUOTE_ASCII_MAP: Final[dict[str, str]] = {
    "\u201c": '"',  # left double quote
    "\u201d": '"',  # right double quote
    "\u201e": '"',  # double low-9 quote
    "\u201f": '"',  # double high-reversed-9 quote
    "\u00ab": '"',  # left guillemet
    "\u00bb": '"',  # right guillemet
    "\u2018": "'",  # left single quote
    "\u2019": "'",  # right single quote
    "\u201a": "'",  # single low-9 quote
    "\u201b": "'",  # single high-reversed-9 quote
    "\u2039": "'",  # single left-pointing angle quote
    "\u203a": "'",  # single right-pointing angle quote
    "\u2014": "--",  # em dash
    "\u2013": "-",  # en dash
    "\u2026": "...",  # horizontal ellipsis
    "\u00a0": " ",  # NBSP
}
_QUOTE_ASCII_RE: Final[re.Pattern[str]] = re.compile(
    "[" + "".join(re.escape(k) for k in _QUOTE_ASCII_MAP) + "]"
)

# Opt-in punctuation protection spans (URLs, emails, ellipses, dotted acronyms, abbreviations,
# decimal/version numbers).
_PROTECTED_PUNCT_SPAN_RE: Final[re.Pattern[str]] = re.compile(
    r"https?://[^\s<>]+"
    r"|www\.[^\s<>]+"
    r"|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    r"| ?(?:\.{3,}|…)"
    r"|(?:[^\W\d_]{1,2}\.){2,}"
    r"|\b(?:dott|prof|sigg?|avv|ing|arch|dr|mr|mrs|ms|st|etc|vs|fig|pag|cap|vol|nr|no)\."
    r"|\d+(?:\.\d+)+",
    re.IGNORECASE,
)

# Remove stray ASCII spaces before ASCII punctuation (never touching NBSP \u00a0 or CJK marks).
_SPACE_BEFORE_PUNCT_RE: Final[re.Pattern[str]] = re.compile(r"(?<=\S) +([,;:.!?])(?!\d)")

# Missing space after , ; ! ? followed by a Unicode letter (filtered for non-CJK in callback).
_MISSING_SPACE_AFTER_SOFT_PUNCT_RE: Final[re.Pattern[str]] = re.compile(r"([,;!?])([^\W\d_])")

# Missing space after sentence period followed by an uppercase/titlecase non-CJK Unicode letter.
_MISSING_SPACE_AFTER_PERIOD_RE: Final[re.Pattern[str]] = re.compile(r"(\.)([^\W\d_])")


def _is_cjk_char(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x3040 <= cp <= 0x30FF  # Hiragana & Katakana
        or 0x3400 <= cp <= 0x4DBF  # CJK Extension A
        or 0x4E00 <= cp <= 0x9FFF  # CJK Unified Ideographs
        or 0xAC00 <= cp <= 0xD7AF  # Hangul Syllables
        or 0xF900 <= cp <= 0xFAFF  # CJK Compatibility Ideographs
        or 0xFF00 <= cp <= 0xFFEF  # Halfwidth & Fullwidth Forms
    )


def _is_unicode_letter(ch: str) -> bool:
    return bool(ch) and unicodedata.category(ch).startswith("L")


def _is_unicode_upper(ch: str) -> bool:
    return bool(ch) and unicodedata.category(ch) in {"Lu", "Lt"}


def _is_unicode_lower(ch: str) -> bool:
    return bool(ch) and unicodedata.category(ch) == "Ll"


def _has_other_mojibake(src: str, skip_start: int, skip_end: int) -> bool:
    """Return True if src has unambiguous mojibake outside [skip_start, skip_end)."""
    for m in _MOJIBAKE_3BYTE_RE.finditer(src):
        if m.end() <= skip_start or m.start() >= skip_end:
            return True
    for m in _MOJIBAKE_2BYTE_RE.finditer(src):
        if m.start() < skip_end and m.end() > skip_start:
            continue
        seq = m.group(0)
        lead, cont = seq[0], seq[1]
        if cont in _AMBIGUOUS_PUNCT_CONT:
            continue
        raw = bytes((_CHAR_TO_BYTE[lead], _CHAR_TO_BYTE[cont]))
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if len(decoded) == 1 and 0x00A0 <= ord(decoded) <= 0x017F:
            return True
    return False


def _repair_mojibake_pass(text: str) -> tuple[str, int]:
    fixes = 0

    def _sub_3byte(match: re.Match[str]) -> str:
        nonlocal fixes
        seq = match.group(0)
        if seq in {"â€", "â€\ufffd"}:
            fixes += 1
            return "\u201d"
        raw = bytes(_CHAR_TO_BYTE[ch] for ch in seq)
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            return seq
        if len(decoded) != 1:
            return seq
        cp = ord(decoded)
        # Allow General Punctuation, Currency Symbols, Letterlike, Arrows, and Math Operators.
        if (0x2000 <= cp <= 0x206F) or (0x20A0 <= cp <= 0x22FF):
            fixes += 1
            return decoded
        return seq

    def _sub_2byte(match: re.Match[str]) -> str:
        nonlocal fixes
        seq = match.group(0)
        lead, cont = seq[0], seq[1]
        raw = bytes((_CHAR_TO_BYTE[lead], _CHAR_TO_BYTE[cont]))
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            return seq
        if len(decoded) != 1:
            return seq
        cp = ord(decoded)
        # Never produce C1 control characters (U+0080..U+009F).
        if not (0x00A0 <= cp <= 0x017F):
            return seq

        if cont in _AMBIGUOUS_PUNCT_CONT:
            src = match.string
            start, end = match.span()
            prev_ch = src[start - 1] if start > 0 else ""
            prev2_ch = src[start - 2] if start > 1 else ""
            next_ch = src[end] if end < len(src) else ""
            next2_ch = src[end + 1] if end + 1 < len(src) else ""

            if lead in {"Ä", "Å"}:
                if not _is_unicode_letter(next_ch) and not _is_unicode_lower(prev_ch):
                    return seq
                if cont in {"\u00a0", "\u2019"} and _is_unicode_upper(prev_ch):
                    if _is_unicode_lower(next_ch):
                        return seq
                    if _is_unicode_upper(next_ch) and not _has_other_mojibake(src, start, end):
                        return seq
                if (
                    cont == "\u2019"
                    and not _is_unicode_lower(prev_ch)
                    and next_ch in {"s", "t", "d", "n"}
                    and not _is_unicode_letter(next2_ch)
                ):
                    return seq
            elif lead == "Ã":
                if (
                    cont in {"\u201d", "\u00bb", "\u2026", "\u2014", "\u2013"}
                    and not _is_unicode_letter(next_ch)
                    and (_is_unicode_upper(prev_ch) or prev_ch in _OPENING_QUOTES)
                ):
                    return seq
                if cont == "\u2019":
                    if prev_ch in _OPENING_QUOTES:
                        return seq
                    if _is_unicode_upper(prev_ch):
                        if _is_unicode_lower(next_ch):
                            return seq
                        if not _is_unicode_letter(next_ch) and (
                            "\u2018" in src[:start] or not _has_other_mojibake(src, start, end)
                        ):
                            return seq
                if cont == "\u00a0":
                    if _is_unicode_upper(prev_ch) and (
                        _is_unicode_upper(prev2_ch)
                        or _is_unicode_upper(next_ch)
                        or next_ch in _NBSP_PUNCT_FOLLOWERS
                    ):
                        return seq
                    if not _is_unicode_lower(prev_ch) and (
                        prev_ch in _OPENING_QUOTES or next_ch in _NBSP_PUNCT_FOLLOWERS
                    ):
                        return seq
            elif lead == "Â":
                if (
                    cont == "»"
                    and not _is_unicode_letter(next_ch)
                    and (_is_unicode_upper(prev_ch) or prev_ch in _OPENING_QUOTES)
                    and "Â«" not in src
                ):
                    return seq
                if (
                    cont == "\u00a0"
                    and (prev_ch != "" or next_ch != "")
                    and not _is_unicode_lower(prev_ch)
                    and not prev_ch.isdigit()
                    and (
                        prev_ch == ""
                        or prev_ch.isspace()
                        or _is_unicode_upper(prev_ch)
                        or prev_ch in _OPENING_QUOTES
                    )
                    and not _has_other_mojibake(src, start, end)
                ):
                    return seq

        fixes += 1
        return decoded

    # Apply 3-byte sequences first so â€™ / â€” are not mis-scanned.
    out = _MOJIBAKE_3BYTE_RE.sub(_sub_3byte, text) if "â" in text else text
    if any(ch in out for ch in _MOJIBAKE_2BYTE_TRIGGER_CHARS):
        out = _MOJIBAKE_2BYTE_RE.sub(_sub_2byte, out)
    return out, fixes


def repair_mojibake(text: str) -> tuple[str, int]:
    """Repair validated European UTF-8-as-Latin-1/CP1252 mojibake with zero non-Latin corruption.

    Runs up to two passes to cleanly fix double-encoded UTF-8 sequences while leaving valid UTF-8
    European, CJK, Cyrillic, Greek, Arabic, Hebrew, and Devanagari text completely untouched.
    """
    if not text or text.isascii():
        return text, 0
    if not any(ch in text for ch in _MOJIBAKE_TRIGGER_CHARS):
        return text, 0

    current = text
    total_fixes = 0
    for _ in range(2):
        updated, count = _repair_mojibake_pass(current)
        if count == 0:
            break
        current = updated
        total_fixes += count
        if current.isascii() or not any(ch in current for ch in _MOJIBAKE_TRIGGER_CHARS):
            break
    return current, total_fixes


def _fix_ocr_ligatures(text: str) -> tuple[str, int]:
    if text.isascii():
        return text, 0
    fixes = 0

    def _sub(match: re.Match[str]) -> str:
        nonlocal fixes
        fixes += 1
        return _OCR_LIGATURES[match.group(0)]

    return _OCR_LIGATURE_RE.sub(_sub, text), fixes


def _fix_whitespace(text: str) -> tuple[str, int]:
    if _WS_TRIGGER_RE.search(text) is None:
        return text, 0

    fixes = 0
    current = text

    cleaned, n_ctrl = _STRAY_CONTROL_RE.subn("", current)
    if n_ctrl:
        fixes += n_ctrl
        current = cleaned

    if "\r" in current:
        cleaned, n_crlf = _CRLF_RE.subn("\n", current)
        if n_crlf:
            fixes += n_crlf
            current = cleaned

    if "  " in current or "\t" in current:
        cleaned, n_spaces = _MULTI_SPACE_TAB_RE.subn(" ", current)
        if n_spaces:
            fixes += n_spaces
            current = cleaned

    return current, fixes


def _fix_punctuation(text: str) -> tuple[str, int]:
    """Unicode-aware, CJK-safe opt-in punctuation spacing repair."""
    if not text or not any(ch in text for ch in _PUNCT_TRIGGER_CHARS):
        return text, 0

    protected: list[str] = []

    def _mask(match: re.Match[str]) -> str:
        token = f"\ue000{len(protected)}\ue001"
        protected.append(match.group(0))
        return token

    working = _PROTECTED_PUNCT_SPAN_RE.sub(_mask, text)
    fixes = 0

    # 1. Remove stray ASCII spaces before ASCII closing punctuation (preserving NBSP and ellipses).
    working, n_before = _SPACE_BEFORE_PUNCT_RE.subn(r"\1", working)
    fixes += n_before

    # 2. Insert missing space after , ; ! ? when followed by a non-CJK Unicode letter.
    def _after_soft_punct(match: re.Match[str]) -> str:
        nonlocal fixes
        punct, nxt = match.group(1), match.group(2)
        if _is_cjk_char(nxt):
            return match.group(0)
        fixes += 1
        return f"{punct} {nxt}"

    working = _MISSING_SPACE_AFTER_SOFT_PUNCT_RE.sub(_after_soft_punct, working)

    # 3. Insert missing space after . when followed by an uppercase/titlecase non-CJK letter.
    def _after_period(match: re.Match[str]) -> str:
        nonlocal fixes
        punct, nxt = match.group(1), match.group(2)
        if _is_cjk_char(nxt) or not _is_unicode_upper(nxt):
            return match.group(0)
        fixes += 1
        return f"{punct} {nxt}"

    working = _MISSING_SPACE_AFTER_PERIOD_RE.sub(_after_period, working)

    # Restore protected spans verbatim.
    if protected:
        for idx, original in enumerate(protected):
            working = working.replace(f"\ue000{idx}\ue001", original)

    return working, fixes


def _normalize_quotes(text: str) -> tuple[str, int]:
    if text.isascii():
        return text, 0
    fixes = 0

    def _sub(match: re.Match[str]) -> str:
        nonlocal fixes
        fixes += 1
        return _QUOTE_ASCII_MAP[match.group(0)]

    return _QUOTE_ASCII_RE.sub(_sub, text), fixes


def _clean_text_into(text: str, options: TextCleanOptions, totals: TextFixStats) -> str:
    """Clean a single text string and accumulate counters directly into totals."""
    if not options.enabled or not text:
        return text

    current = text
    is_ascii = current.isascii()

    if not is_ascii:
        if options.fix_encoding:
            current, n_enc = repair_mojibake(current)
            if n_enc:
                totals.encoding_fixes += n_enc

        if options.fix_ocr_ligatures:
            current, n_lig = _fix_ocr_ligatures(current)
            if n_lig:
                totals.ligature_fixes += n_lig

    if options.fix_whitespace:
        current, n_ws = _fix_whitespace(current)
        if n_ws:
            totals.whitespace_fixes += n_ws

    if options.fix_punctuation:
        current, n_punct = _fix_punctuation(current)
        if n_punct:
            totals.punctuation_fixes += n_punct

    if not is_ascii:
        if options.normalize_quotes:
            current, n_quotes = _normalize_quotes(current)
            if n_quotes:
                totals.quote_fixes += n_quotes

        if (
            options.normalize_unicode
            and not current.isascii()
            and not unicodedata.is_normalized("NFC", current)
        ):
            totals.unicode_normalizations += 1
            current = unicodedata.normalize("NFC", current)

    return current


def clean_text(text: str, options: TextCleanOptions) -> tuple[str, TextFixStats]:
    """Clean a single text string according to TextCleanOptions.

    Execution order guarantees mojibake repair runs strictly BEFORE any quote or
    punctuation normalization, and Unicode NFC runs last.
    """
    stats = TextFixStats()
    cleaned = _clean_text_into(text, options, stats)
    return cleaned, stats


def _clean_element_text_recursive(
    el: etree._Element,
    options: TextCleanOptions,
    totals: TextFixStats,
) -> None:
    if not isinstance(el.tag, str):
        return
    lname = local_name(el.tag).lower()
    if lname in _SKIP_TEXT_TAGS:
        return

    el_text = el.text
    if el_text:
        cleaned_text = _clean_text_into(el_text, options, totals)
        if cleaned_text is not el_text:
            el.text = cleaned_text

    for child in el:
        if isinstance(child.tag, str):
            _clean_element_text_recursive(child, options, totals)
        child_tail = child.tail
        if child_tail:
            cleaned_tail = _clean_text_into(child_tail, options, totals)
            if cleaned_tail is not child_tail:
                child.tail = cleaned_tail


def clean_xhtml_text(doc: etree._Element, options: TextCleanOptions) -> TextFixStats:
    """Apply multilingual-safe text cleanup to <body> text nodes of an XHTML document in-place."""
    totals = TextFixStats()
    if not options.enabled:
        return totals

    body: etree._Element | None = None
    for child in doc:
        if isinstance(child.tag, str) and local_name(child.tag).lower() == "body":
            body = child
            break

    target_root = body if body is not None else doc
    _clean_element_text_recursive(target_root, options, totals)
    return totals


def propagate_xhtml_language(doc: etree._Element, language: str | None) -> bool:
    """Ensure root <html> carries canonical BCP-47 xml:lang when missing or non-canonical.

    Returns True if the root <html> xml:lang attribute was set or updated.
    """
    if not isinstance(doc.tag, str) or local_name(doc.tag).lower() != "html":
        return False

    xml_lang_key = f"{{{XML_NS}}}lang"
    existing_raw = doc.get(xml_lang_key)

    if existing_raw is not None and existing_raw.strip():
        existing_clean = existing_raw.strip()
        normalized_existing = normalize_language_tag(existing_clean, fallback=language)
        if normalized_existing is None or normalized_existing == existing_clean:
            return False
        doc.set(xml_lang_key, normalized_existing)
        return True

    normalized_lang = normalize_language_tag(language)
    if normalized_lang is None:
        return False
    doc.set(xml_lang_key, normalized_lang)
    return True


__all__ = [
    "clean_text",
    "clean_xhtml_text",
    "propagate_xhtml_language",
    "repair_mojibake",
]
