"""Pure offline unit tests for epubslim.core.metadata (zero disk I/O)."""

from __future__ import annotations

import pytest

from epubslim.core.contracts import BookMetadata, ContractValidationError
from epubslim.core.metadata import (
    apply_metadata_edits,
    extract_metadata,
    format_output_filename,
    merge_metadata_snapshot,
    parse_opf,
    serialize_opf,
    strip_store_metadata,
    validate_filename_template,
)

pytestmark = pytest.mark.unit


_EPUB2_OPF = b"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="uid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>Cronache della Fondazione</dc:title>
    <dc:creator>Isaac Asimov</dc:creator>
    <dc:language>it</dc:language>
    <dc:date>1951-06-01</dc:date>
    <meta name="cover" content="cover-img"/>
    <meta name="calibre:series" content="Fondazione"/>
    <meta name="calibre:series_index" content="1"/>
    <meta name="calibre:timestamp" content="2026-01-01T00:00:00+00:00"/>
    <meta name="ibooks:specified-fonts" content="true"/>
    <meta name="kobo:version" content="1.0"/>
  </metadata>
  <manifest>
    <item id="cover-img" href="images/cover.jpg" media-type="image/jpeg"/>
    <item id="ch1" href="text/ch01.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine>
    <itemref idref="ch1"/>
  </spine>
</package>
"""

_EPUB3_OPF = b"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>Dune Messiah</dc:title>
    <dc:creator>Frank Herbert</dc:creator>
    <dc:language>en-US</dc:language>
    <dc:date>1969</dc:date>
    <meta property="belongs-to-collection" id="col1">Dune Chronicles</meta>
    <meta property="group-position" refines="#col1">2</meta>
  </metadata>
  <manifest>
    <item id="img-cover" href="media/cover.png" media-type="image/png" properties="cover-image"/>
  </manifest>
  <spine/>
</package>
"""


def test_extract_before_strip_preserves_series_for_filename() -> None:
    root = parse_opf(_EPUB2_OPF)
    original = extract_metadata(root)

    assert original.title == "Cronache della Fondazione"
    assert original.author == "Isaac Asimov"
    assert original.series == "Fondazione"
    assert original.series_index == "1"
    assert original.year == "1951"
    assert original.language == "it"
    assert original.cover_href == "images/cover.jpg"

    removed = strip_store_metadata(root)
    assert removed == 5

    # After stripping, Calibre/store tags are gone from OPF, while cover meta stays intact.
    serialized = serialize_opf(root)
    assert b"calibre:series" not in serialized
    assert b"ibooks:specified-fonts" not in serialized
    assert b"kobo:version" not in serialized
    assert b'name="cover"' in serialized

    # Formatting from the pre-strip snapshot resolves {series} and {series_index}.
    filename = format_output_filename(
        original,
        filename_format="custom",
        template="{series} #{series_index} - {title} ({year})",
        original_filename="raw.epub",
    )
    assert filename == "Fondazione #1 - Cronache della Fondazione (1951).epub"


def test_extract_epub3_collection_and_cover() -> None:
    root = parse_opf(_EPUB3_OPF)
    meta = extract_metadata(root)

    assert meta.title == "Dune Messiah"
    assert meta.author == "Frank Herbert"
    assert meta.series == "Dune Chronicles"
    assert meta.series_index == "2"
    assert meta.year == "1969"
    assert meta.language == "en-US"
    assert meta.cover_href == "media/cover.png"

    # EPUB 3 standard collection tags must NOT be stripped by strip_store_metadata.
    assert strip_store_metadata(root) == 0


def test_apply_edits_and_merge_snapshot() -> None:
    root = parse_opf(_EPUB2_OPF)
    original = extract_metadata(root)
    edits = {
        "title": "Fondazione (Edizione Integrale)",
        "author": "I. Asimov",
        "language": "it-IT",
        "series": "Ciclo della Fondazione",
        "series_index": "01",
    }

    updated_count = apply_metadata_edits(root, edits)
    assert updated_count == 5

    strip_store_metadata(root)
    re_extracted = extract_metadata(root)
    assert re_extracted.title == "Fondazione (Edizione Integrale)"
    assert re_extracted.author == "I. Asimov"
    assert re_extracted.language == "it-IT"
    assert re_extracted.series == "Ciclo della Fondazione"
    assert re_extracted.series_index == "01"

    merged = merge_metadata_snapshot(original, {"title": "Nuovo Titolo"})
    assert merged.title == "Nuovo Titolo"
    assert merged.author == "Isaac Asimov"
    assert merged.series == "Fondazione"
    assert merged.series_index == "1"
    assert merged.year == "1951"


def test_filename_template_validation_and_sanitization() -> None:
    meta = BookMetadata(
        title='Book: "Part 1/2"? <Draft>*',
        author="J. R. R. Tolkien",
        series="LOTR",
        series_index="1",
        year="1954",
        language="en",
    )

    assert format_output_filename(meta, filename_format="author-title") == (
        "J. R. R. Tolkien - Book - 'Part 1-2' Draft.epub"
    )
    assert format_output_filename(meta, filename_format="title-author") == (
        "Book - 'Part 1-2' Draft - J. R. R. Tolkien.epub"
    )
    assert format_output_filename(meta, filename_format="title") == ("Book - 'Part 1-2' Draft.epub")
    assert (
        format_output_filename(
            meta,
            filename_format="original",
            original_filename="C:\\Books\\My Novel.kepub.epub",
        )
        == "My Novel.epub"
    )
    assert (
        format_output_filename(
            BookMetadata(),
            filename_format="title",
        )
        == "optimized.epub"
    )

    # Very long title is truncated cleanly to <= 200 chars + ".epub".
    long_meta = BookMetadata(title="A" * 260)
    long_name = format_output_filename(long_meta, filename_format="title")
    assert long_name.endswith(".epub")
    assert len(long_name) <= 205

    # Invalid templates raise ContractValidationError.
    for bad_fmt, bad_tpl in [
        ("invalid_format", ""),
        ("custom", ""),
        ("custom", "   "),
        ("custom", "{unknown_field}"),
        ("custom", "{title:10}"),
        ("custom", "{title!r}"),
        ("custom", "{}"),
        ("custom", "{title"),
        ("custom", "x" * 201),
    ]:
        with pytest.raises(ContractValidationError):
            validate_filename_template(bad_fmt, bad_tpl)


def test_parse_opf_blocks_xxe() -> None:
    xxe_opf = b"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE package [
  <!ENTITY secret SYSTEM "file:///etc/passwd">
]>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>Book &secret;</dc:title>
  </metadata>
  <manifest/>
  <spine/>
</package>
"""
    root = parse_opf(xxe_opf)
    meta = extract_metadata(root)
    assert meta.title is not None
    assert "root:" not in meta.title
    assert "Book" in meta.title
