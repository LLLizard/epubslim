"""Pure in-memory DOM cleanup and script/media/SMIL/XPGT pruning.

Strictly pure domain logic: zero disk I/O, network, subprocess, or OS path imports.
Preserves multilingual typography and structure: RTL dir, xml:lang/lang, CJK <ruby>/<rt>/<rp>/<rb>,
epub:type, and referenced anchor IDs.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Final

from lxml import etree

from epubslim.core.contracts import DomOptions
from epubslim.core.xhtml import EPUB_NS, XML_NS, local_name, xhtml_tag

SCRIPT_MEDIA_TAGS: Final[frozenset[str]] = frozenset(
    {"script", "noscript", "audio", "video", "canvas", "iframe"}
)

SCRIPT_MEDIA_EXTS: Final[frozenset[str]] = frozenset(
    {
        ".js",
        ".mjs",
        ".mp3",
        ".m4a",
        ".aac",
        ".ogg",
        ".wav",
        ".flac",
        ".opus",
        ".mp4",
        ".m4v",
        ".webm",
        ".ogv",
        ".mov",
        ".smil",
    }
)

SCRIPT_MEDIA_TYPES: Final[frozenset[str]] = frozenset(
    {
        "text/javascript",
        "application/javascript",
        "application/x-javascript",
        "application/ecmascript",
        "application/smil+xml",
    }
)

XPGT_MEDIA_TYPE: Final[str] = "application/vnd.adobe-page-template+xml"

OS_JUNK_BASENAMES: Final[frozenset[str]] = frozenset({".ds_store", "thumbs.db", "desktop.ini"})
OS_JUNK_DIRS: Final[frozenset[str]] = frozenset({"__macosx", ".git", ".svn"})

STRIPPED_ATTR_NAMES: Final[frozenset[str]] = frozenset(
    {
        "role",
        "tabindex",
        "spellcheck",
        "contenteditable",
        "draggable",
        "accesskey",
        "autocapitalize",
        "translate",
    }
)

PROTECTED_ATTR_KEYS: Final[frozenset[str]] = frozenset(
    {
        "id",
        "href",
        "src",
        "alt",
        "class",
        "dir",
        "lang",
        f"{{{XML_NS}}}lang",
        f"{{{EPUB_NS}}}type",
        "colspan",
        "rowspan",
    }
)

HEADING_TAGS: Final[frozenset[str]] = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})

CHAPTER_BREAK_CLASS: Final[str] = "epubslim-chapter-break"
CHAPTER_BREAK_CSS: Final[str] = (
    f".{CHAPTER_BREAK_CLASS}{{page-break-before:always;break-before:page;}}"
)

_EVENT_ATTR_RE: Final[re.Pattern[str]] = re.compile(r"^on[a-z]+$", re.IGNORECASE)
_NOISE_CLASS_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:mso|calibre|kobospan|kobo-)", re.IGNORECASE
)
_CSS_COMMENT_RE: Final[re.Pattern[str]] = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_CLASS_RE: Final[re.Pattern[str]] = re.compile(r"\.([A-Za-z_-][A-Za-z0-9_-]*)")
_PCT_HEX_RE: Final[re.Pattern[str]] = re.compile(r"%([0-9A-Fa-f]{2})")

_NON_EMPTY_P_TAGS: Final[frozenset[str]] = frozenset(
    {"img", "svg", "hr", "table", "ruby", "input", "object", "embed", "math"}
)
_BLOCK_ID_LIFT_TAGS: Final[frozenset[str]] = frozenset(
    {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "div", "section", "aside", "td"}
)


@dataclass
class DomCleanResult:
    """Counters for DOM transforms applied to a single XHTML document."""

    spans_unwrapped: int = 0
    scripts_media_removed: int = 0
    comments_removed: int = 0
    attrs_removed: int = 0
    empty_paragraphs_collapsed: int = 0
    page_breaks_applied: int = 0


@dataclass(frozen=True)
class OpfPruneResult:
    """Result of pruning script, media, SMIL, XPGT, and OS-junk entries from OPF."""

    removed_hrefs: tuple[str, ...] = ()
    removed_count: int = 0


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


def _is_os_junk_href(href: str) -> bool:
    normalized = _unquote_percent(href).replace("\\", "/")
    parts = [part.lower() for part in normalized.split("/") if part]
    if any(part in OS_JUNK_DIRS for part in parts):
        return True
    return bool(parts and parts[-1] in OS_JUNK_BASENAMES)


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


def _unwrap_element(el: etree._Element) -> bool:
    """Replace an element with its text, child nodes, and tail in-place."""
    parent = el.getparent()
    if parent is None:
        return False

    index = parent.index(el)
    lead_text = el.text or ""
    tail_text = el.tail or ""
    children = list(el)

    if lead_text:
        if index > 0:
            prev = parent[index - 1]
            prev.tail = (prev.tail or "") + lead_text
        else:
            parent.text = (parent.text or "") + lead_text

    for offset, child in enumerate(children):
        el.remove(child)
        parent.insert(index + offset, child)

    if tail_text:
        if children:
            last_child = children[-1]
            last_child.tail = (last_child.tail or "") + tail_text
        elif index > 0:
            prev = parent[index - 1]
            prev.tail = (prev.tail or "") + tail_text
        else:
            parent.text = (parent.text or "") + tail_text

    parent.remove(el)
    return True


def collect_referenced_ids(xml_docs: Sequence[etree._Element]) -> set[str]:
    """Collect all #fragment target IDs referenced by href/src attributes across XML/XHTML docs."""
    referenced: set[str] = set()
    for doc in xml_docs:
        for el in doc.iter():
            if not isinstance(el.tag, str):
                continue
            for attr_name in ("href", "src"):
                raw = el.get(attr_name)
                if not raw or "#" not in raw:
                    continue
                _, _, fragment = raw.partition("#")
                frag = _unquote_percent(fragment).strip()
                if frag:
                    referenced.add(frag)
    return referenced


def collect_css_classes(css_texts: Sequence[str]) -> set[str]:
    """Collect CSS class selector names referenced across stylesheet texts."""
    classes: set[str] = set()
    for css in css_texts:
        without_comments = _CSS_COMMENT_RE.sub("", css)
        for match in _CSS_CLASS_RE.finditer(without_comments):
            classes.add(match.group(1))
    return classes


def prune_opf_scripts_and_media(
    opf_root: etree._Element,
    *,
    strip_scripts_and_media: bool = True,
    strip_adobe_xpgt: bool = True,
) -> OpfPruneResult:
    """Prune script, audio/video, SMIL, Adobe XPGT, and OS junk items from OPF manifest/spine."""
    manifest: etree._Element | None = None
    spine: etree._Element | None = None
    for el in opf_root.iter():
        lname = local_name(el.tag)
        if lname == "manifest" and manifest is None:
            manifest = el
        elif lname == "spine" and spine is None:
            spine = el

    if manifest is None:
        return OpfPruneResult()

    removed_ids: set[str] = set()
    removed_hrefs: list[str] = []
    removed_count = 0

    for item in list(manifest):
        if local_name(item.tag) != "item":
            continue
        href = (item.get("href") or "").strip()
        media_type = (item.get("media-type") or "").strip().lower()
        unquoted = _unquote_percent(href)
        _, ext = posixpath.splitext(unquoted.lower())

        is_xpgt = ext == ".xpgt" or media_type == XPGT_MEDIA_TYPE
        is_script_or_media = (
            ext in SCRIPT_MEDIA_EXTS
            or media_type in SCRIPT_MEDIA_TYPES
            or media_type.startswith("audio/")
            or media_type.startswith("video/")
        )
        is_junk = bool(href) and _is_os_junk_href(href)

        should_remove = (
            is_junk
            or (strip_adobe_xpgt and is_xpgt)
            or (strip_scripts_and_media and is_script_or_media)
        )
        if should_remove:
            item_id = (item.get("id") or "").strip()
            if item_id:
                removed_ids.add(item_id)
            if href:
                removed_hrefs.append(unquoted)
            manifest.remove(item)
            removed_count += 1
            continue

        if strip_scripts_and_media:
            if item.get("media-overlay") is not None:
                del item.attrib["media-overlay"]
            props_raw = item.get("properties")
            if props_raw:
                tokens = [tok for tok in props_raw.split() if tok != "scripted"]
                if tokens:
                    item.set("properties", " ".join(tokens))
                else:
                    del item.attrib["properties"]

    if spine is not None and removed_ids:
        for itemref in list(spine):
            if local_name(itemref.tag) != "itemref":
                continue
            if (itemref.get("idref") or "").strip() in removed_ids:
                spine.remove(itemref)

    return OpfPruneResult(
        removed_hrefs=tuple(sorted(set(removed_hrefs))),
        removed_count=removed_count,
    )


def _strip_comments_and_pis(doc: etree._Element) -> int:
    removed = 0
    for node in list(doc.iter()):
        if isinstance(node, (etree._Comment, etree._ProcessingInstruction)):
            _remove_preserving_tail(node)
            removed += 1
    return removed


def _strip_dom_scripts_media_xpgt(
    doc: etree._Element,
    *,
    strip_scripts_and_media: bool,
    strip_adobe_xpgt: bool,
) -> int:
    removed = 0
    for el in list(doc.iter()):
        if not isinstance(el.tag, str) or el.getparent() is None:
            continue
        lname = local_name(el.tag)
        if strip_scripts_and_media and lname in SCRIPT_MEDIA_TAGS:
            _remove_preserving_tail(el)
            removed += 1
            continue
        if lname == "link":
            href = _unquote_percent(el.get("href") or "").strip().lower()
            link_type = (el.get("type") or "").strip().lower()
            _, ext = posixpath.splitext(href)
            if strip_adobe_xpgt and (ext == ".xpgt" or link_type == XPGT_MEDIA_TYPE):
                _remove_preserving_tail(el)
                removed += 1
                continue
            if strip_scripts_and_media and (
                ext in {".js", ".mjs", ".smil"} or link_type in SCRIPT_MEDIA_TYPES
            ):
                _remove_preserving_tail(el)
                removed += 1
    return removed


def _lift_id_from_kobo_span(span: etree._Element, span_id: str) -> bool:
    """Attempt to lift a referenced ID from a koboSpan onto a child or enclosing block."""
    for child in span:
        if isinstance(child.tag, str) and not child.get("id"):
            child.set("id", span_id)
            return True

    parent = span.getparent()
    if (
        parent is not None
        and isinstance(parent.tag, str)
        and local_name(parent.tag) in _BLOCK_ID_LIFT_TAGS
        and not parent.get("id")
    ):
        parent.set("id", span_id)
        return True

    return False


def _clean_kobo_spans(doc: etree._Element, referenced_ids: set[str]) -> int:
    unwrapped = 0
    # Process bottom-up so nested koboSpans unwrap cleanly without losing children.
    candidates = [
        el
        for el in doc.iter()
        if isinstance(el.tag, str)
        and local_name(el.tag) == "span"
        and "koboSpan" in (el.get("class") or "").split()
    ]
    for span in reversed(candidates):
        if span.getparent() is None:
            continue
        classes = [tok for tok in (span.get("class") or "").split() if tok != "koboSpan"]
        if classes:
            span.set("class", " ".join(classes))
        elif "class" in span.attrib:
            del span.attrib["class"]

        span_id = (span.get("id") or "").strip()
        if span_id:
            if span_id in referenced_ids:
                if _lift_id_from_kobo_span(span, span_id):
                    del span.attrib["id"]
            else:
                del span.attrib["id"]

        if not span.attrib and _unwrap_element(span):
            unwrapped += 1
    return unwrapped


def _strip_unnecessary_attrs(
    doc: etree._Element,
    used_css_classes: set[str] | None,
    *,
    is_nav: bool = False,
) -> int:
    removed = 0
    for el in doc.iter():
        if not isinstance(el.tag, str):
            continue
        for raw_key in list(el.attrib.keys()):
            key_str = str(raw_key)
            if key_str in PROTECTED_ATTR_KEYS:
                if key_str == "class":
                    raw_cls = el.get("class") or ""
                    tokens = raw_cls.split()
                    kept: list[str] = []
                    for tok in tokens:
                        is_noise = bool(_NOISE_CLASS_RE.match(tok))
                        if is_noise and (used_css_classes is None or tok not in used_css_classes):
                            continue
                        kept.append(tok)
                    if len(kept) != len(tokens):
                        removed += len(tokens) - len(kept)
                        if kept:
                            el.set("class", " ".join(kept))
                        else:
                            del el.attrib["class"]
                continue

            attr_local = local_name(key_str).lower()
            if (
                is_nav
                and attr_local == "role"
                and local_name(el.tag).lower() == "nav"
                and "doc-toc" in (el.get(key_str) or "").lower().split()
            ):
                continue
            if (
                attr_local.startswith("data-")
                or attr_local.startswith("aria-")
                or attr_local in STRIPPED_ATTR_NAMES
                or _EVENT_ATTR_RE.match(attr_local) is not None
            ):
                del el.attrib[key_str]
                removed += 1
    return removed


def unwrap_empty_spans(doc: etree._Element) -> int:
    """Iteratively unwrap attribute-less <span> elements in-place until fixed point."""
    total_unwrapped = 0
    while True:
        pass_unwrapped = 0
        elements = [
            el
            for el in doc.iter()
            if isinstance(el.tag, str) and local_name(el.tag) == "span" and not el.attrib
        ]
        for el in reversed(elements):
            if el.getparent() is None or el.attrib:
                continue
            if _unwrap_element(el):
                pass_unwrapped += 1
        total_unwrapped += pass_unwrapped
        if pass_unwrapped == 0:
            break
    return total_unwrapped


def _unwrap_redundant_wrappers(doc: etree._Element, *, is_nav: bool) -> int:
    """Iteratively unwrap attribute-less <span> and redundant single-child <div> wrappers."""
    total_unwrapped = 0
    while True:
        pass_unwrapped = 0
        elements = [el for el in doc.iter() if isinstance(el.tag, str)]
        for el in reversed(elements):
            parent = el.getparent()
            if parent is None or el.attrib:
                continue
            lname = local_name(el.tag)
            if lname == "span":
                if _unwrap_element(el):
                    pass_unwrapped += 1
            elif lname == "div" and not is_nav:
                if (el.text or "").strip():
                    continue
                element_children = [child for child in el if isinstance(child.tag, str)]
                if len(element_children) == 1 and len(el) == 1:
                    only_child = element_children[0]
                    if not (only_child.tail or "").strip() and _unwrap_element(el):
                        pass_unwrapped += 1
        total_unwrapped += pass_unwrapped
        if pass_unwrapped == 0:
            break
    return total_unwrapped


def _is_empty_spacer_paragraph(el: etree._Element, referenced_ids: set[str]) -> bool:
    if not isinstance(el.tag, str) or local_name(el.tag) != "p":
        return False
    el_id = (el.get("id") or "").strip()
    if el_id and el_id in referenced_ids:
        return False

    for desc in el.iter():
        if desc is el or not isinstance(desc.tag, str):
            continue
        desc_id = (desc.get("id") or "").strip()
        if desc_id and desc_id in referenced_ids:
            return False
        lname = local_name(desc.tag)
        if lname in _NON_EMPTY_P_TAGS:
            return False
        if lname not in {"br", "span"}:
            return False

    combined_text = "".join(el.itertext()).replace("\u00a0", "").strip()
    return combined_text == ""


def _collapse_consecutive_empty_paragraphs(
    doc: etree._Element,
    referenced_ids: set[str],
) -> int:
    collapsed = 0
    for parent in list(doc.iter()):
        if not isinstance(parent.tag, str):
            continue
        prev_was_empty = False
        for child in list(parent):
            if not isinstance(child.tag, str):
                continue
            if _is_empty_spacer_paragraph(child, referenced_ids):
                if prev_was_empty:
                    _remove_preserving_tail(child)
                    collapsed += 1
                else:
                    prev_was_empty = True
            else:
                prev_was_empty = False
    return collapsed


def _previous_significant_sibling(el: etree._Element) -> etree._Element | None:
    prev = el.getprevious()
    while prev is not None:
        if isinstance(prev.tag, str):
            if local_name(prev.tag) == "p" and _is_empty_spacer_paragraph(prev, set()):
                prev = prev.getprevious()
                continue
            return prev
        prev = prev.getprevious()
    return None


def _apply_opt_in_chapter_page_breaks(doc: etree._Element) -> int:
    head: etree._Element | None = None
    body: etree._Element | None = None
    for child in doc:
        if not isinstance(child.tag, str):
            continue
        lname = local_name(child.tag)
        if lname == "head" and head is None:
            head = child
        elif lname == "body" and body is None:
            body = child

    if body is None:
        return 0

    h1_list = [el for el in body.iter() if isinstance(el.tag, str) and local_name(el.tag) == "h1"]
    if h1_list:
        target_headings = h1_list
    else:
        target_headings = [
            el for el in body.iter() if isinstance(el.tag, str) and local_name(el.tag) == "h2"
        ]

    applied = 0
    for heading in target_headings:
        prev_sig = _previous_significant_sibling(heading)
        if prev_sig is not None and local_name(prev_sig.tag) in HEADING_TAGS:
            # Never insert a blank page immediately after another heading.
            continue
        existing_classes = (heading.get("class") or "").split()
        if CHAPTER_BREAK_CLASS not in existing_classes:
            existing_classes.append(CHAPTER_BREAK_CLASS)
            heading.set("class", " ".join(existing_classes))
        applied += 1

    if applied > 0 and head is not None:
        already_defined = any(
            isinstance(child.tag, str)
            and local_name(child.tag) == "style"
            and CHAPTER_BREAK_CLASS in (child.text or "")
            for child in head
        )
        if not already_defined:
            style_el = etree.SubElement(head, xhtml_tag("style"), {"type": "text/css"})
            style_el.text = CHAPTER_BREAK_CSS

    return applied


def clean_dom(
    doc: etree._Element,
    options: DomOptions,
    *,
    referenced_ids: Collection[str] = (),
    used_css_classes: Collection[str] | None = None,
    is_nav: bool = False,
) -> DomCleanResult:
    """Apply configured DOM cleanup transforms to a parsed XHTML document in-place."""
    result = DomCleanResult()
    ref_id_set = set(referenced_ids)
    css_class_set: set[str] = set(used_css_classes) if used_css_classes is not None else set()
    inline_style_texts = [
        "".join(el.itertext())
        for el in doc.iter()
        if isinstance(el.tag, str) and local_name(el.tag).lower() == "style"
    ]
    if inline_style_texts:
        css_class_set.update(collect_css_classes(inline_style_texts))

    if options.strip_comments:
        result.comments_removed = _strip_comments_and_pis(doc)

    if options.strip_scripts_and_media or options.strip_adobe_xpgt:
        result.scripts_media_removed = _strip_dom_scripts_media_xpgt(
            doc,
            strip_scripts_and_media=options.strip_scripts_and_media,
            strip_adobe_xpgt=options.strip_adobe_xpgt,
        )

    if options.clean_kepub_spans:
        result.spans_unwrapped += _clean_kobo_spans(doc, ref_id_set)

    if options.strip_unnecessary_attrs:
        result.attrs_removed = _strip_unnecessary_attrs(doc, css_class_set, is_nav=is_nav)

    if options.unwrap_redundant_spans:
        result.spans_unwrapped += _unwrap_redundant_wrappers(doc, is_nav=is_nav)
        if not is_nav:
            result.empty_paragraphs_collapsed = _collapse_consecutive_empty_paragraphs(
                doc, ref_id_set
            )

    if options.chapter_page_breaks and not is_nav:
        result.page_breaks_applied = _apply_opt_in_chapter_page_breaks(doc)

    return result


__all__ = [
    "CHAPTER_BREAK_CLASS",
    "CHAPTER_BREAK_CSS",
    "PROTECTED_ATTR_KEYS",
    "SCRIPT_MEDIA_EXTS",
    "SCRIPT_MEDIA_TAGS",
    "SCRIPT_MEDIA_TYPES",
    "STRIPPED_ATTR_NAMES",
    "XPGT_MEDIA_TYPE",
    "DomCleanResult",
    "OpfPruneResult",
    "clean_dom",
    "collect_css_classes",
    "collect_referenced_ids",
    "prune_opf_scripts_and_media",
    "unwrap_empty_spans",
]
