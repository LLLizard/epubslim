"""XXE-safe strict XHTML recovery parser and compact UTF-8 XHTML serializer.

Strictly pure domain module (zero disk I/O, network, subprocess, or OS path imports).
Every lxml XMLParser explicitly sets resolve_entities=False, no_network=True, load_dtd=False.
Serialization always uses XML mode (never method='html' or pretty_print=True).
"""

from __future__ import annotations

import copy
import html.entities
import re
from typing import Final

from lxml import etree
from lxml import html as lxml_html

XHTML_NS: Final[str] = "http://www.w3.org/1999/xhtml"
EPUB_NS: Final[str] = "http://www.idpf.org/2007/ops"
XML_NS: Final[str] = "http://www.w3.org/XML/1998/namespace"
XLINK_NS: Final[str] = "http://www.w3.org/1999/xlink"
SVG_NS: Final[str] = "http://www.w3.org/2000/svg"

VOID_ELEMENTS: Final[frozenset[str]] = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)

PRESERVE_WHITESPACE_TAGS: Final[frozenset[str]] = frozenset(
    {"pre", "code", "textarea", "style", "script"}
)

BLOCK_LAYOUT_TAGS: Final[frozenset[str]] = frozenset(
    {
        "html",
        "head",
        "body",
        "title",
        "meta",
        "link",
        "style",
        "div",
        "section",
        "article",
        "aside",
        "nav",
        "header",
        "footer",
        "main",
        "p",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "ul",
        "ol",
        "li",
        "dl",
        "dt",
        "dd",
        "table",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "th",
        "td",
        "colgroup",
        "col",
        "caption",
        "blockquote",
        "figure",
        "figcaption",
        "hr",
        "pre",
    }
)

CONTAINER_MINIFY_TAGS: Final[frozenset[str]] = frozenset(
    {
        "html",
        "head",
        "body",
        "div",
        "section",
        "article",
        "aside",
        "nav",
        "header",
        "footer",
        "main",
        "ul",
        "ol",
        "dl",
        "table",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "colgroup",
        "blockquote",
        "figure",
    }
)

_XML_BUILTIN_ENTITIES: Final[frozenset[str]] = frozenset({"amp", "lt", "gt", "quot", "apos"})
_NAMED_ENTITY_RE: Final[re.Pattern[str]] = re.compile(r"&([A-Za-z][A-Za-z0-9]+);")
_XML_DECL_RE: Final[re.Pattern[str]] = re.compile(r"^\s*<\?xml\b[^?]*\?>\s*", re.IGNORECASE)
_ENCODING_DECL_RE: Final[re.Pattern[bytes]] = re.compile(
    rb'encoding\s*=\s*["\']([A-Za-z0-9._-]+)["\']', re.IGNORECASE
)
_DOCTYPE_RE: Final[re.Pattern[str]] = re.compile(
    r"<!DOCTYPE\s+[^\[>]*(?:\[[^\]]*\])?\s*>", re.IGNORECASE | re.DOTALL
)
_VALID_XML_NAME_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z_][A-Za-z0-9._-]*$")


def _safe_xml_parser(*, recover: bool = False) -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        recover=recover,
    )


def local_name(tag: object) -> str:
    """Return the local tag name without Clark namespace prefix."""
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def xhtml_tag(name: str) -> str:
    """Return a Clark-notation XHTML element tag."""
    return f"{{{XHTML_NS}}}{name}"


def _decode_markup(raw: bytes | str) -> str:
    if isinstance(raw, str):
        return raw.lstrip("\ufeff")

    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace").lstrip("\ufeff")

    head_sample = raw[:512]
    enc_match = _ENCODING_DECL_RE.search(head_sample)
    if enc_match:
        declared = enc_match.group(1).decode("ascii", errors="ignore").strip()
        if declared:
            try:
                return raw.decode(declared)
            except (LookupError, UnicodeDecodeError):
                pass

    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _resolve_html_entity(name: str | None) -> str | None:
    """Resolve a standard HTML5/XML named entity without using untrusted DTD definitions."""
    if not name:
        return None
    resolved = html.entities.html5.get(f"{name};")
    if resolved is not None:
        return resolved
    codepoint = html.entities.name2codepoint.get(name)
    if codepoint is not None:
        return chr(codepoint)
    return None


def _replace_html_named_entities(text: str) -> str:
    def _sub(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in _XML_BUILTIN_ENTITIES:
            return match.group(0)
        resolved = _resolve_html_entity(name)
        if resolved is None:
            return match.group(0)
        # Escape XML-significant characters as numeric references so XML remains well-formed.
        return resolved.replace("&", "&#38;").replace("<", "&#60;").replace(">", "&#62;")

    return _NAMED_ENTITY_RE.sub(_sub, text)


def _resolve_or_strip_entities(root: etree._Element) -> None:
    """Resolve standard HTML5 named entity nodes and strip unknown/XXE entity nodes."""
    entities = list(root.iter(etree.Entity))
    for node in entities:
        if isinstance(node, etree._Entity):
            parent = node.getparent()
            if parent is None:
                continue
            resolved = _resolve_html_entity(node.name) or ""
            replacement = resolved + (node.tail or "")
            if replacement:
                prev = node.getprevious()
                if prev is not None:
                    prev.tail = (prev.tail or "") + replacement
                else:
                    parent.text = (parent.text or "") + replacement
            parent.remove(node)


def _convert_attribute_key(raw_key: str, *, in_svg: bool) -> str | None:
    if raw_key.startswith("{"):
        return raw_key
    lower = raw_key.lower()
    if lower == "xmlns" or lower.startswith("xmlns:"):
        return None
    if lower == "xml:lang":
        return f"{{{XML_NS}}}lang"
    if lower == "xml:space":
        return f"{{{XML_NS}}}space"
    if lower == "xml:id":
        return f"{{{XML_NS}}}id"
    if lower.startswith("epub:"):
        attr_local = raw_key.split(":", 1)[1]
        if _VALID_XML_NAME_RE.match(attr_local):
            return f"{{{EPUB_NS}}}{attr_local}"
        return None
    if lower.startswith("xlink:"):
        attr_local = raw_key.split(":", 1)[1]
        if _VALID_XML_NAME_RE.match(attr_local):
            return f"{{{XLINK_NS}}}{attr_local}"
        return None
    if ":" in raw_key:
        # Unknown unmapped namespace prefix from legacy HTML — drop safely.
        return None
    candidate = raw_key if in_svg else lower
    if not _VALID_XML_NAME_RE.match(candidate):
        return None
    return candidate


def _collect_needed_nsmap(root: etree._Element) -> dict[str | None, str]:
    nsmap: dict[str | None, str] = {None: XHTML_NS}
    uses_epub = False
    uses_xlink = False

    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        for key in el.attrib:
            key_str = str(key)
            if key_str.startswith(f"{{{EPUB_NS}}}") or key_str.lower().startswith("epub:"):
                uses_epub = True
            elif key_str.startswith(f"{{{XLINK_NS}}}") or key_str.lower().startswith("xlink:"):
                uses_xlink = True

    if uses_epub:
        nsmap["epub"] = EPUB_NS
    if uses_xlink:
        nsmap["xlink"] = XLINK_NS
    return nsmap


def _rebuild_as_xhtml(
    src: etree._Element,
    *,
    nsmap: dict[str | None, str] | None = None,
    in_svg: bool = False,
) -> etree._Element:
    tag_local = local_name(src.tag)
    is_svg_root = tag_local.lower() == "svg" or (
        isinstance(src.tag, str) and src.tag.startswith(f"{{{SVG_NS}}}")
    )
    child_in_svg = in_svg or is_svg_root

    elem_nsmap: dict[str | None, str] | None
    if child_in_svg:
        target_tag = f"{{{SVG_NS}}}{tag_local}"
        elem_nsmap = {None: SVG_NS} if is_svg_root and not in_svg else None
    else:
        target_tag = xhtml_tag(tag_local.lower())
        elem_nsmap = nsmap

    dst = etree.Element(target_tag, nsmap=elem_nsmap)
    dst.text = src.text

    for raw_key, raw_val in src.attrib.items():
        conv_key = _convert_attribute_key(str(raw_key), in_svg=child_in_svg)
        if conv_key is not None and conv_key not in dst.attrib:
            dst.set(conv_key, str(raw_val))

    for child in src:
        if isinstance(child, etree._Comment):
            comment = etree.Comment(child.text or "")
            comment.tail = child.tail
            dst.append(comment)
        elif isinstance(child, etree._ProcessingInstruction):
            continue
        elif isinstance(child, etree._Entity):
            resolved = _resolve_html_entity(child.name) or ""
            replacement = resolved + (child.tail or "")
            if replacement:
                if len(dst) > 0:
                    dst[-1].tail = (dst[-1].tail or "") + replacement
                else:
                    dst.text = (dst.text or "") + replacement
        elif isinstance(child.tag, str):
            rebuilt_child = _rebuild_as_xhtml(child, in_svg=child_in_svg)
            rebuilt_child.tail = child.tail
            dst.append(rebuilt_child)

    return dst


def _ensure_html_head_body(root: etree._Element) -> etree._Element:
    if local_name(root.tag).lower() != "html":
        wrapper = etree.Element(xhtml_tag("html"), nsmap={None: XHTML_NS})
        head = etree.SubElement(wrapper, xhtml_tag("head"))
        title = etree.SubElement(head, xhtml_tag("title"))
        title.text = ""
        body = etree.SubElement(wrapper, xhtml_tag("body"))
        body.append(root)
        return wrapper

    head_el: etree._Element | None = None
    body_el: etree._Element | None = None
    for child in root:
        if not isinstance(child.tag, str):
            continue
        lname = local_name(child.tag)
        if lname == "head" and head_el is None:
            head_el = child
        elif lname == "body" and body_el is None:
            body_el = child

    if head_el is None:
        head_el = etree.Element(xhtml_tag("head"))
        title_el = etree.SubElement(head_el, xhtml_tag("title"))
        title_el.text = ""
        root.insert(0, head_el)

    if body_el is None:
        body_el = etree.SubElement(root, xhtml_tag("body"))
        # Move any stray non-head content into <body>.
        for child in list(root):
            if child is head_el or child is body_el:
                continue
            root.remove(child)
            body_el.append(child)

    return root


def _has_xhtml_namespace(root: etree._Element) -> bool:
    return isinstance(root.tag, str) and root.tag == xhtml_tag("html")


def parse_xhtml(data: bytes | str, *, repair: bool = True) -> etree._Element:
    """Parse XHTML bytes/str safely (XXE disabled), recovering malformed HTML when repair=True."""
    if isinstance(data, bytes):
        if not data or not data.strip():
            raise ValueError("XHTML document is empty")
        raw_bytes = data
    else:
        if not data or not data.strip():
            raise ValueError("XHTML document is empty")
        raw_bytes = data.encode("utf-8")

    # 1. Attempt strict XXE-safe XML parse first.
    try:
        parsed = etree.fromstring(raw_bytes, parser=_safe_xml_parser(recover=False))
    except etree.XMLSyntaxError as strict_exc:
        if not repair:
            raise ValueError(f"Malformed XHTML document: {strict_exc}") from strict_exc
        parsed = None

    if parsed is not None:
        _resolve_or_strip_entities(parsed)
        if _has_xhtml_namespace(parsed):
            return _ensure_html_head_body(parsed)
        nsmap = _collect_needed_nsmap(parsed)
        rebuilt = _rebuild_as_xhtml(parsed, nsmap=nsmap)
        return _ensure_html_head_body(rebuilt)

    # 2. Recovery pass A: strip XML/DOCTYPE declarations, resolve standard HTML entities,
    #    and retry strict XML parsing (handles valid XHTML that used &nbsp; / &mdash;).
    decoded = _decode_markup(data)
    cleaned = _XML_DECL_RE.sub("", decoded)
    cleaned = _DOCTYPE_RE.sub("", cleaned)
    entity_fixed = _replace_html_named_entities(cleaned)

    try:
        retried = etree.fromstring(
            entity_fixed.encode("utf-8"),
            parser=_safe_xml_parser(recover=False),
        )
    except etree.XMLSyntaxError:
        retried = None

    if retried is not None:
        _resolve_or_strip_entities(retried)
        nsmap = _collect_needed_nsmap(retried)
        rebuilt = _rebuild_as_xhtml(retried, nsmap=nsmap)
        return _ensure_html_head_body(rebuilt)

    # 3. Recovery pass B: parse malformed legacy HTML with lxml.html recovery parser
    #    (which does not perform XML external entity resolution) and normalize to strict XHTML.
    html_parser = lxml_html.HTMLParser(
        encoding="utf-8",
        recover=True,
        remove_comments=False,
    )
    recovered = lxml_html.fromstring(entity_fixed.encode("utf-8"), parser=html_parser)
    nsmap = _collect_needed_nsmap(recovered)
    rebuilt = _rebuild_as_xhtml(recovered, nsmap=nsmap)
    return _ensure_html_head_body(rebuilt)


def _is_block_element(node: etree._Element) -> bool:
    return isinstance(node.tag, str) and local_name(node.tag) in BLOCK_LAYOUT_TAGS


def _minify_inter_block_whitespace(el: etree._Element, *, in_preserve: bool = False) -> None:
    if not isinstance(el.tag, str):
        return
    lname = local_name(el.tag)
    if in_preserve or lname in PRESERVE_WHITESPACE_TAGS:
        return

    if lname in CONTAINER_MINIFY_TAGS and len(el) > 0:
        if el.text is not None and not el.text.strip():
            first_child = el[0]
            if _is_block_element(first_child):
                el.text = None
        children = list(el)
        for idx, child in enumerate(children):
            if child.tail is not None and not child.tail.strip():
                next_sibling = children[idx + 1] if idx + 1 < len(children) else None
                if next_sibling is None:
                    if _is_block_element(child):
                        child.tail = None
                elif _is_block_element(child) or _is_block_element(next_sibling):
                    child.tail = None

    for child in el:
        if isinstance(child.tag, str):
            _minify_inter_block_whitespace(child, in_preserve=False)


def _normalize_empty_elements_for_xhtml(root: etree._Element) -> None:
    """Keep void tags self-closing (<br/>) and expand empty non-void HTML tags (<title></title>)."""
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if el.tag.startswith(f"{{{SVG_NS}}}"):
            continue
        lname = local_name(el.tag)
        if lname in VOID_ELEMENTS:
            if len(el) == 0:
                el.text = None
        elif len(el) == 0 and el.text is None:
            el.text = ""


def serialize_xhtml(
    root: etree._Element,
    *,
    minify: bool = True,
    in_place: bool = False,
) -> bytes:
    """Serialize an XHTML element tree to compact, strictly valid UTF-8 XML bytes.

    Never falls back to HTML5 method='html' and never applies pretty_print=True.
    When ``in_place=True``, transforms ``root`` directly without cloning the tree.
    """
    work_root = root if in_place else copy.deepcopy(root)
    _resolve_or_strip_entities(work_root)
    if minify:
        _minify_inter_block_whitespace(work_root)
    _normalize_empty_elements_for_xhtml(work_root)

    serialized: bytes = etree.tostring(
        work_root,
        encoding="utf-8",
        xml_declaration=True,
        method="xml",
        pretty_print=False,
    )
    return serialized


__all__ = [
    "BLOCK_LAYOUT_TAGS",
    "EPUB_NS",
    "PRESERVE_WHITESPACE_TAGS",
    "SVG_NS",
    "VOID_ELEMENTS",
    "XHTML_NS",
    "XLINK_NS",
    "XML_NS",
    "local_name",
    "parse_xhtml",
    "serialize_xhtml",
    "xhtml_tag",
]
