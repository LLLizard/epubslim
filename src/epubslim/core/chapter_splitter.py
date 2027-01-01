"""Pure in-memory oversized XHTML chapter splitter with referential integrity.

Splits spine XHTML chapters exceeding chapter_max_kb along semantic boundaries first
(<h1>/<h2>/<h3>/<section>/<hr/>), falling back to top-level block boundaries while
respecting the 1.25x hard cap and never splitting inside inline elements, table rows,
or list items. Clones <head> into every chunk, updates OPF <manifest>/<spine>/<guide>,
and rewrites internal #fragment links across XHTML, nav.xhtml, and toc.ncx.

Strictly pure domain logic: zero disk I/O, network, subprocess, stdout/stderr, or
forbidden OS/URL imports. Runs identically in local Python 3.12+ and Pyodide.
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
from epubslim.core.xhtml import SVG_NS, VOID_ELEMENTS, XML_NS, local_name, serialize_xhtml

HARD_CAP_RATIO: Final[float] = 1.25
_MIN_PREFERRED_SEMANTIC_RATIO: Final[float] = 0.45

_SEMANTIC_BOUNDARY_TAGS: Final[frozenset[str]] = frozenset({"h1", "h2", "h3", "section", "hr"})
_HEADING_TAGS: Final[frozenset[str]] = frozenset({"h1", "h2", "h3"})
_SPLITTABLE_CONTAINER_TAGS: Final[frozenset[str]] = frozenset({"div", "section", "article", "main"})

_PERCENT_HEX_RE: Final[re.Pattern[str]] = re.compile(r"(?:%[0-9A-Fa-f]{2})+")
_EXTERNAL_SCHEME_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_XML_ID_KEY: Final[str] = f"{{{XML_NS}}}id"


@dataclass(frozen=True)
class ChapterChunk:
    """Single XHTML chunk produced by splitting an oversized chapter."""

    arc_path: str
    doc: etree._Element
    element_ids: frozenset[str]


@dataclass(frozen=True)
class ChapterSplitResult:
    """Result of splitting one oversized spine XHTML document into ordered chunks."""

    original_arc_path: str
    chunks: tuple[ChapterChunk, ...]
    id_to_chunk: dict[str, str]


@dataclass(frozen=True)
class _WrapperSpec:
    tag: str
    nsmap: tuple[tuple[str | None, str], ...]
    attrib: tuple[tuple[str, str], ...]
    orig_id: str | None
    xml_id: str | None
    wrapper_key: int


@dataclass(frozen=True)
class _SplitUnit:
    element: etree._Element
    wrappers: tuple[_WrapperSpec, ...]
    byte_size: int
    is_semantic_start: bool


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


def _resolve_relative_path(base_file_path: str, raw_path: str) -> str | None:
    cleaned = raw_path.strip()
    if not cleaned:
        return None
    if _EXTERNAL_SCHEME_RE.match(cleaned):
        return None

    unquoted = _unquote_percent(cleaned)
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


def _find_head_and_body(doc: etree._Element) -> tuple[etree._Element | None, etree._Element | None]:
    head: etree._Element | None = None
    body: etree._Element | None = None
    for child in doc:
        if not isinstance(child.tag, str):
            continue
        lname = local_name(child.tag).lower()
        if lname == "head" and head is None:
            head = child
        elif lname == "body" and body is None:
            body = child
    return head, body


def _make_chunk_shell(
    doc: etree._Element,
    head: etree._Element | None,
    body: etree._Element,
    *,
    include_body_id: bool,
) -> tuple[etree._Element, etree._Element]:
    nsmap = {k: v for k, v in doc.nsmap.items() if v is not None}
    chunk_html = etree.Element(doc.tag, nsmap=nsmap or None)
    for attr_key, attr_val in doc.attrib.items():
        if not include_body_id and attr_key in {"id", _XML_ID_KEY}:
            continue
        chunk_html.set(attr_key, attr_val)

    if head is not None:
        chunk_html.append(copy.deepcopy(head))

    chunk_body = etree.SubElement(chunk_html, body.tag)
    for attr_key, attr_val in body.attrib.items():
        if not include_body_id and attr_key in {"id", _XML_ID_KEY}:
            continue
        chunk_body.set(attr_key, attr_val)

    return chunk_html, chunk_body


def _estimate_element_bytes(el: etree._Element) -> int:
    raw: bytes = etree.tostring(el, encoding="utf-8", method="xml")
    return len(raw)


def _is_semantic_boundary_element(el: etree._Element) -> bool:
    if not isinstance(el.tag, str):
        return False
    lname = local_name(el.tag).lower()
    if lname in _SEMANTIC_BOUNDARY_TAGS:
        return True
    if lname in {"div", "article", "main"}:
        for child in el:
            if isinstance(child.tag, str):
                return local_name(child.tag).lower() in _HEADING_TAGS
    return False


def _can_decompose_container(
    el: etree._Element,
    *,
    shell_overhead: int,
    max_bytes: int,
) -> bool:
    if not isinstance(el.tag, str):
        return False
    if local_name(el.tag).lower() not in _SPLITTABLE_CONTAINER_TAGS:
        return False
    elem_children = [c for c in el if isinstance(c.tag, str)]
    if len(elem_children) < 2:
        return False
    # Never decompose a container that mixes direct non-whitespace inline text with children.
    if (el.text or "").strip():
        return False
    if (el.tail or "").strip():
        return False
    if any((c.tail or "").strip() for c in el):
        return False
    return (_estimate_element_bytes(el) + shell_overhead) > max_bytes


def _collect_split_units(
    container: etree._Element,
    wrappers: tuple[_WrapperSpec, ...],
    *,
    shell_overhead: int,
    max_bytes: int,
    counter: list[int],
    force_first_semantic: bool = False,
) -> list[_SplitUnit]:
    units: list[_SplitUnit] = []
    first_emitted = False

    for child in container:
        if _can_decompose_container(child, shell_overhead=shell_overhead, max_bytes=max_bytes):
            counter[0] += 1
            child_nsmap = tuple((k, v) for k, v in child.nsmap.items() if v is not None)
            child_attrib = tuple(
                (k, v) for k, v in child.attrib.items() if k not in {"id", _XML_ID_KEY}
            )
            spec = _WrapperSpec(
                tag=str(child.tag),
                nsmap=child_nsmap,
                attrib=child_attrib,
                orig_id=child.get("id"),
                xml_id=child.get(_XML_ID_KEY),
                wrapper_key=counter[0],
            )
            child_is_semantic = local_name(child.tag).lower() == "section" or (
                force_first_semantic and not first_emitted
            )
            nested = _collect_split_units(
                child,
                (*wrappers, spec),
                shell_overhead=shell_overhead,
                max_bytes=max_bytes,
                counter=counter,
                force_first_semantic=child_is_semantic,
            )
            if nested:
                units.extend(nested)
                first_emitted = True
        else:
            is_sem = _is_semantic_boundary_element(child) or (
                force_first_semantic and not first_emitted
            )
            units.append(
                _SplitUnit(
                    element=child,
                    wrappers=wrappers,
                    byte_size=_estimate_element_bytes(child),
                    is_semantic_start=is_sem,
                )
            )
            first_emitted = True

    return units


def _wrapper_overhead_bytes(wrappers: tuple[_WrapperSpec, ...]) -> int:
    total = 0
    for spec in wrappers:
        lname = local_name(spec.tag)
        attr_len = sum(len(k) + len(v) + 4 for k, v in spec.attrib)
        total += 2 * len(lname) + 5 + attr_len
    return total


def _partition_units(
    units: list[_SplitUnit],
    *,
    shell_overhead: int,
    leading_text_bytes: int,
    max_bytes: int,
    hard_max_bytes: int,
) -> list[list[_SplitUnit]]:
    n = len(units)
    chunks: list[list[_SplitUnit]] = []
    start = 0

    while start < n:
        extra_lead = leading_text_bytes if start == 0 else 0

        # Compute cumulative estimated chunk sizes for end indices start+1 .. n.
        cum_sizes: dict[int, int] = {}
        running = shell_overhead + extra_lead
        open_wrapper_keys: set[int] = set()
        for idx in range(start, n):
            unit = units[idx]
            for spec in unit.wrappers:
                if spec.wrapper_key not in open_wrapper_keys:
                    open_wrapper_keys.add(spec.wrapper_key)
                    running += _wrapper_overhead_bytes((spec,))
            running += unit.byte_size
            cum_sizes[idx + 1] = running

        # If all remaining units fit within target max_bytes, emit them as the final chunk.
        if cum_sizes[n] <= max_bytes:
            chunks.append(units[start:n])
            break

        # Find soft_limit (<= max_bytes) and hard_limit (<= hard_max_bytes).
        soft_limit = start + 1
        hard_limit = start + 1
        for end_idx in range(start + 1, n + 1):
            size = cum_sizes[end_idx]
            if size <= max_bytes:
                soft_limit = end_idx
            if size <= hard_max_bytes:
                hard_limit = end_idx
            else:
                break

        # Never swallow the full remaining doc when it exceeds max_bytes.
        max_split_end = min(hard_limit, n - 1) if start < n - 1 else n

        # Priority 1: semantic boundaries (h1/h2/h3/section/hr) in [start+1, max_split_end].
        semantic_candidates = [
            b for b in range(start + 1, max_split_end + 1) if b < n and units[b].is_semantic_start
        ]

        chosen: int | None = None
        if semantic_candidates:
            min_pref = int(max_bytes * _MIN_PREFERRED_SEMANTIC_RATIO)
            under_target_good = [
                b for b in semantic_candidates if b <= soft_limit and cum_sizes[b] >= min_pref
            ]
            if under_target_good:
                chosen = under_target_good[-1]
            else:
                # Choose semantic boundary nearest to max_bytes within hard cap;
                # break ties in favor of <= max_bytes.
                chosen = min(
                    semantic_candidates,
                    key=lambda b: (
                        abs(cum_sizes[b] - max_bytes),
                        0 if cum_sizes[b] <= max_bytes else 1,
                    ),
                )

        # Priority 2: top-level block boundary within soft_limit (<= max_bytes <= 1.25x hard cap).
        if chosen is None:
            chosen = min(soft_limit, n - 1) if start < n - 1 else n

        if chosen <= start:
            chosen = start + 1

        chunks.append(units[start:chosen])
        start = chosen

    return chunks


def _build_chunk_doc(
    doc: etree._Element,
    head: etree._Element | None,
    body: etree._Element,
    chunk_units: list[_SplitUnit],
    *,
    is_first_chunk: bool,
    emitted_wrapper_ids: set[int],
) -> etree._Element:
    chunk_html, chunk_body = _make_chunk_shell(
        doc,
        head,
        body,
        include_body_id=is_first_chunk,
    )
    if is_first_chunk and body.text:
        chunk_body.text = body.text

    # Track currently open wrapper elements by wrapper_key path so consecutive units
    # belonging to the same decomposed wrapper stay grouped cleanly.
    active_specs: list[_WrapperSpec] = []
    active_elems: list[etree._Element] = []

    for unit in chunk_units:
        # Find longest common prefix of wrapper keys.
        common = 0
        for a, b in zip(active_specs, unit.wrappers, strict=False):
            if a.wrapper_key == b.wrapper_key:
                common += 1
            else:
                break

        active_specs = active_specs[:common]
        active_elems = active_elems[:common]

        parent = active_elems[-1] if active_elems else chunk_body
        for spec in unit.wrappers[common:]:
            wrap_el = etree.SubElement(parent, spec.tag)
            for attr_key, attr_val in spec.attrib:
                wrap_el.set(attr_key, attr_val)
            if spec.wrapper_key not in emitted_wrapper_ids:
                emitted_wrapper_ids.add(spec.wrapper_key)
                if spec.orig_id is not None:
                    wrap_el.set("id", spec.orig_id)
                if spec.xml_id is not None:
                    wrap_el.set(_XML_ID_KEY, spec.xml_id)
            active_specs.append(spec)
            active_elems.append(wrap_el)
            parent = wrap_el

        parent.append(copy.deepcopy(unit.element))

    return chunk_html


def _collect_doc_ids(doc: etree._Element) -> frozenset[str]:
    ids: set[str] = set()
    for el in doc.iter():
        if not isinstance(el.tag, str):
            continue
        el_id = el.get("id")
        if el_id:
            ids.add(el_id)
        xml_id = el.get(_XML_ID_KEY)
        if xml_id:
            ids.add(xml_id)
    return frozenset(ids)


def _allocate_chunk_arc_path(
    stem: str,
    ext: str,
    part_num: int,
    occupied_lower: set[str],
) -> str:
    candidate = f"{stem}_p{part_num:02d}{ext}"
    if candidate.lower() not in occupied_lower:
        occupied_lower.add(candidate.lower())
        return candidate

    suffix = 1
    while True:
        alt = f"{stem}_p{part_num:02d}_{suffix}{ext}"
        if alt.lower() not in occupied_lower:
            occupied_lower.add(alt.lower())
            return alt
        suffix += 1


def _exceeds_max_bytes(doc: etree._Element, *, max_bytes: int, minify: bool) -> bool:
    """Return True iff serialized XHTML exceeds max_bytes, skipping deepcopy when clearly under."""
    raw_len = len(
        etree.tostring(
            doc,
            encoding="utf-8",
            xml_declaration=True,
            method="xml",
            pretty_print=False,
        )
    )
    if raw_len <= max_bytes:
        has_entity = any(True for _ in doc.iter(etree.Entity))
        if not has_entity:
            extra_bytes = 0
            for el in doc.iter():
                if not isinstance(el.tag, str) or len(el) != 0 or el.text is not None:
                    continue
                if el.tag.startswith(f"{{{SVG_NS}}}"):
                    continue
                lname = local_name(el.tag)
                if lname not in VOID_ELEMENTS:
                    prefix_len = len(el.prefix.encode("utf-8")) + 1 if el.prefix else 0
                    extra_bytes += prefix_len + len(lname.encode("utf-8")) + 2
            if raw_len + extra_bytes <= max_bytes:
                return False
    return len(serialize_xhtml(doc, minify=minify)) > max_bytes


def split_xhtml_chapter(
    doc: etree._Element,
    arc_path: str,
    *,
    max_kb: int,
    minify: bool = True,
    occupied_paths: Collection[str] = (),
) -> ChapterSplitResult | None:
    """Split an oversized XHTML chapter into multiple chunks, or return None if within budget."""
    if max_kb <= 0:
        raise ValueError("max_kb must be positive")

    max_bytes = max_kb * 1024
    if not _exceeds_max_bytes(doc, max_bytes=max_bytes, minify=minify):
        return None

    head, body = _find_head_and_body(doc)
    if body is None:
        return None

    shell_html, _ = _make_chunk_shell(doc, head, body, include_body_id=True)
    shell_overhead = len(serialize_xhtml(shell_html, minify=minify, in_place=True))
    hard_max_bytes = int(max_bytes * HARD_CAP_RATIO)

    counter = [0]
    units = _collect_split_units(
        body,
        (),
        shell_overhead=shell_overhead,
        max_bytes=max_bytes,
        counter=counter,
    )
    if len(units) < 2:
        return None

    leading_text_bytes = len((body.text or "").encode("utf-8")) if (body.text or "").strip() else 0
    raw_chunks = _partition_units(
        units,
        shell_overhead=shell_overhead,
        leading_text_bytes=leading_text_bytes,
        max_bytes=max_bytes,
        hard_max_bytes=hard_max_bytes,
    )
    if len(raw_chunks) < 2:
        return None

    # Build chunk docs once per finalized chunk, enforcing hard_max_bytes on actual output.
    finalized_docs: list[etree._Element] = []
    emitted_wrapper_ids: set[int] = set()
    pending = list(raw_chunks)
    while pending:
        curr_units = pending.pop(0)
        is_first = not finalized_docs
        trial_emitted = set(emitted_wrapper_ids)
        candidate_doc = _build_chunk_doc(
            doc,
            head,
            body,
            curr_units,
            is_first_chunk=is_first,
            emitted_wrapper_ids=trial_emitted,
        )
        if len(curr_units) > 1 and _exceeds_max_bytes(
            candidate_doc, max_bytes=hard_max_bytes, minify=minify
        ):
            overflow: list[_SplitUnit] = []
            while len(curr_units) > 1:
                overflow.insert(0, curr_units.pop())
                trial_emitted = set(emitted_wrapper_ids)
                candidate_doc = _build_chunk_doc(
                    doc,
                    head,
                    body,
                    curr_units,
                    is_first_chunk=is_first,
                    emitted_wrapper_ids=trial_emitted,
                )
                if not _exceeds_max_bytes(candidate_doc, max_bytes=hard_max_bytes, minify=minify):
                    break
            if overflow:
                if pending:
                    pending[0] = overflow + pending[0]
                else:
                    pending.append(overflow)
        emitted_wrapper_ids = trial_emitted
        finalized_docs.append(candidate_doc)

    if len(finalized_docs) < 2:
        return None

    norm_orig = posixpath.normpath(arc_path)
    stem, ext = posixpath.splitext(norm_orig)
    occupied_lower = {posixpath.normpath(p).lower() for p in occupied_paths}
    occupied_lower.discard(norm_orig.lower())

    chunks: list[ChapterChunk] = []
    id_to_chunk: dict[str, str] = {}

    for idx, chunk_doc in enumerate(finalized_docs, start=1):
        chunk_arc = _allocate_chunk_arc_path(stem, ext or ".xhtml", idx, occupied_lower)
        elem_ids = _collect_doc_ids(chunk_doc)
        for el_id in elem_ids:
            id_to_chunk.setdefault(el_id, chunk_arc)
        chunks.append(ChapterChunk(arc_path=chunk_arc, doc=chunk_doc, element_ids=elem_ids))

    return ChapterSplitResult(
        original_arc_path=norm_orig,
        chunks=tuple(chunks),
        id_to_chunk=id_to_chunk,
    )


def _sanitize_xml_id(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip("-")
    if not cleaned:
        return "ch"
    if not (cleaned[0].isalpha() or cleaned[0] == "_"):
        return f"ch-{cleaned}"
    return cleaned


def _doc_contains_svg(doc: etree._Element) -> bool:
    for el in doc.iter():
        if isinstance(el.tag, str) and (
            el.tag.startswith(f"{{{SVG_NS}}}") or local_name(el.tag).lower() == "svg"
        ):
            return True
    return False


def _normalize_split_first_chunk(
    split_first_chunk: Mapping[str, str],
) -> tuple[dict[str, str], dict[str, str]]:
    first_norm = {
        posixpath.normpath(k): posixpath.normpath(v) for k, v in split_first_chunk.items()
    }
    first_lower = {k.lower(): k for k in first_norm}
    return first_norm, first_lower


def _rewrite_href_value(
    raw_href: str,
    base_arc_path: str,
    split_first_chunk: Mapping[str, str],
    id_to_chunk: Mapping[tuple[str, str], str],
    *,
    original_doc_arc_path: str | None = None,
    normalized_first: tuple[dict[str, str], dict[str, str]] | None = None,
) -> str | None:
    parts = _split_href_parts(raw_href)
    if parts is None:
        return None
    path_part, query_part, fragment = parts
    base_norm = posixpath.normpath(base_arc_path)

    # Case 1: Intra-chapter fragment link (#id) inside a split chunk.
    if not path_part:
        if not fragment or original_doc_arc_path is None:
            return None
        orig_norm = posixpath.normpath(original_doc_arc_path)
        dest_arc = id_to_chunk.get((orig_norm, fragment)) or id_to_chunk.get(
            (orig_norm, _unquote_percent(fragment))
        )
        if dest_arc is None or posixpath.normpath(dest_arc) == base_norm:
            return None
        rel = _make_relative_href(base_norm, dest_arc)
        return f"{rel}{query_part}#{fragment}"

    # Case 2: Cross-file link (path or path#id).
    resolved = _resolve_relative_path(base_norm, path_part)
    if resolved is None:
        return None

    if normalized_first is not None:
        first_norm, first_lower = normalized_first
    else:
        first_norm, first_lower = _normalize_split_first_chunk(split_first_chunk)
    canonical_orig = resolved if resolved in first_norm else first_lower.get(resolved.lower())
    if canonical_orig is None:
        return None

    if fragment:
        dest_arc = (
            id_to_chunk.get((canonical_orig, fragment))
            or id_to_chunk.get((canonical_orig, _unquote_percent(fragment)))
            or first_norm[canonical_orig]
        )
        dest_norm = posixpath.normpath(dest_arc)
        if dest_norm == base_norm and not query_part:
            return f"#{fragment}"
        rel = _make_relative_href(base_norm, dest_norm)
        return f"{rel}{query_part}#{fragment}"

    dest_norm = first_norm[canonical_orig]
    rel = _make_relative_href(base_norm, dest_norm)
    return f"{rel}{query_part}"


def update_opf_for_split_chapters(
    opf_root: etree._Element,
    opf_rel_path: str,
    split_results: Sequence[ChapterSplitResult],
) -> int:
    """Update OPF <manifest>, <spine>, and <guide> entries for split chapters."""
    if not split_results:
        return 0

    manifest: etree._Element | None = None
    spine: etree._Element | None = None
    guide: etree._Element | None = None
    for el in opf_root.iter():
        lname = local_name(el.tag)
        if lname == "manifest" and manifest is None:
            manifest = el
        elif lname == "spine" and spine is None:
            spine = el
        elif lname == "guide" and guide is None:
            guide = el

    if manifest is None or spine is None:
        return 0

    by_orig = {posixpath.normpath(res.original_arc_path): res for res in split_results}
    lower_to_orig = {k.lower(): k for k in by_orig}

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
            candidate = f"{safe}_{suffix}"
            suffix += 1
        used_ids.add(candidate)
        return candidate

    opf_ns = (
        f"{{{OPF_NS}}}" if isinstance(manifest.tag, str) and manifest.tag.startswith("{") else ""
    )
    spine_ns = f"{{{OPF_NS}}}" if isinstance(spine.tag, str) and spine.tag.startswith("{") else ""

    orig_id_to_chunk_ids: dict[str, list[str]] = {}
    updated_chapters = 0

    for item in list(manifest):
        if local_name(item.tag) != "item":
            continue
        raw_href = (item.get("href") or "").strip()
        if not raw_href:
            continue
        resolved = _resolve_relative_path(opf_rel_path, raw_href)
        if resolved is None:
            continue
        canonical = resolved if resolved in by_orig else lower_to_orig.get(resolved.lower())
        if canonical is None:
            continue

        split_res = by_orig[canonical]
        orig_id = (item.get("id") or "").strip() or _sanitize_xml_id(
            posixpath.splitext(posixpath.basename(canonical))[0]
        )
        media_type = (item.get("media-type") or "application/xhtml+xml").strip()
        orig_props = [p for p in (item.get("properties") or "").split() if p != "nav"]

        new_items: list[etree._Element] = []
        new_ids: list[str] = []
        for idx, chunk in enumerate(split_res.chunks, start=1):
            chunk_id = _alloc_id(f"{orig_id}_p{idx:02d}")
            new_ids.append(chunk_id)
            new_item = etree.Element(f"{opf_ns}item")
            new_item.set("id", chunk_id)
            new_item.set("href", _make_relative_href(opf_rel_path, chunk.arc_path))
            new_item.set("media-type", media_type)

            chunk_props = [p for p in orig_props if p != "svg" or _doc_contains_svg(chunk.doc)]
            if chunk_props:
                new_item.set("properties", " ".join(chunk_props))
            new_items.append(new_item)

        idx_in_manifest = manifest.index(item)
        manifest.remove(item)
        for offset, new_item in enumerate(new_items):
            manifest.insert(idx_in_manifest + offset, new_item)

        orig_id_to_chunk_ids[orig_id] = new_ids
        updated_chapters += 1

    # Update <spine> preserving exact linear reading order.
    for itemref in list(spine):
        if local_name(itemref.tag) != "itemref":
            continue
        idref = (itemref.get("idref") or "").strip()
        chunk_ids = orig_id_to_chunk_ids.get(idref)
        if not chunk_ids:
            continue
        linear = itemref.get("linear")
        idx_in_spine = spine.index(itemref)
        spine.remove(itemref)
        for offset, chunk_id in enumerate(chunk_ids):
            new_ref = etree.Element(f"{spine_ns}itemref")
            new_ref.set("idref", chunk_id)
            if linear is not None:
                new_ref.set("linear", linear)
            spine.insert(idx_in_spine + offset, new_ref)

    # Rewrite OPF <guide>/<reference href="..."> if present (EPUB 2 legacy).
    if guide is not None:
        split_first = {res.original_arc_path: res.chunks[0].arc_path for res in split_results}
        normalized_first = _normalize_split_first_chunk(split_first)
        id_map: dict[tuple[str, str], str] = {}
        for res in split_results:
            for el_id, chunk_arc in res.id_to_chunk.items():
                id_map[(res.original_arc_path, el_id)] = chunk_arc

        for ref_el in guide:
            if local_name(ref_el.tag) != "reference":
                continue
            raw_href = (ref_el.get("href") or "").strip()
            if not raw_href:
                continue
            rewritten = _rewrite_href_value(
                raw_href,
                opf_rel_path,
                split_first,
                id_map,
                normalized_first=normalized_first,
            )
            if rewritten is not None and rewritten != raw_href:
                ref_el.set("href", rewritten)

    return updated_chapters


def rewrite_xhtml_split_links(
    doc: etree._Element,
    doc_arc_path: str,
    split_first_chunk: Mapping[str, str],
    id_to_chunk: Mapping[tuple[str, str], str],
    *,
    original_doc_arc_path: str | None = None,
) -> int:
    """Rewrite <a href> and <area href> links across XHTML/nav documents after chapter splits."""
    if not split_first_chunk and original_doc_arc_path is None:
        return 0

    normalized_first = _normalize_split_first_chunk(split_first_chunk)
    rewritten_count = 0
    for el in doc.iter():
        if not isinstance(el.tag, str):
            continue
        if local_name(el.tag).lower() not in {"a", "area"}:
            continue
        raw_href = (el.get("href") or "").strip()
        if not raw_href:
            continue
        new_href = _rewrite_href_value(
            raw_href,
            doc_arc_path,
            split_first_chunk,
            id_to_chunk,
            original_doc_arc_path=original_doc_arc_path,
            normalized_first=normalized_first,
        )
        if new_href is not None and new_href != raw_href:
            el.set("href", new_href)
            rewritten_count += 1

    return rewritten_count


def rewrite_ncx_split_links(
    ncx_root: etree._Element,
    ncx_arc_path: str,
    split_first_chunk: Mapping[str, str],
    id_to_chunk: Mapping[tuple[str, str], str],
) -> int:
    """Rewrite <content src='...'> links in EPUB 2 toc.ncx after chapter splits."""
    if not split_first_chunk:
        return 0

    normalized_first = _normalize_split_first_chunk(split_first_chunk)
    rewritten_count = 0
    for el in ncx_root.iter():
        if not isinstance(el.tag, str) or local_name(el.tag).lower() != "content":
            continue
        raw_src = (el.get("src") or "").strip()
        if not raw_src:
            continue
        new_src = _rewrite_href_value(
            raw_src,
            ncx_arc_path,
            split_first_chunk,
            id_to_chunk,
            normalized_first=normalized_first,
        )
        if new_src is not None and new_src != raw_src:
            el.set("src", new_src)
            rewritten_count += 1

    return rewritten_count


__all__ = [
    "HARD_CAP_RATIO",
    "ChapterChunk",
    "ChapterSplitResult",
    "rewrite_ncx_split_links",
    "rewrite_xhtml_split_links",
    "split_xhtml_chapter",
    "update_opf_for_split_chapters",
]
