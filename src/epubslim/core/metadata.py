"""Pure in-memory OPF metadata extraction, editing, stripping, and filename formatting.

Strictly pure domain logic: zero disk I/O, network, subprocess, or OS path imports.
All XML parsers explicitly disable external entity resolution and DTD loading.
"""

from __future__ import annotations

import posixpath
import re
import string
import unicodedata
from collections.abc import Mapping

from lxml import etree

from epubslim.core.contracts import (
    VALID_FILENAME_FORMATS,
    VALID_METADATA_EDIT_KEYS,
    BookMetadata,
    ContractValidationError,
)

OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
DCTERMS_NS = "http://purl.org/dc/terms/"

STORE_META_NAMES: frozenset[str] = frozenset(
    {
        "calibre:timestamp",
        "calibre:title_sort",
        "calibre:author_link_map",
        "calibre:series",
        "calibre:series_index",
        "calibre:rating",
        "calibre:user_categories",
        "calibre:user_metadata",
        "ibooks:version",
        "ibooks:specified-fonts",
        "Sigil version",
        "dtb:uid",
    }
)

STORE_META_PREFIXES: tuple[str, ...] = (
    "calibre:",
    "ibooks:",
    "amazon:",
    "kindle:",
    "kobo:",
)

FILENAME_TEMPLATE_FIELDS: frozenset[str] = frozenset(
    {
        "title",
        "author",
        "year",
        "series",
        "series_index",
        "language",
        "original",
    }
)

MAX_FILENAME_LENGTH = 200
MAX_TEMPLATE_LENGTH = 200

_YEAR_RE = re.compile(r"\b(\d{4})\b")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_MULTI_SPACE_RE = re.compile(r"\s+")
_MULTI_DASH_RE = re.compile(r"-{2,}")
_PERCENT_HEX_RE = re.compile(r"(?:%[0-9A-Fa-f]{2})+")
_EXTERNAL_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")

# Complete ISO 639-2 (T & B) -> canonical ISO 639-1 two-letter BCP-47 primary subtags.
ISO_639_2_TO_1: dict[str, str] = {
    "aar": "aa",
    "abk": "ab",
    "afr": "af",
    "aka": "ak",
    "alb": "sq",
    "amh": "am",
    "ara": "ar",
    "arg": "an",
    "arm": "hy",
    "asm": "as",
    "ava": "av",
    "ave": "ae",
    "aym": "ay",
    "aze": "az",
    "bak": "ba",
    "bam": "bm",
    "baq": "eu",
    "bel": "be",
    "ben": "bn",
    "bih": "bh",
    "bis": "bi",
    "bod": "bo",
    "bos": "bs",
    "bre": "br",
    "bul": "bg",
    "bur": "my",
    "cat": "ca",
    "ces": "cs",
    "cha": "ch",
    "che": "ce",
    "chi": "zh",
    "chu": "cu",
    "chv": "cv",
    "cor": "kw",
    "cos": "co",
    "cre": "cr",
    "cym": "cy",
    "cze": "cs",
    "dan": "da",
    "deu": "de",
    "div": "dv",
    "dut": "nl",
    "dzo": "dz",
    "ell": "el",
    "eng": "en",
    "epo": "eo",
    "est": "et",
    "eus": "eu",
    "ewe": "ee",
    "fao": "fo",
    "fas": "fa",
    "fij": "fj",
    "fin": "fi",
    "fra": "fr",
    "fre": "fr",
    "fry": "fy",
    "ful": "ff",
    "geo": "ka",
    "ger": "de",
    "gla": "gd",
    "gle": "ga",
    "glg": "gl",
    "glv": "gv",
    "gre": "el",
    "grn": "gn",
    "guj": "gu",
    "hat": "ht",
    "hau": "ha",
    "heb": "he",
    "her": "hz",
    "hin": "hi",
    "hmo": "ho",
    "hrv": "hr",
    "hun": "hu",
    "hye": "hy",
    "ibo": "ig",
    "ice": "is",
    "ido": "io",
    "iii": "ii",
    "iku": "iu",
    "ile": "ie",
    "ina": "ia",
    "ind": "id",
    "ipk": "ik",
    "isl": "is",
    "ita": "it",
    "jav": "jv",
    "jpn": "ja",
    "kal": "kl",
    "kan": "kn",
    "kas": "ks",
    "kat": "ka",
    "kau": "kr",
    "kaz": "kk",
    "khm": "km",
    "kik": "ki",
    "kin": "rw",
    "kir": "ky",
    "kom": "kv",
    "kon": "kg",
    "kor": "ko",
    "kua": "kj",
    "kur": "ku",
    "lao": "lo",
    "lat": "la",
    "lav": "lv",
    "lim": "li",
    "lin": "ln",
    "lit": "lt",
    "ltz": "lb",
    "lub": "lu",
    "lug": "lg",
    "mac": "mk",
    "mah": "mh",
    "mal": "ml",
    "mao": "mi",
    "mar": "mr",
    "may": "ms",
    "mkd": "mk",
    "mlg": "mg",
    "mlt": "mt",
    "mon": "mn",
    "mri": "mi",
    "msa": "ms",
    "mya": "my",
    "nau": "na",
    "nav": "nv",
    "nbl": "nr",
    "nde": "nd",
    "ndo": "ng",
    "nep": "ne",
    "nld": "nl",
    "nno": "nn",
    "nob": "nb",
    "nor": "no",
    "nya": "ny",
    "oci": "oc",
    "oji": "oj",
    "ori": "or",
    "orm": "om",
    "oss": "os",
    "pan": "pa",
    "per": "fa",
    "pli": "pi",
    "pol": "pl",
    "por": "pt",
    "pus": "ps",
    "que": "qu",
    "roh": "rm",
    "ron": "ro",
    "rum": "ro",
    "run": "rn",
    "rus": "ru",
    "sag": "sg",
    "san": "sa",
    "sin": "si",
    "slk": "sk",
    "slo": "sk",
    "slv": "sl",
    "sme": "se",
    "smo": "sm",
    "sna": "sn",
    "snd": "sd",
    "som": "so",
    "sot": "st",
    "spa": "es",
    "sqi": "sq",
    "srd": "sc",
    "srp": "sr",
    "ssw": "ss",
    "sun": "su",
    "swa": "sw",
    "swe": "sv",
    "tah": "ty",
    "tam": "ta",
    "tat": "tt",
    "tel": "te",
    "tgk": "tg",
    "tgl": "tl",
    "tha": "th",
    "tib": "bo",
    "tir": "ti",
    "ton": "to",
    "tsn": "tn",
    "tso": "ts",
    "tuk": "tk",
    "tur": "tr",
    "twi": "tw",
    "uig": "ug",
    "ukr": "uk",
    "urd": "ur",
    "uzb": "uz",
    "ven": "ve",
    "vie": "vi",
    "vol": "vo",
    "wel": "cy",
    "wln": "wa",
    "wol": "wo",
    "xho": "xh",
    "yid": "yi",
    "yor": "yo",
    "zha": "za",
    "zho": "zh",
    "zul": "zu",
}

VALID_ISO_639_1: frozenset[str] = frozenset(ISO_639_2_TO_1.values())

# Valid ISO 639-2 individual language codes without an ISO 639-1 equivalent (+ common BCP-47
# 3-letter literary subtags like `yue`); excludes undetermined/unknown codes (`und`, `unk`).
VALID_ISO_639_2_ONLY: frozenset[str] = frozenset(
    {
        "ace",
        "ach",
        "ada",
        "ady",
        "afh",
        "ain",
        "akk",
        "ale",
        "alt",
        "ang",
        "anp",
        "arc",
        "arn",
        "arp",
        "arw",
        "ast",
        "awa",
        "bal",
        "ban",
        "bas",
        "bej",
        "bem",
        "bho",
        "bik",
        "bin",
        "bla",
        "bra",
        "bua",
        "bug",
        "byn",
        "cad",
        "car",
        "ceb",
        "chb",
        "chg",
        "chk",
        "chm",
        "chn",
        "cho",
        "chp",
        "chr",
        "chy",
        "cmn",
        "cnr",
        "cop",
        "crh",
        "csb",
        "dak",
        "dar",
        "del",
        "den",
        "dgr",
        "din",
        "doi",
        "dsb",
        "dua",
        "dum",
        "dyu",
        "efi",
        "egy",
        "eka",
        "elx",
        "enm",
        "ewo",
        "fan",
        "fat",
        "fil",
        "fon",
        "frm",
        "fro",
        "frr",
        "frs",
        "fur",
        "gaa",
        "gay",
        "gba",
        "gez",
        "gil",
        "gmh",
        "goh",
        "gon",
        "gor",
        "got",
        "grb",
        "grc",
        "gsw",
        "gwi",
        "hai",
        "haw",
        "hil",
        "hit",
        "hmn",
        "hsb",
        "hup",
        "iba",
        "ilo",
        "inh",
        "jbo",
        "jpr",
        "jrb",
        "kaa",
        "kab",
        "kac",
        "kam",
        "kaw",
        "kbd",
        "kha",
        "kho",
        "kmb",
        "kok",
        "kos",
        "kpe",
        "krc",
        "krl",
        "kru",
        "kum",
        "kut",
        "lad",
        "lah",
        "lam",
        "lez",
        "lol",
        "loz",
        "lua",
        "lui",
        "lun",
        "luo",
        "lus",
        "mad",
        "mag",
        "mai",
        "mak",
        "man",
        "mas",
        "mdf",
        "mdr",
        "men",
        "mga",
        "mic",
        "min",
        "mnc",
        "mni",
        "moh",
        "mos",
        "mus",
        "mwl",
        "mwr",
        "myv",
        "nap",
        "nds",
        "new",
        "nia",
        "niu",
        "nog",
        "non",
        "nqo",
        "nso",
        "nwc",
        "nym",
        "nyn",
        "nyo",
        "nzi",
        "osa",
        "ota",
        "pag",
        "pal",
        "pam",
        "pap",
        "pau",
        "peo",
        "phn",
        "pon",
        "pro",
        "raj",
        "rap",
        "rar",
        "rom",
        "rup",
        "sad",
        "sah",
        "sam",
        "sas",
        "sat",
        "scn",
        "sco",
        "sel",
        "sga",
        "shn",
        "sid",
        "sma",
        "smj",
        "smn",
        "sms",
        "snk",
        "sog",
        "srn",
        "srr",
        "suk",
        "sus",
        "sux",
        "syc",
        "syr",
        "tem",
        "ter",
        "tet",
        "tig",
        "tiv",
        "tkl",
        "tlh",
        "tli",
        "tmh",
        "tog",
        "tpi",
        "tsi",
        "tum",
        "tvl",
        "tyv",
        "udm",
        "uga",
        "umb",
        "vai",
        "vot",
        "wal",
        "war",
        "was",
        "xal",
        "yao",
        "yap",
        "yue",
        "zap",
        "zbl",
        "zen",
        "zgh",
        "zun",
        "zza",
    }
)

_DEPRECATED_ISO_639_1: dict[str, str] = {
    "in": "id",
    "iw": "he",
    "ji": "yi",
    "jw": "jv",
    "mo": "ro",
}

_LANGUAGE_NAME_TO_ISO: dict[str, str] = {
    "arabic": "ar",
    "bulgarian": "bg",
    "catalan": "ca",
    "chinese": "zh",
    "croatian": "hr",
    "czech": "cs",
    "danish": "da",
    "deutsch": "de",
    "dutch": "nl",
    "english": "en",
    "espanol": "es",
    "español": "es",
    "finnish": "fi",
    "francais": "fr",
    "français": "fr",
    "french": "fr",
    "german": "de",
    "greek": "el",
    "hebrew": "he",
    "hindi": "hi",
    "hungarian": "hu",
    "indonesian": "id",
    "italian": "it",
    "italiano": "it",
    "japanese": "ja",
    "korean": "ko",
    "latin": "la",
    "nederlands": "nl",
    "norwegian": "no",
    "persian": "fa",
    "polish": "pl",
    "polski": "pl",
    "portugues": "pt",
    "portuguese": "pt",
    "português": "pt",
    "romanian": "ro",
    "russian": "ru",
    "serbian": "sr",
    "slovak": "sk",
    "slovenian": "sl",
    "spanish": "es",
    "swedish": "sv",
    "thai": "th",
    "turkish": "tr",
    "ukrainian": "uk",
    "vietnamese": "vi",
}

_UNDETERMINED_LANG_CODES: frozenset[str] = frozenset(
    {"und", "mul", "zxx", "mis", "unknown", "none", "null", "n/a"}
)

_BCP47_SCRIPT_RE = re.compile(r"^[A-Za-z]{4}$")
_BCP47_REGION_RE = re.compile(r"^(?:[A-Za-z]{2}|\d{3})$")
_BCP47_VARIANT_RE = re.compile(r"^(?:[A-Za-z0-9]{5,8}|\d[A-Za-z0-9]{3})$")

_FILENAME_CHAR_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("/", "-"),
    ("\\", "-"),
    (":", " -"),
    ("*", ""),
    ("?", ""),
    ('"', "'"),
    ("<", ""),
    (">", ""),
    ("|", "-"),
)


def _safe_xml_parser(*, recover: bool = True) -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        recover=recover,
    )


def parse_opf(opf_xml: bytes) -> etree._Element:
    """Parse OPF XML bytes with XXE/DTD protections enabled."""
    if not opf_xml or not opf_xml.strip():
        raise ValueError("OPF document is empty")
    try:
        root = etree.fromstring(opf_xml, parser=_safe_xml_parser(recover=False))
    except etree.XMLSyntaxError:
        root = etree.fromstring(opf_xml, parser=_safe_xml_parser(recover=True))
    if root is None:
        raise ValueError("Unable to parse OPF XML document")
    return root


def serialize_opf(opf_root: etree._Element) -> bytes:
    """Serialize an OPF XML element back to UTF-8 bytes with XML declaration."""
    result: bytes = etree.tostring(
        opf_root,
        encoding="utf-8",
        xml_declaration=True,
    )
    return result


def _local_name(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _find_child_by_local(parent: etree._Element, local: str) -> etree._Element | None:
    for el in parent.iter():
        if _local_name(el.tag) == local:
            return el
    return None


def _find_dc(root: etree._Element, local_name: str) -> etree._Element | None:
    el = root.find(f".//{{{DC_NS}}}{local_name}")
    if el is not None:
        return el
    for child in root.iter():
        if _local_name(child.tag) == local_name:
            return child
    return None


def _find_metadata_el(root: etree._Element) -> etree._Element | None:
    el = root.find(f".//{{{OPF_NS}}}metadata")
    if el is not None:
        return el
    return _find_child_by_local(root, "metadata")


def _find_manifest_el(root: etree._Element) -> etree._Element | None:
    el = root.find(f".//{{{OPF_NS}}}manifest")
    if el is not None:
        return el
    return _find_child_by_local(root, "manifest")


def _iter_meta(root: etree._Element) -> list[etree._Element]:
    return [el for el in root.iter() if _local_name(el.tag) == "meta"]


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


def find_cover_id(opf_root: etree._Element) -> str | None:
    """Locate the cover manifest item ID via EPUB 3 properties, EPUB 2 meta, or fallback."""
    manifest = _find_manifest_el(opf_root)
    if manifest is not None:
        for item in manifest:
            if _local_name(item.tag) != "item":
                continue
            props = set((item.get("properties") or "").split())
            if "cover-image" in props:
                return _clean_text(item.get("id"))

    for meta in _iter_meta(opf_root):
        if meta.get("name") == "cover":
            cover_id = _clean_text(meta.get("content"))
            if cover_id:
                return cover_id

    if manifest is not None:
        for item in manifest:
            if _local_name(item.tag) != "item":
                continue
            item_id = (item.get("id") or "").lower()
            media_type = (item.get("media-type") or "").lower()
            if "cover" in item_id and media_type.startswith("image/"):
                return _clean_text(item.get("id"))

    return None


def extract_metadata(opf_root: etree._Element) -> BookMetadata:
    """Extract bibliographic metadata from an OPF root element BEFORE any stripping."""
    title_el = _find_dc(opf_root, "title")
    title = _clean_text(title_el.text if title_el is not None else None)

    creator_el = _find_dc(opf_root, "creator")
    author = _clean_text(creator_el.text if creator_el is not None else None)

    year: str | None = None
    date_el = _find_dc(opf_root, "date")
    if date_el is not None and date_el.text:
        year_match = _YEAR_RE.search(date_el.text)
        if year_match:
            year = year_match.group(1)

    lang_el = _find_dc(opf_root, "language")
    language = _clean_text(lang_el.text if lang_el is not None else None)

    series: str | None = None
    series_index: str | None = None
    for meta in _iter_meta(opf_root):
        name = meta.get("name") or ""
        content = _clean_text(meta.get("content"))
        prop = meta.get("property") or ""
        text = _clean_text(meta.text)

        if name == "calibre:series" and content:
            series = content
        elif name == "calibre:series_index" and content:
            series_index = content
        elif prop == "belongs-to-collection" and text:
            series = text
        elif prop == "group-position" and text:
            series_index = text

    cover_href: str | None = None
    cover_id = find_cover_id(opf_root)
    if cover_id:
        manifest = _find_manifest_el(opf_root)
        if manifest is not None:
            for item in manifest:
                if _local_name(item.tag) == "item" and item.get("id") == cover_id:
                    cover_href = _clean_text(item.get("href"))
                    break

    return BookMetadata(
        title=title,
        author=author,
        series=series,
        series_index=series_index,
        year=year,
        language=language,
        cover_href=cover_href,
    )


def merge_metadata_snapshot(
    original: BookMetadata,
    edits: Mapping[str, str],
) -> BookMetadata:
    """Overlay non-empty user metadata edits onto a pre-strip BookMetadata snapshot."""
    unknown = sorted(set(edits.keys()) - VALID_METADATA_EDIT_KEYS)
    if unknown:
        raise ContractValidationError(f"Unknown metadata edit key(s): {', '.join(unknown)}")

    def _pick(key: str, current: str | None) -> str | None:
        if key in edits:
            edited = _clean_text(edits[key])
            if edited is not None:
                return edited
        return current

    return BookMetadata(
        title=_pick("title", original.title),
        author=_pick("author", original.author),
        series=_pick("series", original.series),
        series_index=_pick("series_index", original.series_index),
        year=original.year,
        language=_pick("language", original.language),
        cover_href=original.cover_href,
        cover_data_b64=original.cover_data_b64,
    )


def apply_metadata_edits(opf_root: etree._Element, edits: Mapping[str, str]) -> int:
    """Apply user metadata edits to the OPF <metadata> block. Returns number of fields updated."""
    unknown = sorted(set(edits.keys()) - VALID_METADATA_EDIT_KEYS)
    if unknown:
        raise ContractValidationError(f"Unknown metadata edit key(s): {', '.join(unknown)}")

    metadata_el = _find_metadata_el(opf_root)
    if metadata_el is None:
        return 0

    updated = 0
    dc_mapping = (
        ("title", "title"),
        ("author", "creator"),
        ("language", "language"),
    )
    for edit_key, dc_local in dc_mapping:
        new_val = _clean_text(edits.get(edit_key))
        if new_val is None:
            continue
        existing = _find_dc(metadata_el, dc_local)
        if existing is not None:
            existing.text = new_val
        else:
            el = etree.SubElement(metadata_el, f"{{{DC_NS}}}{dc_local}")
            el.text = new_val
        updated += 1

    series_val = _clean_text(edits.get("series"))
    if series_val is not None:
        collection_el: etree._Element | None = None
        for meta in _iter_meta(metadata_el):
            if meta.get("property") == "belongs-to-collection":
                collection_el = meta
                break
        if collection_el is not None:
            collection_el.text = series_val
        else:
            collection_el = etree.SubElement(
                metadata_el,
                f"{{{OPF_NS}}}meta",
                {"property": "belongs-to-collection", "id": "epubslim-collection"},
            )
            collection_el.text = series_val
        updated += 1

    series_idx_val = _clean_text(edits.get("series_index"))
    if series_idx_val is not None:
        position_el: etree._Element | None = None
        for meta in _iter_meta(metadata_el):
            if meta.get("property") == "group-position":
                position_el = meta
                break
        if position_el is not None:
            position_el.text = series_idx_val
        else:
            attrs: dict[str, str] = {"property": "group-position"}
            for meta in _iter_meta(metadata_el):
                if meta.get("property") == "belongs-to-collection" and meta.get("id"):
                    attrs["refines"] = f"#{meta.get('id')}"
                    break
            position_el = etree.SubElement(metadata_el, f"{{{OPF_NS}}}meta", attrs)
            position_el.text = series_idx_val
        updated += 1

    return updated


def _normalize_single_language_tag(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None

    lower = cleaned.lower()
    if lower in _UNDETERMINED_LANG_CODES:
        return None
    if lower in _LANGUAGE_NAME_TO_ISO:
        return _LANGUAGE_NAME_TO_ISO[lower]

    # Strip optional parenthetical region labels on full language names, e.g. "Italian (Italy)".
    if "(" in lower:
        head = lower.split("(", 1)[0].strip()
        if head in _LANGUAGE_NAME_TO_ISO:
            return _LANGUAGE_NAME_TO_ISO[head]

    # Reject internal whitespace or non-ASCII in structured BCP-47/locale codes.
    if not cleaned.isascii() or any(ch.isspace() for ch in cleaned):
        return None

    parts = [part for part in cleaned.replace("_", "-").split("-") if part]
    if not parts:
        return None

    primary_raw = parts[0].lower()
    if primary_raw in _UNDETERMINED_LANG_CODES:
        return None
    if not primary_raw.isalpha():
        return None

    primary: str
    if len(primary_raw) == 2:
        mapped = _DEPRECATED_ISO_639_1.get(primary_raw, primary_raw)
        if mapped not in VALID_ISO_639_1:
            return None
        primary = mapped
    elif len(primary_raw) == 3:
        if primary_raw in ISO_639_2_TO_1:
            primary = ISO_639_2_TO_1[primary_raw]
        elif primary_raw in VALID_ISO_639_2_ONLY:
            primary = primary_raw
        else:
            return None
    else:
        return None

    script: str | None = None
    for subtag in parts[1:]:
        if script is None and _BCP47_SCRIPT_RE.match(subtag):
            script = subtag.title()
            continue
        if _BCP47_REGION_RE.match(subtag) or _BCP47_VARIANT_RE.match(subtag):
            continue
        return None

    if script is not None:
        return f"{primary}-{script}"
    return primary


def normalize_language_tag(raw: str | None, *, fallback: str | None = None) -> str | None:
    """Normalize any ISO 639-1 / ISO 639-2 / locale code into a canonical BCP-47 tag.

    Returns None when both raw and fallback are missing or invalid.
    """
    normalized = _normalize_single_language_tag(raw)
    if normalized is not None:
        return normalized
    return _normalize_single_language_tag(fallback)


def normalize_opf_language(
    opf_root: etree._Element,
    *,
    default_language: str | None = None,
) -> str | None:
    """Validate and normalize OPF <dc:language> in-place; returns canonical BCP-47 tag or None."""
    metadata_el = _find_metadata_el(opf_root)
    if metadata_el is None:
        return None

    lang_el = _find_dc(metadata_el, "language")
    existing = _clean_text(lang_el.text if lang_el is not None else None)
    normalized = normalize_language_tag(existing, fallback=default_language)
    if normalized is None:
        return None

    if lang_el is not None:
        lang_el.text = normalized
    else:
        new_el = etree.SubElement(metadata_el, f"{{{DC_NS}}}language")
        new_el.text = normalized
    return normalized


def strip_store_metadata(opf_root: etree._Element) -> int:
    """Remove store-specific, Calibre, iBooks, Kindle, and Kobo metadata tags."""
    metadata_el = _find_metadata_el(opf_root)
    if metadata_el is None:
        return 0

    to_remove: list[etree._Element] = []
    for meta in _iter_meta(metadata_el):
        name = meta.get("name") or ""
        prop = meta.get("property") or ""

        if name in STORE_META_NAMES:
            to_remove.append(meta)
            continue
        if any(
            name.startswith(prefix) or prop.startswith(prefix) for prefix in STORE_META_PREFIXES
        ):
            to_remove.append(meta)

    removed = 0
    for el in to_remove:
        parent = el.getparent()
        if parent is not None:
            parent.remove(el)
            removed += 1
    return removed


def validate_filename_template(filename_format: str, template: str = "") -> None:
    """Validate filename format preset and custom template syntax/fields."""
    if filename_format not in VALID_FILENAME_FORMATS:
        valid = ", ".join(sorted(VALID_FILENAME_FORMATS))
        raise ContractValidationError(
            f"Unknown filename format {filename_format!r}; expected one of: {valid}"
        )
    if len(template) > MAX_TEMPLATE_LENGTH:
        raise ContractValidationError(
            f"Filename template exceeds maximum length ({MAX_TEMPLATE_LENGTH} chars)"
        )
    if filename_format != "custom":
        return
    if not template.strip():
        raise ContractValidationError("Custom filename template cannot be empty")

    try:
        parsed = list(string.Formatter().parse(template))
    except ValueError as exc:
        raise ContractValidationError(f"Invalid filename template syntax: {exc}") from exc

    fields: set[str] = set()
    for _, field_name, format_spec, conversion in parsed:
        if field_name is None:
            continue
        if format_spec or conversion:
            raise ContractValidationError(
                "Filename template fields do not support formatting or conversion options"
            )
        if not field_name:
            raise ContractValidationError("Filename template contains an empty placeholder '{}'")
        fields.add(field_name)

    unsupported = sorted(fields - FILENAME_TEMPLATE_FIELDS)
    if unsupported:
        raise ContractValidationError(
            f"Unknown filename template field(s): {', '.join(unsupported)}"
        )


def _strip_epub_stem(filename: str) -> str:
    base = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    lower = base.lower()
    if lower.endswith(".kepub.epub"):
        return base[:-11]
    if lower.endswith(".epub"):
        return base[:-5]
    return base


def _join_filename_parts(first: str, second: str) -> str:
    return " - ".join(part for part in (first, second) if part)


def sanitize_filename(name: str) -> str:
    """Sanitize a filename stem across Windows, macOS, Linux, and e-ink FAT filesystems."""
    cleaned = name
    for old, new in _FILENAME_CHAR_REPLACEMENTS:
        cleaned = cleaned.replace(old, new)
    cleaned = unicodedata.normalize("NFC", cleaned)
    cleaned = _CONTROL_CHARS_RE.sub("", cleaned)
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned)
    cleaned = _MULTI_DASH_RE.sub("-", cleaned)
    return cleaned.strip(" .-")


def format_output_filename(
    metadata: BookMetadata,
    *,
    filename_format: str = "author-title",
    template: str = "",
    original_filename: str = "",
) -> str:
    """Format a safe deterministic `.epub` filename from a pre-strip metadata snapshot."""
    validate_filename_template(filename_format, template)

    title = (metadata.title or "").strip()
    author = (metadata.author or "").strip()
    year = (metadata.year or "").strip()
    series = (metadata.series or "").strip()
    series_index = (metadata.series_index or "").strip()
    language = (metadata.language or "").strip()
    original = _strip_epub_stem(original_filename)

    if filename_format == "original":
        raw_name = original
    elif filename_format == "title-author":
        raw_name = _join_filename_parts(title, author)
    elif filename_format == "author-title":
        raw_name = _join_filename_parts(author, title)
    elif filename_format == "title":
        raw_name = title
    else:
        raw_name = template.format(
            title=title,
            author=author,
            year=year,
            series=series,
            series_index=series_index,
            language=language,
            original=original,
        )

    lower_raw = raw_name.lower()
    if lower_raw.endswith(".kepub.epub"):
        raw_name = raw_name[:-11]
    elif lower_raw.endswith(".epub"):
        raw_name = raw_name[:-5]

    sanitized = sanitize_filename(raw_name)
    if not sanitized or sanitized in {".", ".."}:
        sanitized = "optimized"

    if len(sanitized) > MAX_FILENAME_LENGTH:
        sanitized = sanitized[:MAX_FILENAME_LENGTH].rstrip(" .-") or "optimized"

    return f"{sanitized}.epub"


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


def collect_opf_manifest_paths(opf_root: etree._Element, opf_rel_path: str) -> frozenset[str]:
    """Return normalized archive paths for the OPF file and all valid <manifest> items."""
    norm_opf = posixpath.normpath(opf_rel_path.strip())
    paths: set[str] = set()
    if norm_opf and norm_opf not in {".", ".."} and not norm_opf.startswith("../"):
        paths.add(norm_opf)
    opf_dir = posixpath.dirname(norm_opf)

    manifest: etree._Element | None = None
    for el in opf_root.iter():
        if _local_name(el.tag) == "manifest":
            manifest = el
            break
    if manifest is None:
        return frozenset(paths)

    for item in manifest:
        if _local_name(item.tag) != "item":
            continue
        raw_href = (item.get("href") or "").strip()
        if not raw_href or raw_href.startswith("#") or _EXTERNAL_SCHEME_RE.match(raw_href):
            continue
        path_part = raw_href.split("#", 1)[0].split("?", 1)[0].strip()
        if not path_part:
            continue
        unquoted = _unquote_percent(path_part)
        if unquoted.startswith("/") or "\x00" in unquoted or "\\" in unquoted:
            continue
        joined = posixpath.join(opf_dir, unquoted) if opf_dir and opf_dir != "." else unquoted
        resolved = posixpath.normpath(joined)
        if resolved in {"", "."} or resolved == ".." or resolved.startswith("../"):
            continue
        paths.add(resolved)

    return frozenset(paths)


__all__ = [
    "DCTERMS_NS",
    "DC_NS",
    "FILENAME_TEMPLATE_FIELDS",
    "ISO_639_2_TO_1",
    "MAX_FILENAME_LENGTH",
    "MAX_TEMPLATE_LENGTH",
    "OPF_NS",
    "STORE_META_NAMES",
    "STORE_META_PREFIXES",
    "VALID_ISO_639_1",
    "VALID_ISO_639_2_ONLY",
    "apply_metadata_edits",
    "collect_opf_manifest_paths",
    "extract_metadata",
    "find_cover_id",
    "format_output_filename",
    "merge_metadata_snapshot",
    "normalize_language_tag",
    "normalize_opf_language",
    "parse_opf",
    "sanitize_filename",
    "serialize_opf",
    "strip_store_metadata",
    "validate_filename_template",
]
