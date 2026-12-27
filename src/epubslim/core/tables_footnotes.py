"""Pure in-memory wide-table linearization and footnote anchor hoisting.

Strictly pure domain logic: zero disk I/O, network, subprocess, or stdout/stderr output.
Preserves all cell text, links, multilingual markup (<ruby>, dir, xml:lang), epub:type
semantics (noteref, footnote, endnote), and element IDs with zero data loss.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Final

from lxml import etree

from epubslim.core.xhtml import EPUB_NS, XML_NS, local_name, xhtml_tag

TABLE_ROW_CLASS: Final[str] = "epubslim-table-row"
TABLE_WRAPPER_CLASS: Final[str] = "epubslim-table"
TABLE_CAPTION_CLASS: Final[str] = "epubslim-table-caption"

_TWO_COL_MAX_ROW_CHARS: Final[int] = 60
_TWO_COL_MAX_CELL_CHARS: Final[int] = 40
_MAX_COLSPAN: Final[int] = 100
_MAX_ROWSPAN: Final[int] = 100

_EPUB_TYPE_ATTR: Final[str] = f"{{{EPUB_NS}}}type"
_XML_LANG_ATTR: Final[str] = f"{{{XML_NS}}}lang"

_PRESERVED_STRUCT_ATTRS: Final[tuple[str, ...]] = (
    "dir",
    "lang",
    _XML_LANG_ATTR,
    _EPUB_TYPE_ATTR,
)

_BLOCK_TAGS: Final[frozenset[str]] = frozenset(
    {
        "p",
        "div",
        "section",
        "article",
        "aside",
        "nav",
        "header",
        "footer",
        "main",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "ul",
        "ol",
        "dl",
        "blockquote",
        "pre",
        "figure",
        "hr",
        "table",
    }
)

_FOOTNOTE_BLOCK_TAGS: Final[frozenset[str]] = frozenset({"p", "li", "div", "aside"})

_FOOTNOTE_EPUB_TYPES: Final[frozenset[str]] = frozenset(
    {"footnote", "endnote", "rearnote", "note", "footnotes", "endnotes", "rearnotes"}
)

_FOOTNOTE_ID_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:fn|ftn|note|footnote|endnote|rearnote|en|nt)[-_.:]?\d",
    re.IGNORECASE,
)


@dataclass
class TableLinearizeResult:
    """Counters for table transformations applied to a single XHTML document."""

    tables_linearized: int = 0
    tables_unwrapped: int = 0


@dataclass
class FootnoteNormalizeResult:
    """Counters for footnote anchor normalizations applied to a single XHTML document."""

    footnotes_normalized: int = 0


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


def _parse_colspan(raw: str | None) -> int:
    if not raw:
        return 1
    stripped = raw.strip()
    if not stripped.isdigit():
        return 1
    parsed = int(stripped)
    if parsed < 1:
        return 1
    return min(parsed, _MAX_COLSPAN)


def _parse_rowspan(raw: str | None, *, remaining_rows: int) -> int:
    if not raw:
        return 1
    stripped = raw.strip()
    if not stripped.isdigit():
        return 1
    parsed = int(stripped)
    if parsed == 0:
        return max(1, min(remaining_rows, _MAX_ROWSPAN))
    return min(parsed, _MAX_ROWSPAN)


def _normalized_text(el: etree._Element) -> str:
    return " ".join("".join(el.itertext()).split())


def _append_text(target: etree._Element, text: str) -> None:
    if not text:
        return
    if len(target) > 0:
        target[-1].tail = (target[-1].tail or "") + text
    else:
        target.text = (target.text or "") + text


def _copy_struct_attrs(src: etree._Element, dst: etree._Element) -> None:
    for attr in _PRESERVED_STRUCT_ATTRS:
        val = src.get(attr)
        if val and attr not in dst.attrib:
            dst.set(attr, val)


def _attach_id(target: etree._Element, elem_id: str) -> bool:
    """Attach elem_id to target if it does not conflict with an existing ID."""
    clean_id = elem_id.strip()
    if not clean_id:
        return False
    existing = (target.get("id") or "").strip()
    if not existing:
        target.set("id", clean_id)
        return True
    return existing == clean_id


def _attach_id_preserving(target: etree._Element, elem_id: str) -> None:
    """Ensure elem_id is preserved on target or inside a leading inline anchor."""
    if _attach_id(target, elem_id):
        return
    anchor = etree.Element(xhtml_tag("span"), {"id": elem_id.strip()})
    anchor.tail = target.text
    target.text = None
    target.insert(0, anchor)


def _strip_leading_ws_from_inline(
    lead_text: str,
    children: list[etree._Element],
) -> tuple[str, list[etree._Element]]:
    if lead_text:
        stripped = lead_text.lstrip()
        if stripped:
            return stripped, children
        return "", children
    return "", children


def _append_cloned_inline(
    target: etree._Element,
    src: etree._Element,
    *,
    strip_leading_ws: bool = False,
) -> None:
    lead = src.text or ""
    cloned_children = [copy.deepcopy(c) for c in src if isinstance(c.tag, str)]
    if strip_leading_ws:
        lead, cloned_children = _strip_leading_ws_from_inline(lead, cloned_children)
    if lead:
        _append_text(target, lead)
    for child in cloned_children:
        target.append(child)


def _direct_table_parts(
    table: etree._Element,
) -> tuple[list[etree._Element], list[etree._Element], list[etree._Element]]:
    """Extract direct (captions, thead_rows, body+footer rows), skipping nested tables."""
    captions: list[etree._Element] = []
    thead_rows: list[etree._Element] = []
    body_rows: list[etree._Element] = []
    tfoot_rows: list[etree._Element] = []

    for child in table:
        if not isinstance(child.tag, str):
            continue
        lname = local_name(child.tag)
        if lname == "caption":
            captions.append(child)
        elif lname == "thead":
            thead_rows.extend(
                row for row in child if isinstance(row.tag, str) and local_name(row.tag) == "tr"
            )
        elif lname == "tbody":
            body_rows.extend(
                row for row in child if isinstance(row.tag, str) and local_name(row.tag) == "tr"
            )
        elif lname == "tfoot":
            tfoot_rows.extend(
                row for row in child if isinstance(row.tag, str) and local_name(row.tag) == "tr"
            )
        elif lname == "tr":
            body_rows.append(child)

    return captions, thead_rows, body_rows + tfoot_rows


def _row_cells(tr: etree._Element) -> list[etree._Element]:
    return [
        child
        for child in tr
        if isinstance(child.tag, str) and local_name(child.tag) in {"td", "th"}
    ]


def _section_max_cols(rows: list[etree._Element]) -> int:
    """Compute maximum column width across a row group accounting for colspan and rowspan."""
    max_cols = 0
    active_rowspans: dict[int, int] = {}
    total_rows = len(rows)

    for row_idx, tr in enumerate(rows):
        remaining_rows = total_rows - row_idx
        col_idx = 0
        next_spans: dict[int, int] = {}
        for cell in _row_cells(tr):
            while col_idx in active_rowspans:
                col_idx += 1
            colspan = _parse_colspan(cell.get("colspan"))
            rowspan = _parse_rowspan(cell.get("rowspan"), remaining_rows=remaining_rows)
            if rowspan > 1:
                for c in range(col_idx, col_idx + colspan):
                    next_spans[c] = max(next_spans.get(c, 0), rowspan - 1)
            col_idx += colspan

        row_width = max(col_idx, max(active_rowspans.keys(), default=-1) + 1)
        if row_width > max_cols:
            max_cols = row_width

        dec_spans = {c: rem - 1 for c, rem in active_rowspans.items() if rem > 1}
        for c, rem in next_spans.items():
            dec_spans[c] = max(dec_spans.get(c, 0), rem)
        active_rowspans = dec_spans

    return max_cols


def _cell_is_empty(cell: etree._Element) -> bool:
    if (cell.get("id") or "").strip():
        return False
    if (cell.text or "").strip():
        return False
    return not any(isinstance(c.tag, str) for c in cell)


def _cell_has_block_children(cell: etree._Element) -> bool:
    return any(
        isinstance(child.tag, str) and local_name(child.tag) in _BLOCK_TAGS for child in cell
    )


def _cell_has_complex_blocks(cell: etree._Element) -> bool:
    """Return True if a cell holds non-<p> blocks or multiple <p> blocks."""
    p_count = 0
    for child in cell:
        if not isinstance(child.tag, str):
            continue
        lname = local_name(child.tag)
        if lname in _BLOCK_TAGS:
            if lname == "p":
                p_count += 1
                if p_count >= 2:
                    return True
            else:
                return True
    if p_count == 1:
        if (cell.text or "").strip():
            return True
        for child in cell:
            if isinstance(child.tag, str) and local_name(child.tag) == "p":
                if (child.tail or "").strip():
                    return True
            elif isinstance(child.tag, str):
                return True
    return False


def _single_p_child(cell: etree._Element) -> etree._Element | None:
    """If cell wraps a single <p> with no outside significant text/nodes, return that <p>."""
    if (cell.text or "").strip():
        return None
    elem_children = [c for c in cell if isinstance(c.tag, str)]
    if len(elem_children) != 1:
        return None
    only = elem_children[0]
    if local_name(only.tag) != "p":
        return None
    if (only.tail or "").strip():
        return None
    return only


def _should_linearize_two_col(rows: list[etree._Element]) -> bool:
    for row in rows:
        cells = _row_cells(row)
        row_len = 0
        for idx, cell in enumerate(cells):
            if _cell_has_complex_blocks(cell):
                return True
            cell_text = _normalized_text(cell)
            cell_len = len(cell_text)
            if cell_len > _TWO_COL_MAX_CELL_CHARS:
                return True
            row_len += cell_len + (1 if idx > 0 and cell_len > 0 else 0)
        if row_len > _TWO_COL_MAX_ROW_CHARS:
            return True
    return False


def _build_caption_block(caption: etree._Element) -> etree._Element | None:
    if _cell_is_empty(caption):
        return None
    p = etree.Element(xhtml_tag("p"), {"class": TABLE_CAPTION_CLASS})
    cap_id = (caption.get("id") or "").strip()
    if cap_id:
        p.set("id", cap_id)
    _copy_struct_attrs(caption, p)
    if _cell_has_block_children(caption):
        # Preserve nested structure cleanly if a caption contains blocks.
        div = etree.Element(xhtml_tag("div"), {"class": TABLE_CAPTION_CLASS})
        if cap_id:
            div.set("id", cap_id)
        _copy_struct_attrs(caption, div)
        for blk in _emit_cell_as_blocks(caption):
            div.append(blk)
        return div
    strong = etree.SubElement(p, xhtml_tag("strong"))
    _append_cloned_inline(strong, caption, strip_leading_ws=True)
    return p


def _emit_cell_as_blocks(cell: etree._Element) -> list[etree._Element]:
    """Convert cell content into valid block-level XHTML elements without nesting <p>."""
    blocks: list[etree._Element] = []
    pending_p: etree._Element | None = None

    def _flush_pending() -> None:
        nonlocal pending_p
        if pending_p is not None:
            if (pending_p.text or "").strip() or len(pending_p) > 0:
                blocks.append(pending_p)
            pending_p = None

    def _ensure_pending() -> etree._Element:
        nonlocal pending_p
        if pending_p is None:
            pending_p = etree.Element(xhtml_tag("p"))
        return pending_p

    if cell.text and cell.text.strip():
        _append_text(_ensure_pending(), cell.text.lstrip())

    for child in cell:
        if not isinstance(child.tag, str):
            continue
        lname = local_name(child.tag)
        if lname in _BLOCK_TAGS:
            _flush_pending()
            cloned = copy.deepcopy(child)
            tail = cloned.tail or ""
            cloned.tail = None
            blocks.append(cloned)
            if tail.strip():
                _append_text(_ensure_pending(), tail.lstrip())
        else:
            p = _ensure_pending()
            cloned = copy.deepcopy(child)
            p.append(cloned)

    _flush_pending()

    cell_id = (cell.get("id") or "").strip()
    if not blocks:
        if cell_id:
            empty_p = etree.Element(xhtml_tag("p"), {"id": cell_id})
            _copy_struct_attrs(cell, empty_p)
            return [empty_p]
        return []

    if cell_id:
        _attach_id_preserving(blocks[0], cell_id)
    _copy_struct_attrs(cell, blocks[0])
    return blocks


def _replace_table_with_nodes(
    table: etree._Element,
    nodes: list[etree._Element],
) -> None:
    parent = table.getparent()
    if parent is None:
        return

    index = parent.index(table)
    tail = table.tail or ""

    for offset, node in enumerate(nodes):
        parent.insert(index + offset, node)

    if tail:
        if nodes:
            nodes[-1].tail = (nodes[-1].tail or "") + tail
        elif index > 0:
            prev = parent[index - 1]
            prev.tail = (prev.tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail

    parent.remove(table)


def _unwrap_single_col_table(
    table: etree._Element,
    captions: list[etree._Element],
    rows: list[etree._Element],
) -> list[etree._Element]:
    blocks: list[etree._Element] = []
    for cap in captions:
        cap_blk = _build_caption_block(cap)
        if cap_blk is not None:
            blocks.append(cap_blk)

    for row in rows:
        tr_id = (row.get("id") or "").strip()
        row_blocks: list[etree._Element] = []
        for cell in _row_cells(row):
            row_blocks.extend(_emit_cell_as_blocks(cell))
        if tr_id:
            if row_blocks:
                _attach_id_preserving(row_blocks[0], tr_id)
            else:
                row_blocks.append(etree.Element(xhtml_tag("div"), {"id": tr_id}))
        for rb in row_blocks:
            _copy_struct_attrs(row, rb)
        blocks.extend(row_blocks)

    table_id = (table.get("id") or "").strip()
    has_struct = any(table.get(attr) for attr in _PRESERVED_STRUCT_ATTRS)
    if table_id or has_struct:
        if len(blocks) == 1 and (not table_id or _attach_id(blocks[0], table_id)):
            _copy_struct_attrs(table, blocks[0])
            return blocks
        wrapper = etree.Element(xhtml_tag("div"), {"class": TABLE_WRAPPER_CLASS})
        if table_id:
            wrapper.set("id", table_id)
        _copy_struct_attrs(table, wrapper)
        for blk in blocks:
            wrapper.append(blk)
        return [wrapper]

    return blocks


def _extract_headers(
    thead_rows: list[etree._Element],
    body_rows: list[etree._Element],
) -> tuple[list[str], list[etree._Element], list[str], dict[int, str], dict[int, int]]:
    """Return (col_headers, data_rows, extra_header_ids, col_header_ids, initial_rowspans)."""
    header_rows: list[etree._Element] = []
    initial_rowspans: dict[int, int] = {}

    if thead_rows and body_rows:
        header_rows = thead_rows
        data_rows = body_rows
    elif not thead_rows and len(body_rows) >= 2:
        first_cells = _row_cells(body_rows[0])
        if (
            first_cells
            and all(local_name(c.tag) == "th" for c in first_cells)
            and any(_normalized_text(c) for c in first_cells)
        ):
            header_rows = [body_rows[0]]
            data_rows = body_rows[1:]
        else:
            data_rows = body_rows
    else:
        data_rows = thead_rows + body_rows

    if not header_rows:
        return [], data_rows, [], {}, {}

    extra_header_ids: list[str] = []
    # Map col_idx -> (remaining_rows_after_current, label, cell_id_or_None)
    active_header_spans: dict[int, tuple[int, str, str | None]] = {}
    last_row_labels: dict[int, str] = {}
    last_row_ids: dict[int, str] = {}
    total_header_rows = len(header_rows)

    for row_idx, hrow in enumerate(header_rows):
        hrow_id = (hrow.get("id") or "").strip()
        if hrow_id:
            extra_header_ids.append(hrow_id)

        is_last = row_idx == total_header_rows - 1
        remaining = total_header_rows - row_idx if thead_rows and body_rows else len(body_rows)

        row_labels: dict[int, str] = {}
        row_ids: dict[int, str] = {}
        for c, (_, carried_label, carried_id) in active_header_spans.items():
            row_labels[c] = carried_label
            if carried_id:
                row_ids[c] = carried_id

        col_idx = 0
        next_spans: dict[int, tuple[int, str, str | None]] = {}
        for cell in _row_cells(hrow):
            while col_idx in active_header_spans:
                col_idx += 1
            colspan = _parse_colspan(cell.get("colspan"))
            rowspan = _parse_rowspan(cell.get("rowspan"), remaining_rows=remaining)
            label = _normalized_text(cell)
            cid = (cell.get("id") or "").strip()

            if is_last:
                if cid:
                    row_ids[col_idx] = cid
            elif rowspan <= 1 and cid:
                extra_header_ids.append(cid)

            for offset in range(colspan):
                c = col_idx + offset
                row_labels[c] = label
                if rowspan > 1:
                    next_spans[c] = (rowspan - 1, label, cid if offset == 0 and cid else None)

            if is_last and not (thead_rows and body_rows) and rowspan > 1:
                for c in range(col_idx, col_idx + colspan):
                    initial_rowspans[c] = max(initial_rowspans.get(c, 0), rowspan - 1)

            col_idx += colspan

        if is_last:
            last_row_labels = row_labels
            last_row_ids = row_ids
        else:
            dec_spans: dict[int, tuple[int, str, str | None]] = {}
            for c, (rem, lbl, cid) in active_header_spans.items():
                if rem > 1:
                    dec_spans[c] = (rem - 1, lbl, cid)
                elif cid:
                    extra_header_ids.append(cid)
            for c, entry in next_spans.items():
                dec_spans[c] = entry
            active_header_spans = dec_spans

    max_col = max(last_row_labels.keys(), default=-1) + 1
    headers = [last_row_labels.get(c, "") for c in range(max_col)]
    return headers, data_rows, extra_header_ids, last_row_ids, initial_rowspans


def _format_header_label(header: str) -> str:
    cleaned = header.strip()
    if not cleaned:
        return ""
    if cleaned.endswith((":", "\uff1a")):
        return cleaned
    return f"{cleaned}:"


def _append_labeled_cell_to_row(
    row_div: etree._Element,
    cell: etree._Element,
    header_label: str,
    header_id: str | None = None,
) -> None:
    label = _format_header_label(header_label)
    cell_id = (cell.get("id") or "").strip()
    single_p = _single_p_child(cell)

    if not _cell_has_block_children(cell) or single_p is not None:
        p = etree.SubElement(row_div, xhtml_tag("p"))
        if cell_id:
            p.set("id", cell_id)
        _copy_struct_attrs(cell, p)
        if single_p is not None:
            sp_id = (single_p.get("id") or "").strip()
            if sp_id:
                _attach_id_preserving(p, sp_id)
            _copy_struct_attrs(single_p, p)

        if label:
            strong = etree.SubElement(p, xhtml_tag("strong"))
            if header_id:
                strong.set("id", header_id)
            strong.text = label
            strong.tail = " "
        elif header_id:
            _attach_id_preserving(p, header_id)

        source = single_p if single_p is not None else cell
        _append_cloned_inline(p, source, strip_leading_ws=bool(label))
        return

    # Complex multi-block cell: emit header paragraph (if any) followed by block children.
    blocks = _emit_cell_as_blocks(cell)
    if label:
        head_p = etree.SubElement(row_div, xhtml_tag("p"))
        strong = etree.SubElement(head_p, xhtml_tag("strong"))
        if header_id:
            strong.set("id", header_id)
        strong.text = label
        if cell_id and (not blocks or blocks[0].get("id") != cell_id):
            _attach_id_preserving(head_p, cell_id)
    elif header_id:
        if blocks:
            _attach_id_preserving(blocks[0], header_id)
        else:
            anchor_p = etree.SubElement(row_div, xhtml_tag("p"), {"id": header_id})
            _copy_struct_attrs(cell, anchor_p)

    for blk in blocks:
        row_div.append(blk)


def _build_headerless_row(row_div: etree._Element, cells: list[etree._Element]) -> None:
    non_empty = [c for c in cells if not _cell_is_empty(c)]
    if not non_empty:
        return

    # Row-header pattern: leading <th> followed by one or more <td> cells.
    if (
        len(non_empty) >= 2
        and local_name(non_empty[0].tag) == "th"
        and all(local_name(c.tag) == "td" for c in non_empty[1:])
        and not _cell_has_block_children(non_empty[0])
    ):
        row_label = _format_header_label(_normalized_text(non_empty[0]))
        th_id = (non_empty[0].get("id") or "").strip()
        value_cells = non_empty[1:]
        if all(
            not _cell_has_block_children(c) or _single_p_child(c) is not None for c in value_cells
        ):
            p = etree.SubElement(row_div, xhtml_tag("p"))
            if th_id:
                p.set("id", th_id)
            if row_label:
                strong = etree.SubElement(p, xhtml_tag("strong"))
                strong.text = row_label
                strong.tail = " "
            _append_semicolon_cells(p, value_cells, first_strips_leading=bool(row_label))
            return
        if row_label or th_id:
            head_p = etree.SubElement(row_div, xhtml_tag("p"))
            if th_id:
                head_p.set("id", th_id)
            if row_label:
                strong = etree.SubElement(head_p, xhtml_tag("strong"))
                strong.text = row_label
        for vc in value_cells:
            for blk in _emit_cell_as_blocks(vc):
                row_div.append(blk)
        return

    # Simple inline-only row: join cells with '; ' inside a single semantic <p>.
    if all(not _cell_has_block_children(c) or _single_p_child(c) is not None for c in non_empty):
        p = etree.SubElement(row_div, xhtml_tag("p"))
        _append_semicolon_cells(p, non_empty, first_strips_leading=True)
        return

    # Multi-block cells: emit each cell's blocks sequentially inside row_div.
    for cell in non_empty:
        for blk in _emit_cell_as_blocks(cell):
            row_div.append(blk)


def _append_semicolon_cells(
    p: etree._Element,
    cells: list[etree._Element],
    *,
    first_strips_leading: bool,
) -> None:
    for idx, cell in enumerate(cells):
        if idx > 0:
            _append_text(p, "; ")
        source = _single_p_child(cell) or cell
        cell_id = (cell.get("id") or "").strip()
        sp_id = (source.get("id") or "").strip() if source is not cell else ""
        has_struct = any(cell.get(attr) for attr in _PRESERVED_STRUCT_ATTRS) or (
            source is not cell and any(source.get(attr) for attr in _PRESERVED_STRUCT_ATTRS)
        )

        if idx == 0 and not has_struct:
            if cell_id:
                _attach_id_preserving(p, cell_id)
            if sp_id and sp_id != cell_id:
                _attach_id_preserving(p, sp_id)
            _append_cloned_inline(p, source, strip_leading_ws=first_strips_leading)
        elif cell_id or sp_id or has_struct:
            span = etree.SubElement(p, xhtml_tag("span"))
            if cell_id:
                span.set("id", cell_id)
            if sp_id and sp_id != cell_id:
                _attach_id_preserving(span, sp_id)
            _copy_struct_attrs(cell, span)
            if source is not cell:
                _copy_struct_attrs(source, span)
            _append_cloned_inline(span, source, strip_leading_ws=True)
        else:
            _append_cloned_inline(p, source, strip_leading_ws=True)


def _linearize_multi_col_table(
    table: etree._Element,
    captions: list[etree._Element],
    thead_rows: list[etree._Element],
    body_rows: list[etree._Element],
) -> list[etree._Element]:
    headers, data_rows, extra_header_ids, col_header_ids, initial_rowspans = _extract_headers(
        thead_rows, body_rows
    )
    has_headers = any(h.strip() for h in headers)
    nodes: list[etree._Element] = []

    for cap in captions:
        cap_blk = _build_caption_block(cap)
        if cap_blk is not None:
            nodes.append(cap_blk)

    used_col_header_ids: set[int] = set()
    active_rowspans: dict[int, int] = dict(initial_rowspans)
    total_data_rows = len(data_rows)

    for row_idx, tr in enumerate(data_rows):
        row_div = etree.Element(xhtml_tag("div"), {"class": TABLE_ROW_CLASS})
        tr_id = (tr.get("id") or "").strip()
        if tr_id:
            row_div.set("id", tr_id)
        _copy_struct_attrs(tr, row_div)

        cells = _row_cells(tr)
        if has_headers:
            remaining_rows = total_data_rows - row_idx
            col_idx = 0
            next_spans: dict[int, int] = {}
            for cell in cells:
                while col_idx in active_rowspans:
                    col_idx += 1
                colspan = _parse_colspan(cell.get("colspan"))
                rowspan = _parse_rowspan(cell.get("rowspan"), remaining_rows=remaining_rows)
                header_label = headers[col_idx] if col_idx < len(headers) else ""
                hdr_id: str | None = None
                if col_idx in col_header_ids and col_idx not in used_col_header_ids:
                    hdr_id = col_header_ids[col_idx]
                    used_col_header_ids.add(col_idx)
                if rowspan > 1:
                    for c in range(col_idx, col_idx + colspan):
                        next_spans[c] = max(next_spans.get(c, 0), rowspan - 1)
                col_idx += colspan
                if _cell_is_empty(cell):
                    if hdr_id:
                        _attach_id_preserving(row_div, hdr_id)
                    continue
                _append_labeled_cell_to_row(row_div, cell, header_label, header_id=hdr_id)

            dec_spans = {c: rem - 1 for c, rem in active_rowspans.items() if rem > 1}
            for c, rem in next_spans.items():
                dec_spans[c] = max(dec_spans.get(c, 0), rem)
            active_rowspans = dec_spans
        else:
            _build_headerless_row(row_div, cells)

        if len(row_div) > 0 or (row_div.get("id") or "").strip():
            nodes.append(row_div)

    unplaced_ids = list(extra_header_ids) + [
        cid for cidx, cid in sorted(col_header_ids.items()) if cidx not in used_col_header_ids
    ]

    table_id = (table.get("id") or "").strip()
    has_struct = any(table.get(attr) for attr in _PRESERVED_STRUCT_ATTRS)
    if table_id or has_struct or unplaced_ids:
        wrapper = etree.Element(xhtml_tag("div"), {"class": TABLE_WRAPPER_CLASS})
        if table_id:
            wrapper.set("id", table_id)
        _copy_struct_attrs(table, wrapper)
        for node in nodes:
            wrapper.append(node)
        for uid in unplaced_ids:
            _attach_id_preserving(wrapper, uid)
        return [wrapper]

    return nodes


def linearize_tables(doc: etree._Element) -> TableLinearizeResult:
    """Linearize wide/multi-column tables and unwrap trivial 1-column layout tables in-place."""
    result = TableLinearizeResult()
    tables = [el for el in doc.iter() if isinstance(el.tag, str) and local_name(el.tag) == "table"]

    # Process bottom-up so nested tables resolve before their enclosing table is evaluated.
    for table in reversed(tables):
        if table.getparent() is None:
            continue

        captions, thead_rows, body_rows = _direct_table_parts(table)
        all_rows = thead_rows + body_rows
        if not all_rows:
            continue

        max_cols = max(_section_max_cols(thead_rows), _section_max_cols(body_rows))
        if max_cols == 0:
            continue

        if max_cols == 1:
            replacement = _unwrap_single_col_table(table, captions, all_rows)
            _replace_table_with_nodes(table, replacement)
            result.tables_unwrapped += 1
            continue

        if max_cols == 2 and not _should_linearize_two_col(all_rows):
            continue

        replacement = _linearize_multi_col_table(table, captions, thead_rows, body_rows)
        _replace_table_with_nodes(table, replacement)
        result.tables_linearized += 1

    return result


def _collect_local_href_fragments(doc: etree._Element) -> tuple[set[str], set[str]]:
    """Return (all_href_fragments, noteref_href_fragments) referenced inside doc."""
    all_frags: set[str] = set()
    noteref_frags: set[str] = set()
    for el in doc.iter():
        if not isinstance(el.tag, str):
            continue
        href = el.get("href")
        if not href or "#" not in href:
            continue
        _, _, fragment = href.partition("#")
        frag = _unquote_percent(fragment).strip()
        if not frag:
            continue
        all_frags.add(frag)
        epub_types = set((el.get(_EPUB_TYPE_ATTR) or "").split())
        if "noteref" in epub_types:
            noteref_frags.add(frag)
    return all_frags, noteref_frags


def _is_empty_inline_anchor(el: etree._Element) -> bool:
    if (el.get("href") or "").strip():
        return False
    if (el.text or "").strip():
        return False
    return not any(isinstance(c.tag, str) for c in el)


def _has_footnote_context(block: etree._Element) -> bool:
    curr: etree._Element | None = block
    while curr is not None and isinstance(curr.tag, str):
        epub_types = set((curr.get(_EPUB_TYPE_ATTR) or "").split())
        if epub_types & _FOOTNOTE_EPUB_TYPES:
            return True
        curr = curr.getparent()
    return False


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
            existing = parent.text or ""
            # Avoid keeping leading indentation whitespace before the promoted text.
            parent.text = tail if not existing.strip() else existing + tail
    parent.remove(el)


def _unwrap_element(el: etree._Element) -> bool:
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
            existing = parent.text or ""
            parent.text = lead_text if not existing.strip() else existing + lead_text

    for offset, child in enumerate(children):
        el.remove(child)
        parent.insert(index + offset, child)

    if tail_text:
        if children:
            children[-1].tail = (children[-1].tail or "") + tail_text
        elif index > 0:
            prev = parent[index - 1]
            prev.tail = (prev.tail or "") + tail_text
        else:
            existing = parent.text or ""
            parent.text = tail_text if not existing.strip() else existing + tail_text

    parent.remove(el)
    return True


def normalize_footnotes(
    doc: etree._Element,
    *,
    referenced_ids: Collection[str] = (),
) -> FootnoteNormalizeResult:
    """Hoist leading inline footnote anchor IDs onto enclosing block elements in-place.

    Preserves epub:type="noteref"/"footnote"/"endnote" and never overwrites a conflicting
    ID already present on the enclosing block (<p>, <li>, <div>, <aside>).
    """
    result = FootnoteNormalizeResult()
    local_frags, noteref_frags = _collect_local_href_fragments(doc)
    all_refs = set(referenced_ids) | local_frags

    blocks = [
        el
        for el in doc.iter()
        if isinstance(el.tag, str) and local_name(el.tag) in _FOOTNOTE_BLOCK_TAGS
    ]

    for block in blocks:
        if (block.text or "").strip():
            continue

        first_el = next((c for c in block if isinstance(c.tag, str)), None)
        if first_el is None:
            continue

        first_tag = local_name(first_el.tag)
        if first_tag not in {"a", "span"}:
            continue

        first_epub_types = set((first_el.get(_EPUB_TYPE_ATTR) or "").split())
        if "noteref" in first_epub_types:
            continue

        is_empty = _is_empty_inline_anchor(first_el)
        anchor_id = (first_el.get("id") or "").strip()
        from_name_attr = False

        if not anchor_id and is_empty and first_tag == "a":
            legacy_name = (first_el.get("name") or "").strip()
            if legacy_name and (legacy_name in all_refs or _FOOTNOTE_ID_RE.match(legacy_name)):
                anchor_id = legacy_name
                from_name_attr = True

        if not anchor_id:
            continue

        block_id = (block.get("id") or "").strip()
        if block_id and block_id != anchor_id:
            continue

        if is_empty:
            block.set("id", anchor_id)
            if "id" in first_el.attrib:
                del first_el.attrib["id"]
            if from_name_attr and "name" in first_el.attrib:
                del first_el.attrib["name"]
            if (first_epub_types & _FOOTNOTE_EPUB_TYPES) and not block.get(_EPUB_TYPE_ATTR):
                block.set(_EPUB_TYPE_ATTR, first_el.get(_EPUB_TYPE_ATTR) or "")
                del first_el.attrib[_EPUB_TYPE_ATTR]
            if not first_el.attrib:
                _remove_preserving_tail(first_el)
            result.footnotes_normalized += 1
            continue

        # Non-empty inline <span> or <a> at block start: hoist only for footnote targets.
        in_fn_ctx = _has_footnote_context(block)
        matches_fn_id = bool(_FOOTNOTE_ID_RE.match(anchor_id))
        is_noteref_target = anchor_id in noteref_frags
        is_referenced = anchor_id in all_refs

        if first_tag == "a":
            # Non-empty <a> (e.g. backlink <a id="fn1" href="#ref1">): require strong signal.
            if not (is_noteref_target or in_fn_ctx or matches_fn_id):
                continue
        else:
            # Non-empty <span>: skip styled spans (e.g. dropcaps) unless clearly a footnote.
            has_styling = bool(first_el.get("class") or first_el.get("style"))
            if has_styling:
                if not (is_noteref_target or in_fn_ctx or matches_fn_id):
                    continue
            elif not (is_referenced or in_fn_ctx or matches_fn_id):
                continue

        block.set("id", anchor_id)
        del first_el.attrib["id"]
        if first_tag == "span" and not first_el.attrib:
            _unwrap_element(first_el)
        result.footnotes_normalized += 1

    return result


__all__ = [
    "TABLE_CAPTION_CLASS",
    "TABLE_ROW_CLASS",
    "TABLE_WRAPPER_CLASS",
    "FootnoteNormalizeResult",
    "TableLinearizeResult",
    "linearize_tables",
    "normalize_footnotes",
]
