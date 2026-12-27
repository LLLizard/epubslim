"""Pure in-memory TOC repair and bidirectional EPUB 2 (NCX) + EPUB 3 (NAV) synchronization.

Parses existing toc.ncx and nav.xhtml preserving full nested hierarchy, validates and repairs
broken links (case-insensitive paths, URL-encoding mismatches, post-chapter-split redirects,
stripping missing #fragments while keeping valid targets, dropping dead missing-file entries
with warnings), rebuilds from spine <h1>/<h2> headings when no usable TOC exists, and renders
deterministic synchronized EPUB 2 + EPUB 3 navigation documents registered in OPF.

Strictly pure domain logic: zero disk I/O, network, subprocess, stdout/stderr, or forbidden
OS/URL imports. Runs identically in local Python 3.12+ and Pyodide.
"""

from __future__ import annotations

import copy
import posixpath
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from lxml import etree

from epubslim.core.metadata import OPF_NS
from epubslim.core.xhtml import EPUB_NS, XHTML_NS, XML_NS, local_name, xhtml_tag

NCX_NS: Final[str] = "http://www.daisy.org/z3986/2005/ncx/"
DEFAULT_TOC_TITLE: Final[str] = "Table of Contents"
DEFAULT_TOC_UID: Final[str] = "urn:epubslim:toc"

_XML_ID_KEY: Final[str] = f"{{{XML_NS}}}id"
_XML_LANG_KEY: Final[str] = f"{{{XML_NS}}}lang"
_EPUB_TYPE_KEY: Final[str] = f"{{{EPUB_NS}}}type"

_PERCENT_HEX_RE: Final[re.Pattern[str]] = re.compile(r"(?:%[0-9A-Fa-f]{2})+")
_EXTERNAL_SCHEME_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_WHITESPACE_RE: Final[re.Pattern[str]] = re.compile(r"\s+")

_NON_TOC_NAV_TYPES: Final[frozenset[str]] = frozenset(
    {"landmarks", "page-list", "loi", "lot", "loa", "lov"}
)
_NON_TOC_NAV_ROLES: Final[frozenset[str]] = frozenset(
    {"doc-landmarks", "doc-pagelist", "doc-lot", "doc-loi"}
)
_NON_TOC_NAV_IDS: Final[frozenset[str]] = frozenset(
    {"landmarks", "page-list", "pagelist", "loi", "lot"}
)


@dataclass(frozen=True)
class TocNode:
    """Single node in a hierarchical table of contents."""

    title: str
    href: str
    children: tuple[TocNode, ...] = ()


@dataclass(frozen=True)
class TocRepairResult:
    """Result of validating and repairing a TOC tree against actual EPUB targets."""

    nodes: tuple[TocNode, ...]
    repaired_links: int = 0
    dropped_links: int = 0
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class TocSyncResult:
    """Outcome of repairing and/or synchronizing EPUB 2 (NCX) and EPUB 3 (NAV) TOCs."""

    status: str
    nodes: tuple[TocNode, ...]
    ncx_bytes: bytes | None = None
    nav_doc: etree._Element | None = None
    repaired_links: int = 0
    dropped_links: int = 0
    warnings: tuple[str, ...] = ()


def _safe_xml_parser(*, recover: bool = True) -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        recover=recover,
    )


def parse_ncx_bytes(raw_bytes: bytes) -> etree._Element:
    """Parse raw toc.ncx bytes with an XXE-safe XML parser."""
    if not raw_bytes or not raw_bytes.strip():
        raise ValueError("Empty NCX document")
    root = etree.fromstring(raw_bytes, parser=_safe_xml_parser(recover=True))
    if root is None:
        raise ValueError("Unable to parse NCX XML")
    return root


def _collapse_ws(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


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


def _is_valid_encoded_href_part(raw_part: str) -> bool:
    """Return True if raw_part has no unencoded whitespace and only valid UTF-8 %XX escapes."""
    if any(ch.isspace() for ch in raw_part):
        return False
    if "%" not in raw_part:
        return True

    pos = 0
    for match in _PERCENT_HEX_RE.finditer(raw_part):
        if "%" in raw_part[pos : match.start()]:
            return False
        hex_str = match.group(0).replace("%", "")
        try:
            bytes.fromhex(hex_str).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return False
        pos = match.end()
    return "%" not in raw_part[pos:]


def decode_toc_nodes(nodes: Sequence[TocNode]) -> tuple[TocNode, ...]:
    """Decode one layer of percent-encoding on local TOC paths without repairing links.

    Used when synchronizing EPUB 2/3 TOCs with repair_broken_toc=False so rendering
    relative hrefs never double-encodes already percent-encoded paths (e.g. %20 -> %2520).
    """
    decoded: list[TocNode] = []
    for node in nodes:
        href = node.href
        if href:
            parts = _split_href_parts(href)
            if parts is not None:
                path_part, query_part, fragment = parts
                decoded_path = _unquote_percent(path_part)
                href = f"{decoded_path}{query_part}"
                if fragment:
                    href = f"{href}#{fragment}"
        decoded.append(
            TocNode(
                title=node.title,
                href=href,
                children=decode_toc_nodes(node.children),
            )
        )
    return tuple(decoded)


def _split_href_parts(raw_href: str) -> tuple[str, str, str] | None:
    """Split a local href into (path_part, query_part, fragment_part), or None if external."""
    cleaned = raw_href.strip()
    if not cleaned:
        return None
    if _EXTERNAL_SCHEME_RE.match(cleaned):
        return None

    if "#" in cleaned:
        before_hash, fragment = cleaned.split("#", 1)
    else:
        before_hash, fragment = cleaned, ""

    if "?" in before_hash:
        path_part, query_body = before_hash.split("?", 1)
        query_part = f"?{query_body}"
    else:
        path_part, query_part = before_hash, ""

    return path_part.strip(), query_part, fragment


def _resolve_raw_href(base_arc_path: str, raw_href: str) -> str:
    """Resolve a relative href against base_arc_path while preserving raw case/encoding."""
    cleaned = raw_href.strip()
    if not cleaned:
        return ""
    parts = _split_href_parts(cleaned)
    if parts is None:
        return cleaned

    path_part, query_part, fragment = parts
    if not path_part:
        resolved_path = posixpath.normpath(base_arc_path)
    elif path_part.startswith("/") or "\x00" in path_part or "\\" in path_part:
        return cleaned
    else:
        base_dir = posixpath.dirname(posixpath.normpath(base_arc_path))
        joined = posixpath.join(base_dir, path_part) if base_dir and base_dir != "." else path_part
        resolved_path = posixpath.normpath(joined)

    result = f"{resolved_path}{query_part}"
    if fragment:
        result = f"{result}#{fragment}"
    return result


def _make_relative_href(from_arc_path: str, target_href: str) -> str:
    """Build an encoded relative href from from_arc_path to an archive-relative target_href."""
    cleaned = target_href.strip()
    if _EXTERNAL_SCHEME_RE.match(cleaned):
        return cleaned
    path_part, _, fragment = cleaned.partition("#")
    from_dir = posixpath.dirname(posixpath.normpath(from_arc_path))
    target_norm = posixpath.normpath(path_part)
    rel = posixpath.relpath(target_norm, from_dir) if from_dir and from_dir != "." else target_norm
    encoded = _quote_href_path(rel)
    if fragment:
        return f"{encoded}#{fragment}"
    return encoded


def _fallback_title_for_href(href: str) -> str:
    path_part, _, _ = href.partition("#")
    base = posixpath.basename(path_part)
    stem, _ = posixpath.splitext(base)
    cleaned = _collapse_ws(_unquote_percent(stem).replace("_", " ").replace("-", " "))
    return cleaned or "Section"


def _ncx_navpoint_to_node(navpoint: etree._Element, ncx_arc_path: str) -> TocNode | None:
    title = ""
    raw_src = ""
    children: list[TocNode] = []

    for child in navpoint:
        if not isinstance(child.tag, str):
            continue
        lname = local_name(child.tag).lower()
        if lname == "navlabel" and not title:
            for sub in child:
                if isinstance(sub.tag, str) and local_name(sub.tag).lower() == "text":
                    title = _collapse_ws("".join(sub.itertext()))
                    break
            if not title:
                title = _collapse_ws("".join(child.itertext()))
        elif lname == "content" and not raw_src:
            raw_src = (child.get("src") or "").strip()
        elif lname == "navpoint":
            parsed_child = _ncx_navpoint_to_node(child, ncx_arc_path)
            if parsed_child is not None:
                children.append(parsed_child)

    resolved_href = _resolve_raw_href(ncx_arc_path, raw_src) if raw_src else ""
    if not title and resolved_href:
        title = _fallback_title_for_href(resolved_href)
    if not title and not resolved_href and not children:
        return None

    return TocNode(
        title=title or "Section",
        href=resolved_href,
        children=tuple(children),
    )


def parse_ncx_toc(ncx_root: etree._Element, ncx_arc_path: str) -> tuple[TocNode, ...]:
    """Parse an EPUB 2 toc.ncx XML tree into a nested TocNode hierarchy."""
    nav_map: etree._Element | None = None
    for el in ncx_root.iter():
        if isinstance(el.tag, str) and local_name(el.tag).lower() == "navmap":
            nav_map = el
            break
    if nav_map is None:
        return ()

    nodes: list[TocNode] = []
    for child in nav_map:
        if isinstance(child.tag, str) and local_name(child.tag).lower() == "navpoint":
            node = _ncx_navpoint_to_node(child, ncx_arc_path)
            if node is not None:
                nodes.append(node)
    return tuple(nodes)


def _is_non_toc_nav(nav: etree._Element) -> bool:
    epub_type = set((nav.get(_EPUB_TYPE_KEY) or nav.get("epub:type") or "").lower().split())
    if epub_type and "toc" not in epub_type:
        return True
    if epub_type & _NON_TOC_NAV_TYPES:
        return True
    role = set((nav.get("role") or "").lower().split())
    if role and "doc-toc" not in role and (role & _NON_TOC_NAV_ROLES):
        return True
    nav_id = (nav.get("id") or "").strip().lower()
    return nav_id in _NON_TOC_NAV_IDS


def _find_toc_nav_element(nav_doc: etree._Element) -> etree._Element | None:
    nav_elements = [
        el
        for el in nav_doc.iter()
        if isinstance(el.tag, str) and local_name(el.tag).lower() == "nav"
    ]
    if not nav_elements:
        return None

    for nav in nav_elements:
        epub_type = (nav.get(_EPUB_TYPE_KEY) or nav.get("epub:type") or "").lower().split()
        if "toc" in epub_type:
            return nav

    for nav in nav_elements:
        role = (nav.get("role") or "").lower().split()
        nav_id = (nav.get("id") or "").strip().lower()
        if "doc-toc" in role or nav_id == "toc":
            return nav

    for nav in nav_elements:
        if _is_non_toc_nav(nav):
            continue
        if any(
            isinstance(sub.tag, str) and local_name(sub.tag).lower() == "ol" for sub in nav.iter()
        ):
            return nav

    return None


def _nav_ol_to_nodes(ol_el: etree._Element, nav_arc_path: str) -> tuple[TocNode, ...]:
    nodes: list[TocNode] = []
    for child in ol_el:
        if not isinstance(child.tag, str) or local_name(child.tag).lower() != "li":
            continue

        title = ""
        raw_href = ""
        children: list[TocNode] = []

        for sub in child:
            if not isinstance(sub.tag, str):
                continue
            lname = local_name(sub.tag).lower()
            if lname == "a" and not raw_href and not title:
                title = _collapse_ws("".join(sub.itertext()))
                raw_href = (sub.get("href") or "").strip()
            elif lname == "span" and not title and not raw_href:
                title = _collapse_ws("".join(sub.itertext()))
            elif lname == "ol":
                children.extend(_nav_ol_to_nodes(sub, nav_arc_path))

        if not title and not raw_href:
            direct_text = _collapse_ws(child.text or "")
            if direct_text:
                title = direct_text

        resolved_href = _resolve_raw_href(nav_arc_path, raw_href) if raw_href else ""
        if not title and resolved_href:
            title = _fallback_title_for_href(resolved_href)
        if not title and not resolved_href and not children:
            continue

        nodes.append(
            TocNode(
                title=title or "Section",
                href=resolved_href,
                children=tuple(children),
            )
        )
    return tuple(nodes)


def parse_nav_toc(nav_doc: etree._Element, nav_arc_path: str) -> tuple[TocNode, ...]:
    """Parse an EPUB 3 nav.xhtml document's <nav epub:type='toc'> into a nested TocNode tree."""
    toc_nav = _find_toc_nav_element(nav_doc)
    if toc_nav is None:
        return ()

    top_ols = [
        child
        for child in toc_nav
        if isinstance(child.tag, str) and local_name(child.tag).lower() == "ol"
    ]
    if not top_ols:
        first_ol = next(
            (
                el
                for el in toc_nav.iter()
                if isinstance(el.tag, str) and local_name(el.tag).lower() == "ol"
            ),
            None,
        )
        if first_ol is not None:
            top_ols = [first_ol]

    nodes: list[TocNode] = []
    for ol_el in top_ols:
        nodes.extend(_nav_ol_to_nodes(ol_el, nav_arc_path))
    return tuple(nodes)


def _is_safe_archive_rel(path: str) -> bool:
    if not path or path.startswith("/") or "\x00" in path or "\\" in path:
        return False
    norm = posixpath.normpath(path)
    return not (norm in {"", "."} or norm == ".." or norm.startswith("../"))


def repair_toc_tree(
    nodes: Sequence[TocNode],
    doc_ids: Mapping[str, Collection[str]],
    *,
    valid_paths: Collection[str] | None = None,
    split_first_chunk: Mapping[str, str] | None = None,
    id_to_chunk: Mapping[tuple[str, str], str] | None = None,
) -> TocRepairResult:
    """Validate and repair every TOC node against actual archive XHTML paths and element IDs.

    Resolves case-insensitive path mismatches, URL-encoding mismatches, and post-chapter-split
    redirects; strips missing #fragments while keeping valid target files; drops dead missing-file
    entries with warnings (promoting any valid nested children so chapters are never lost).
    """
    norm_doc_ids: dict[str, frozenset[str]] = {
        posixpath.normpath(path): frozenset(ids) for path, ids in doc_ids.items()
    }
    raw_valid = valid_paths if valid_paths is not None else norm_doc_ids.keys()
    actual_paths: set[str] = {posixpath.normpath(path) for path in raw_valid}
    lower_to_actual: dict[str, str] = {path.lower(): path for path in sorted(actual_paths)}

    split_first_lower: dict[str, str] = {}
    if split_first_chunk:
        for orig, first in split_first_chunk.items():
            split_first_lower[posixpath.normpath(orig).lower()] = posixpath.normpath(first)

    id_chunk_lower: dict[tuple[str, str], str] = {}
    chunk_to_orig_lower: dict[str, str] = {}
    if id_to_chunk:
        for (orig, el_id), chunk in id_to_chunk.items():
            orig_low = posixpath.normpath(orig).lower()
            chunk_norm = posixpath.normpath(chunk)
            id_chunk_lower[(orig_low, el_id)] = chunk_norm
            chunk_to_orig_lower[chunk_norm.lower()] = orig_low
    for orig_low, first_chunk in split_first_lower.items():
        chunk_to_orig_lower.setdefault(first_chunk.lower(), orig_low)

    repaired_count = 0
    dropped_count = 0
    warnings: list[str] = []

    def _resolve_candidate(
        candidate_path: str,
        fragment: str,
        unquoted_fragment: str,
    ) -> tuple[str | None, bool]:
        if not _is_safe_archive_rel(candidate_path):
            return None, False
        norm = posixpath.normpath(candidate_path)
        if norm in actual_paths:
            return norm, False

        norm_low = norm.lower()
        if norm_low in split_first_lower:
            target_chunk: str | None = None
            if fragment:
                target_chunk = id_chunk_lower.get((norm_low, fragment)) or id_chunk_lower.get(
                    (norm_low, unquoted_fragment)
                )
            if target_chunk is None:
                target_chunk = split_first_lower[norm_low]
            if target_chunk in actual_paths:
                return target_chunk, True
            if target_chunk.lower() in lower_to_actual:
                return lower_to_actual[target_chunk.lower()], True

        if norm_low in lower_to_actual:
            return lower_to_actual[norm_low], True

        return None, False

    def _repair_list(items: Sequence[TocNode]) -> tuple[TocNode, ...]:
        nonlocal repaired_count, dropped_count
        out: list[TocNode] = []

        for node in items:
            repaired_children = _repair_list(node.children)

            if not node.href.strip():
                if repaired_children:
                    out.append(TocNode(title=node.title, href="", children=repaired_children))
                else:
                    dropped_count += 1
                    warnings.append(
                        f"Dropped empty TOC entry {node.title!r} with no target href or children"
                    )
                continue

            parts = _split_href_parts(node.href)
            if parts is None:
                dropped_count += 1
                warnings.append(
                    f"Dropped TOC entry {node.title!r} pointing to unsupported target {node.href!r}"
                )
                out.extend(repaired_children)
                continue

            path_part, query_part, fragment = parts
            unquoted_path = _unquote_percent(path_part)
            unquoted_fragment = _unquote_percent(fragment) if fragment else ""

            actual_path, resolved_via_fix = _resolve_candidate(
                unquoted_path, fragment, unquoted_fragment
            )
            was_repaired = resolved_via_fix or bool(query_part)

            if actual_path is None and "%" in unquoted_path:
                double_unquoted = _unquote_percent(unquoted_path)
                actual_path, _ = _resolve_candidate(double_unquoted, fragment, unquoted_fragment)
                if actual_path is not None:
                    was_repaired = True

            if actual_path is None:
                dropped_count += 1
                warnings.append(
                    f"Dropped dead TOC entry {node.title!r} pointing to missing target "
                    f"{node.href!r}"
                )
                out.extend(repaired_children)
                continue

            if not was_repaired and not _is_valid_encoded_href_part(path_part):
                was_repaired = True

            final_fragment = ""
            if fragment:
                ids = norm_doc_ids.get(actual_path, frozenset())
                if fragment in ids:
                    final_fragment = fragment
                elif unquoted_fragment in ids:
                    final_fragment = unquoted_fragment
                    if not _is_valid_encoded_href_part(fragment):
                        was_repaired = True
                else:
                    # Check if fragment moved to a sibling chunk of the same split chapter.
                    orig_low = chunk_to_orig_lower.get(actual_path.lower())
                    relocated_chunk: str | None = None
                    matched_frag: str | None = None
                    if orig_low is not None:
                        if (orig_low, fragment) in id_chunk_lower:
                            relocated_chunk = id_chunk_lower[(orig_low, fragment)]
                            matched_frag = fragment
                        elif (orig_low, unquoted_fragment) in id_chunk_lower:
                            relocated_chunk = id_chunk_lower[(orig_low, unquoted_fragment)]
                            matched_frag = unquoted_fragment

                    if (
                        relocated_chunk is not None
                        and matched_frag is not None
                        and relocated_chunk in actual_paths
                        and matched_frag in norm_doc_ids.get(relocated_chunk, frozenset())
                    ):
                        actual_path = relocated_chunk
                        final_fragment = matched_frag
                        was_repaired = True
                    else:
                        # Strip broken #fragment rather than deleting a valid file entry.
                        final_fragment = ""
                        was_repaired = True

            if was_repaired:
                repaired_count += 1

            canonical_href = f"{actual_path}#{final_fragment}" if final_fragment else actual_path
            out.append(TocNode(title=node.title, href=canonical_href, children=repaired_children))

        return tuple(out)

    repaired_nodes = _repair_list(nodes)
    return TocRepairResult(
        nodes=repaired_nodes,
        repaired_links=repaired_count,
        dropped_links=dropped_count,
        warnings=tuple(warnings),
    )


def _count_nodes(nodes: Sequence[TocNode]) -> int:
    return sum(1 + _count_nodes(node.children) for node in nodes)


def _max_depth(nodes: Sequence[TocNode]) -> int:
    if not nodes:
        return 0
    return max(1 + _max_depth(node.children) for node in nodes)


def _extract_doc_title(doc: etree._Element) -> str:
    for el in doc.iter():
        if isinstance(el.tag, str) and local_name(el.tag).lower() == "title":
            text = _collapse_ws("".join(el.itertext()))
            if text:
                return text
    return ""


def _heading_id(el: etree._Element) -> str:
    return (el.get("id") or el.get(_XML_ID_KEY) or "").strip()


def build_toc_from_spine_headings(
    spine_docs: Sequence[tuple[str, etree._Element]],
) -> tuple[TocNode, ...]:
    """Rebuild a nested TOC hierarchy from spine <h1>/<h2> headings (fallback: title/stem)."""
    top_nodes: list[TocNode] = []

    for raw_arc, doc in spine_docs:
        arc_path = posixpath.normpath(raw_arc)
        body = next(
            (
                child
                for child in doc
                if isinstance(child.tag, str) and local_name(child.tag).lower() == "body"
            ),
            doc,
        )

        doc_entries: list[tuple[int, str, str]] = []
        for el in body.iter():
            if not isinstance(el.tag, str):
                continue
            lname = local_name(el.tag).lower()
            if lname not in {"h1", "h2"}:
                continue
            text = _collapse_ws("".join(el.itertext()))
            if not text:
                continue
            h_id = _heading_id(el)
            href = f"{arc_path}#{h_id}" if h_id else arc_path
            level = 1 if lname == "h1" else 2
            doc_entries.append((level, text, href))

        if not doc_entries:
            title = _extract_doc_title(doc) or _fallback_title_for_href(arc_path)
            top_nodes.append(TocNode(title=title, href=arc_path))
            continue

        current_h1: tuple[str, str, list[TocNode]] | None = None
        for level, text, href in doc_entries:
            if level == 1:
                if current_h1 is not None:
                    top_nodes.append(
                        TocNode(
                            title=current_h1[0], href=current_h1[1], children=tuple(current_h1[2])
                        )
                    )
                current_h1 = (text, href, [])
            elif current_h1 is not None:
                current_h1[2].append(TocNode(title=text, href=href))
            else:
                top_nodes.append(TocNode(title=text, href=href))

        if current_h1 is not None:
            top_nodes.append(
                TocNode(title=current_h1[0], href=current_h1[1], children=tuple(current_h1[2]))
            )

    return tuple(top_nodes)


def select_richest_toc(
    nav_nodes: Sequence[TocNode],
    ncx_nodes: Sequence[TocNode],
    spine_docs: Sequence[tuple[str, etree._Element]],
) -> tuple[tuple[TocNode, ...], str]:
    """Select the richest valid TOC hierarchy, preferring nav.xhtml on ties or rebuilding.

    Returns (selected_nodes, source) where source is one of "nav", "ncx", or "rebuilt".
    """
    nav_tuple = tuple(nav_nodes)
    ncx_tuple = tuple(ncx_nodes)

    if nav_tuple and ncx_tuple:
        nav_score = (_count_nodes(nav_tuple), _max_depth(nav_tuple))
        ncx_score = (_count_nodes(ncx_tuple), _max_depth(ncx_tuple))
        if ncx_score > nav_score:
            return ncx_tuple, "ncx"
        return nav_tuple, "nav"

    if nav_tuple:
        return nav_tuple, "nav"
    if ncx_tuple:
        return ncx_tuple, "ncx"

    return build_toc_from_spine_headings(spine_docs), "rebuilt"


def _first_valid_href(node: TocNode) -> str:
    if node.href:
        return node.href
    for child in node.children:
        found = _first_valid_href(child)
        if found:
            return found
    return ""


def render_toc_ncx(
    nodes: Sequence[TocNode],
    ncx_arc_path: str,
    *,
    title: str = DEFAULT_TOC_TITLE,
    uid: str = DEFAULT_TOC_UID,
) -> bytes:
    """Render a deterministic EPUB 2 toc.ncx XML byte payload preserving nested hierarchy."""
    ncx_ns_prefix = f"{{{NCX_NS}}}"
    root = etree.Element(f"{ncx_ns_prefix}ncx", nsmap={None: NCX_NS}, version="2005-1")

    depth = max(1, _max_depth(nodes))
    head = etree.SubElement(root, f"{ncx_ns_prefix}head")
    etree.SubElement(head, f"{ncx_ns_prefix}meta", name="dtb:uid", content=uid or DEFAULT_TOC_UID)
    etree.SubElement(head, f"{ncx_ns_prefix}meta", name="dtb:depth", content=str(depth))
    etree.SubElement(head, f"{ncx_ns_prefix}meta", name="dtb:totalPageCount", content="0")
    etree.SubElement(head, f"{ncx_ns_prefix}meta", name="dtb:maxPageNumber", content="0")

    doc_title = etree.SubElement(root, f"{ncx_ns_prefix}docTitle")
    doc_title_text = etree.SubElement(doc_title, f"{ncx_ns_prefix}text")
    doc_title_text.text = title.strip() or DEFAULT_TOC_TITLE

    nav_map = etree.SubElement(root, f"{ncx_ns_prefix}navMap")
    play_order = [0]

    def _append_points(parent: etree._Element, items: Sequence[TocNode]) -> None:
        for node in items:
            effective_href = _first_valid_href(node)
            if not effective_href:
                continue
            play_order[0] += 1
            idx = play_order[0]
            np = etree.SubElement(
                parent,
                f"{ncx_ns_prefix}navPoint",
                id=f"navPoint-{idx}",
                playOrder=str(idx),
            )
            label = etree.SubElement(np, f"{ncx_ns_prefix}navLabel")
            label_text = etree.SubElement(label, f"{ncx_ns_prefix}text")
            label_text.text = node.title
            etree.SubElement(
                np,
                f"{ncx_ns_prefix}content",
                src=_make_relative_href(ncx_arc_path, effective_href),
            )
            if node.children:
                _append_points(np, node.children)

    _append_points(nav_map, nodes)

    xml_bytes: bytes = etree.tostring(
        root,
        encoding="utf-8",
        xml_declaration=True,
        method="xml",
        pretty_print=False,
    )
    return xml_bytes


def _build_nav_ol(nodes: Sequence[TocNode], nav_arc_path: str) -> etree._Element:
    ol = etree.Element(xhtml_tag("ol"))
    for node in nodes:
        li = etree.SubElement(ol, xhtml_tag("li"))
        if node.href:
            anchor = etree.SubElement(
                li,
                xhtml_tag("a"),
                href=_make_relative_href(nav_arc_path, node.href),
            )
            anchor.text = node.title
        else:
            span = etree.SubElement(li, xhtml_tag("span"))
            span.text = node.title
        if node.children:
            li.append(_build_nav_ol(node.children, nav_arc_path))
    return ol


def render_nav_xhtml(
    nodes: Sequence[TocNode],
    nav_arc_path: str,
    *,
    title: str = DEFAULT_TOC_TITLE,
    language: str | None = None,
    direction: str | None = None,
    existing_nav_doc: etree._Element | None = None,
) -> etree._Element:
    """Create or update an EPUB 3 nav.xhtml document preserving nested hierarchy."""
    clean_title = title.strip() or DEFAULT_TOC_TITLE
    new_ol = _build_nav_ol(nodes, nav_arc_path)

    if existing_nav_doc is not None:
        doc = copy.deepcopy(existing_nav_doc)
        # Ensure epub namespace is declared on root if missing.
        if EPUB_NS not in doc.nsmap.values():
            nsmap: dict[str | None, str] = {k: v for k, v in doc.nsmap.items() if v is not None}
            nsmap.setdefault(None, XHTML_NS)
            nsmap["epub"] = EPUB_NS
            rebuilt_root = etree.Element(doc.tag, nsmap=nsmap)
            for k, v in doc.attrib.items():
                rebuilt_root.set(k, v)
            rebuilt_root.text = doc.text
            for child in list(doc):
                rebuilt_root.append(child)
            doc = rebuilt_root

        toc_nav = _find_toc_nav_element(doc)
        if toc_nav is not None:
            toc_nav.set(_EPUB_TYPE_KEY, "toc")
            heading: etree._Element | None = next(
                (
                    child
                    for child in toc_nav
                    if isinstance(child.tag, str)
                    and local_name(child.tag).lower() in {"h1", "h2", "h3", "h4", "h5", "h6"}
                ),
                None,
            )
            for child in list(toc_nav):
                if child is not heading:
                    toc_nav.remove(child)
            toc_nav.text = None
            if heading is None:
                heading = etree.SubElement(toc_nav, xhtml_tag("h1"))
                heading.text = clean_title
            toc_nav.append(new_ol)
            return doc

        body = next(
            (
                child
                for child in doc
                if isinstance(child.tag, str) and local_name(child.tag).lower() == "body"
            ),
            None,
        )
        if body is None:
            body = etree.SubElement(doc, xhtml_tag("body"))
        nav_el = etree.SubElement(body, xhtml_tag("nav"), id="toc")
        nav_el.set(_EPUB_TYPE_KEY, "toc")
        h1 = etree.SubElement(nav_el, xhtml_tag("h1"))
        h1.text = clean_title
        nav_el.append(new_ol)
        return doc

    root_nsmap: dict[str | None, str] = {None: XHTML_NS, "epub": EPUB_NS}
    html = etree.Element(xhtml_tag("html"), nsmap=root_nsmap)
    if language:
        html.set(_XML_LANG_KEY, language)
        html.set("lang", language)
    if direction in {"rtl", "ltr"}:
        html.set("dir", direction)

    head = etree.SubElement(html, xhtml_tag("head"))
    title_el = etree.SubElement(head, xhtml_tag("title"))
    title_el.text = clean_title

    body = etree.SubElement(html, xhtml_tag("body"))
    nav_el = etree.SubElement(body, xhtml_tag("nav"), id="toc")
    nav_el.set(_EPUB_TYPE_KEY, "toc")
    h1 = etree.SubElement(nav_el, xhtml_tag("h1"))
    h1.text = clean_title
    nav_el.append(new_ol)
    return html


def _resolve_opf_item_arc(opf_arc_path: str, href: str) -> str:
    unquoted = _unquote_percent(href).strip()
    opf_dir = posixpath.dirname(posixpath.normpath(opf_arc_path))
    joined = posixpath.join(opf_dir, unquoted) if opf_dir and opf_dir != "." else unquoted
    return posixpath.normpath(joined)


def _allocate_manifest_id(base: str, used_ids: set[str]) -> str:
    if base not in used_ids:
        used_ids.add(base)
        return base
    idx = 1
    while f"{base}-{idx}" in used_ids:
        idx += 1
    chosen = f"{base}-{idx}"
    used_ids.add(chosen)
    return chosen


def register_toc_in_opf(
    opf_root: etree._Element,
    opf_arc_path: str,
    *,
    ncx_arc_path: str | None = None,
    nav_arc_path: str | None = None,
) -> tuple[str | None, str | None]:
    """Register or update toc.ncx and nav.xhtml in OPF <manifest> and <spine toc='...'>."""
    manifest = next(
        (
            el
            for el in opf_root.iter()
            if isinstance(el.tag, str) and local_name(el.tag).lower() == "manifest"
        ),
        None,
    )
    spine = next(
        (
            el
            for el in opf_root.iter()
            if isinstance(el.tag, str) and local_name(el.tag).lower() == "spine"
        ),
        None,
    )
    if manifest is None:
        return None, None

    opf_ns_prefix = f"{{{OPF_NS}}}" if "}" in str(opf_root.tag) else ""
    used_ids: set[str] = set()
    items: list[etree._Element] = []
    for child in manifest:
        if isinstance(child.tag, str) and local_name(child.tag).lower() == "item":
            items.append(child)
            item_id = (child.get("id") or "").strip()
            if item_id:
                used_ids.add(item_id)

    ncx_id: str | None = None
    if ncx_arc_path is not None:
        ncx_norm = posixpath.normpath(ncx_arc_path)
        ncx_opf_href = _make_relative_href(opf_arc_path, ncx_norm)
        existing_ncx: etree._Element | None = None
        for item in items:
            media_type = (item.get("media-type") or "").strip().lower()
            href = (item.get("href") or "").strip()
            resolved = _resolve_opf_item_arc(opf_arc_path, href) if href else ""
            if resolved == ncx_norm or media_type == "application/x-dtbncx+xml":
                existing_ncx = item
                break

        if existing_ncx is not None:
            existing_ncx.set("href", ncx_opf_href)
            existing_ncx.set("media-type", "application/x-dtbncx+xml")
            ncx_id = (existing_ncx.get("id") or "").strip()
            if not ncx_id:
                ncx_id = _allocate_manifest_id("ncx", used_ids)
                existing_ncx.set("id", ncx_id)
        else:
            ncx_id = _allocate_manifest_id("ncx", used_ids)
            new_ncx_item = etree.SubElement(
                manifest,
                f"{opf_ns_prefix}item",
                id=ncx_id,
                href=ncx_opf_href,
            )
            new_ncx_item.set("media-type", "application/x-dtbncx+xml")
            items.append(new_ncx_item)

        if spine is not None and ncx_id:
            spine.set("toc", ncx_id)

    nav_id: str | None = None
    if nav_arc_path is not None:
        nav_norm = posixpath.normpath(nav_arc_path)
        nav_opf_href = _make_relative_href(opf_arc_path, nav_norm)
        existing_nav: etree._Element | None = None
        for item in items:
            props = set((item.get("properties") or "").split())
            href = (item.get("href") or "").strip()
            resolved = _resolve_opf_item_arc(opf_arc_path, href) if href else ""
            if "nav" in props or resolved == nav_norm:
                existing_nav = item
                break

        if existing_nav is not None:
            existing_nav.set("href", nav_opf_href)
            existing_nav.set("media-type", "application/xhtml+xml")
            props_list = (existing_nav.get("properties") or "").split()
            if "nav" not in props_list:
                props_list.append("nav")
            existing_nav.set("properties", " ".join(props_list))
            nav_id = (existing_nav.get("id") or "").strip()
            if not nav_id:
                nav_id = _allocate_manifest_id("nav", used_ids)
                existing_nav.set("id", nav_id)
        else:
            nav_id = _allocate_manifest_id("nav", used_ids)
            new_nav_item = etree.SubElement(
                manifest,
                f"{opf_ns_prefix}item",
                id=nav_id,
                href=nav_opf_href,
                properties="nav",
            )
            new_nav_item.set("media-type", "application/xhtml+xml")
            items.append(new_nav_item)

    return ncx_id, nav_id


__all__ = [
    "DEFAULT_TOC_TITLE",
    "DEFAULT_TOC_UID",
    "NCX_NS",
    "TocNode",
    "TocRepairResult",
    "TocSyncResult",
    "build_toc_from_spine_headings",
    "decode_toc_nodes",
    "parse_nav_toc",
    "parse_ncx_bytes",
    "parse_ncx_toc",
    "register_toc_in_opf",
    "render_nav_xhtml",
    "render_toc_ncx",
    "repair_toc_tree",
    "select_richest_toc",
]
