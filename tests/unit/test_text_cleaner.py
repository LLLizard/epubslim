"""Pure offline unit tests for multilingual text_cleaner and BCP-47 language normalization."""

from __future__ import annotations

import unicodedata

import pytest

from epubslim.core.contracts import TextCleanOptions
from epubslim.core.metadata import (
    normalize_language_tag,
    normalize_opf_language,
    parse_opf,
)
from epubslim.core.text_cleaner import (
    clean_text,
    clean_xhtml_text,
    propagate_xhtml_language,
    repair_mojibake,
)
from epubslim.core.xhtml import XML_NS, parse_xhtml, serialize_xhtml

pytestmark = pytest.mark.unit


def test_mojibake_repairs_european_accents_and_punctuation() -> None:
    # Italian, French, German, Spanish, Portuguese, Central European + CP1252 punctuation.
    italian = "PerchÃ© lâ€™estate Ã¨ cosÃ¬ calda â€” disse davanti al caffÃ¨ di cittÃ\xa0."
    fixed_it, count_it = repair_mojibake(italian)
    assert fixed_it == "Perché l\u2019estate è così calda — disse davanti al caffè di città."
    assert count_it >= 7

    # Uppercase Italian accents (including PERÒ and È).
    upper_it = "Ãˆ PERÃ\u2019 CITTÃ€ PERCHÃ‰ COSÃŒ PIÃ™!"
    fixed_upper, count_upper = repair_mojibake(upper_it)
    assert fixed_upper == "È PERÒ CITTÀ PERCHÉ COSÌ PIÙ!"
    assert count_upper == 6

    # German, French, Spanish, Portuguese, Polish/Czech & guillemets/ellipsis/quotes.
    # Note: UTF-8 en-dash (U+2013 = E2 80 93) decoded as CP1252 is "â€\u201c".
    euro = (
        "Â«Ãœber cÅ“ur naÃ¯ve espaÃ±ol portuguÃªs Å\u201aÃ³dÅºÂ» "
        "â€œhelloâ€ â€\u201c â€¦ 10â\u201a¬."
    )
    fixed_euro, count_euro = repair_mojibake(euro)
    assert fixed_euro == "«Über cœur naïve español português łódź» “hello” \u2013 … 10€."
    assert count_euro >= 12

    # Double-encoded UTF-8 mojibake (right single quote and acute e).
    double_encoded = "lÃ¢â\u201a¬â„¢ÃƒÂ©tÃƒÂ©"
    fixed_double, count_double = repair_mojibake(double_encoded)
    assert fixed_double == "l\u2019été"
    assert count_double >= 4

    # Mojibake repair MUST run strictly before opt-in quote normalization.
    cleaned, stats = clean_text(
        "lâ€™estate â€œcaldaâ€ â€” cosÃ¬",
        TextCleanOptions(fix_encoding=True, normalize_quotes=True),
    )
    assert cleaned == 'l\'estate "calda" -- così'
    assert stats.encoding_fixes >= 5
    assert stats.quote_fixes >= 4


def test_mojibake_zero_corruption_on_valid_multilingual_scripts() -> None:
    samples = [
        # Valid European accented Latin (Italian, French, German, Spanish, Polish, Nordic).
        "Perché, caffè, naïve, über, Łódź, résumé, ¿cómo estás?, cœur, Straße, Åland, Ärger.",
        # Valid Japanese / Chinese / Korean with CJK punctuation.
        (
            "第一章\uff1a「こんにちは、世界。」漢字\uff08かんじ\uff09と東京の物語。"
            "中文测试与한국어 텍스트。"
        ),
        # Valid Cyrillic (Russian / Ukrainian).
        "Глава первая: «Привет, мир!» — проверка кириллицы, ёжик, їжак, єдність.",
        # Valid Greek (monotonic & polytonic).
        "Κεφάλαιο \u0391\u02b9: Καλημέρα κόσμε — δοκιμή ελληνικού κειμένου.",
        # Valid Arabic & Hebrew (RTL with ZWNJ / bidi marks).
        "الفصل الأول: مرحبا بالعالم في كتاب إلكتروني — שלום עולם ובדיקת עברית.",
        # Valid Devanagari.
        "अध्याय १: नमस्ते दुनिया — हिंदी पाठ परीक्षण।",
        # Quoted single European letters & ALL-CAPS Portuguese words ending in Ã.
        "German “Ä” and Swedish «Å» and Portuguese IRMÃ» and “Ã” stay intact.",
    ]

    default_opts = TextCleanOptions()
    for sample in samples:
        repaired, enc_count = repair_mojibake(sample)
        assert repaired == sample
        assert enc_count == 0

        cleaned, stats = clean_text(sample, default_opts)
        assert cleaned == sample
        assert stats.encoding_fixes == 0
        assert stats.quote_fixes == 0
        assert stats.punctuation_fixes == 0


def test_default_preserves_typography_and_opt_in_normalizes_quotes() -> None:
    sample = (
        "«Ciao» “mondo” \u2018amico\u2019 „Hallo“ — pausa \u2013 fine… a\u00a0b 「日本語」 『引用』"
    )

    # Default options MUST preserve all typographic quotes, dashes, ellipsis, and NBSP.
    default_opts = TextCleanOptions()
    assert default_opts.normalize_quotes is False
    assert default_opts.fix_punctuation is False
    kept, default_stats = clean_text(sample, default_opts)
    assert kept == sample
    assert default_stats.quote_fixes == 0

    # Opt-in normalize_quotes=True converts Western typographic forms but preserves CJK brackets.
    opt_in = TextCleanOptions(normalize_quotes=True)
    normalized, opt_stats = clean_text(sample, opt_in)
    expected_norm = '"Ciao" "mondo" \'amico\' "Hallo" -- pausa - fine... a b 「日本語」 『引用』'
    assert normalized == expected_norm
    assert opt_stats.quote_fixes == 12


def test_opt_in_punctuation_unicode_aware_and_cjk_safe() -> None:
    opts = TextCleanOptions(fix_punctuation=True)

    # Unicode-aware spacing after punctuation (including accented uppercase È, Ü, À).
    dirty = "Ciao ,mondo !Ecco:però?Sì.È iniziato.Überraschung !"
    fixed, stats = clean_text(dirty, opts)
    assert fixed == "Ciao, mondo! Ecco:però? Sì. È iniziato. Überraschung!"
    assert stats.punctuation_fixes >= 6

    # Protected acronyms, initialisms, honorifics, ellipses, decimals, URLs, and CJK punctuation.
    protected_text = (
        "U.S.A. and J.R.R. Tolkien met S.p.A. and S.r.l. with dott.ssa Rossi "
        "at v3.14 ... https://example.com/a.B and 「こんにちは、世界。」"
    )
    unchanged, p_stats = clean_text(protected_text, opts)
    assert unchanged == protected_text
    assert p_stats.punctuation_fixes == 0

    # NBSP before French punctuation is preserved (only stray ASCII space is stripped).
    french_nbsp = "Bonjour\u00a0! Comment allez-vous\u00a0?"
    kept_fr, fr_stats = clean_text(french_nbsp, opts)
    assert kept_fr == french_nbsp
    assert fr_stats.punctuation_fixes == 0


def test_ligatures_whitespace_and_nfc_normalization() -> None:
    # Presentation-form OCR ligatures expand while orthographic œ/æ/ß remain intact.
    raw_lig = "La \ufb01gura \ufb02usso \ufb00 \ufb03 \ufb04 \ufb05 \ufb06 — cœur, æther, Straße."
    cleaned_lig, lig_stats = clean_text(raw_lig, TextCleanOptions())
    assert cleaned_lig == "La figura flusso ff ffi ffl st st — cœur, æther, Straße."
    assert lig_stats.ligature_fixes == 7

    # Multiple ASCII spaces/tabs/BOM/CRLF collapse while preserving NBSP, CJK space, single edge
    # spaces for inline elements, and ZWNJ/ZWJ.
    raw_ws = " \ufeffParole   con\t\tspazi\r\nmultipli\u00a0NBSP\u3000CJK\u200cZWNJ "
    cleaned_ws, ws_stats = clean_text(raw_ws, TextCleanOptions())
    assert cleaned_ws == " Parole con spazi\nmultipli\u00a0NBSP\u3000CJK\u200cZWNJ "
    assert ws_stats.whitespace_fixes >= 4

    # Decomposed NFD accented text normalizes to NFC (not NFKC: keeps superscript and fullwidth).
    nfd_text = unicodedata.normalize("NFD", "perché caffè naïve") + " x² \uff21\uff22"
    cleaned_nfc, nfc_stats = clean_text(nfd_text, TextCleanOptions())
    assert cleaned_nfc == "perché caffè naïve x² \uff21\uff22"
    assert unicodedata.is_normalized("NFC", cleaned_nfc)
    assert nfc_stats.unicode_normalizations == 1

    # Disabled master switch performs zero edits.
    raw_disabled = "PerchÃ©   \ufb01gura"
    untouched, dis_stats = clean_text(raw_disabled, TextCleanOptions(enabled=False))
    assert untouched == raw_disabled
    assert dis_stats.encoding_fixes == 0
    assert dis_stats.ligature_fixes == 0
    assert dis_stats.whitespace_fixes == 0


def test_clean_xhtml_text_skips_code_pre_style_and_preserves_ruby_rtl() -> None:
    raw_xhtml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="it">\n'
        "<head><title>Test</title><style>p { content: 'PerchÃ©   '; }</style></head>\n"
        "<body>\n"
        "<p>PerchÃ© <em>lâ€™estate</em>   ha \ufb01ori.</p>\n"
        "<pre>raw   spaces   PerchÃ©   \ufb01</pre>\n"
        "<p>Inline <code>x   =   1</code>   dopo codice.</p>\n"
        "<p><ruby><rb>漢字</rb><rt>かんじ</rt></ruby>と「世界。」</p>\n"
        '<p dir="rtl">مرحبا بالعالم</p>\n'
        "</body></html>"
    )
    doc = parse_xhtml(raw_xhtml)
    stats = clean_xhtml_text(doc, TextCleanOptions())

    assert stats.encoding_fixes >= 2
    assert stats.ligature_fixes == 1
    assert stats.whitespace_fixes >= 2

    out_str = serialize_xhtml(doc).decode("utf-8")
    # Body prose cleaned and inline spaces around <em> / <code> preserved.
    assert "Perché <em>l\u2019estate</em> ha fiori." in out_str
    assert "Inline <code>x   =   1</code> dopo codice." in out_str
    # <pre> and <style> content strictly untouched.
    assert "<pre>raw   spaces   PerchÃ©   \ufb01</pre>" in out_str
    assert "content: 'PerchÃ©   '" in out_str
    # CJK <ruby> and RTL dir preserved intact.
    assert "<ruby><rb>漢字</rb><rt>かんじ</rt></ruby>" in out_str
    assert 'dir="rtl"' in out_str


def test_bcp47_language_normalization_and_xml_lang_propagation() -> None:
    cases = {
        "ita": "it",
        "it_IT": "it",
        "it-IT": "it",
        "Italian": "it",
        "eng": "en",
        "en_US": "en",
        "en-GB": "en",
        "fra": "fr",
        "fre": "fr",
        "fr_CA": "fr",
        "deu": "de",
        "ger": "de",
        "de-AT": "de",
        "spa": "es",
        "es-419": "es",
        "jpn": "ja",
        "ja_JP": "ja",
        "zho": "zh",
        "chi": "zh",
        "zh_Hans": "zh-Hans",
        "zh-hant-TW": "zh-Hant",
        "ara": "ar",
        "rus": "ru",
        "por": "pt",
        "pt_BR": "pt",
        "pol": "pl",
        "ell": "el",
        "gre": "el",
        "nld": "nl",
        "dut": "nl",
        "iw": "he",
        "in": "id",
        "ast": "ast",
    }
    for raw, expected in cases.items():
        assert normalize_language_tag(raw) == expected, f"Failed for {raw!r}"

    # Invalid / undetermined codes fall back cleanly or return None.
    assert normalize_language_tag("und", fallback="it_IT") == "it"
    assert normalize_language_tag("???", fallback="eng") == "en"
    assert normalize_language_tag("und") is None
    assert normalize_language_tag("zz") is None
    assert normalize_language_tag("en-123456789") is None

    # OPF <dc:language> normalization (updating existing & inserting when missing).
    opf_ita = parse_opf(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        b'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        b"<dc:title>Test</dc:title><dc:language>it_IT</dc:language>"
        b"</metadata></package>"
    )
    assert normalize_opf_language(opf_ita) == "it"
    lang_el = opf_ita.find(".//{http://purl.org/dc/elements/1.1/}language")
    assert lang_el is not None and lang_el.text == "it"

    opf_missing = parse_opf(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        b'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        b"<dc:title>No Lang</dc:title>"
        b"</metadata></package>"
    )
    assert normalize_opf_language(opf_missing, default_language="fra") == "fr"
    lang_missing = opf_missing.find(".//{http://purl.org/dc/elements/1.1/}language")
    assert lang_missing is not None and lang_missing.text == "fr"

    # Propagate xml:lang onto root <html> when missing or non-canonical; keep inner xml:lang.
    doc_no_lang = parse_xhtml(
        (
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
            '<body><p xml:lang="he">שלום</p></body></html>'
        ).encode()
    )
    assert propagate_xhtml_language(doc_no_lang, "it") is True
    assert doc_no_lang.get(f"{{{XML_NS}}}lang") == "it"
    p_el = doc_no_lang.find(".//{http://www.w3.org/1999/xhtml}p")
    assert p_el is not None and p_el.get(f"{{{XML_NS}}}lang") == "he"

    # Already canonical xml:lang stays untouched (returns False).
    assert propagate_xhtml_language(doc_no_lang, "en") is False
    assert doc_no_lang.get(f"{{{XML_NS}}}lang") == "it"

    # Non-canonical root xml:lang="en_US" normalizes to "en".
    doc_locale = parse_xhtml(
        b'<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en_US">'
        b"<head><title>T</title></head><body><p>Hi</p></body></html>"
    )
    assert propagate_xhtml_language(doc_locale, "it") is True
    assert doc_locale.get(f"{{{XML_NS}}}lang") == "en"


def test_mojibake_zero_false_positives_on_uppercase_european_with_nbsp_and_rquote() -> None:
    clean_samples = [
        "Å\u00a010",
        "Ä\u00a0:",
        "STÄ\u00a0!",
        "GÅ\u00a0hem",
        "PÅ\u00a0väg",
        "PÅ\u00a0EN",
        "IRMÃ\u00a0!",
        "IRMÃ\u00a0de",
        "MANHÃ\u00a0:",
        "\u2018IRMÃ\u2019",
        "IRMÃ\u2019",
        "\u2018Ã\u2019",
        "IRMÃ\u2019s",
        "Ä\u2019s",
        "Å\u2019s",
        "Â\u00a0:",
        "BÂ\u00a0!",
    ]
    for sample in clean_samples:
        repaired, fixes = repair_mojibake(sample)
        assert repaired == sample, f"False positive on {sample!r} -> {repaired!r}"
        assert fixes == 0

    # Real mojibake with NBSP and right-single-quote still repairs cleanly.
    repaired_it, fixes_it = repair_mojibake("cittÃ\u00a0 e BonjourÂ\u00a0!")
    assert repaired_it == "città e Bonjour\u00a0!"
    assert fixes_it == 2

    repaired_upper, fixes_upper = repair_mojibake("Ãˆ PERÃ\u2019 CITTÃ€!")
    assert repaired_upper == "È PERÒ CITTÀ!"
    assert fixes_upper == 3


def test_rejects_unknown_three_letter_language_codes_for_fallback() -> None:
    for invalid_code in ("unk", "xyz", "foo", "xxx", "nil", "qaa", "qtz"):
        assert normalize_language_tag(invalid_code) is None
        assert normalize_language_tag(invalid_code, fallback="it_IT") == "it"

    # Real ISO 639-2 three-letter codes without ISO 639-1 equivalents remain valid.
    for valid_3 in ("ast", "fil", "grc", "gsw", "scn", "nap", "yue"):
        assert normalize_language_tag(valid_3) == valid_3

    opf_unk = parse_opf(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        b'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        b"<dc:title>Unknown Lang</dc:title><dc:language>unk</dc:language>"
        b"</metadata></package>"
    )
    assert normalize_opf_language(opf_unk, default_language="it") == "it"
    lang_el = opf_unk.find(".//{http://purl.org/dc/elements/1.1/}language")
    assert lang_el is not None and lang_el.text == "it"


def test_text_cleaner_fast_paths_preserve_exact_stats_and_multilingual_safety() -> None:
    opts = TextCleanOptions(
        fix_encoding=True,
        fix_whitespace=True,
        fix_ocr_ligatures=True,
        fix_punctuation=True,
        normalize_quotes=True,
        normalize_unicode=True,
    )

    # Clean ASCII without triggers: zero changes, zero stats.
    clean_ascii = "Simple clean paragraph without triggers"
    out_ascii, stats_ascii = clean_text(clean_ascii, opts)
    assert out_ascii == clean_ascii
    assert stats_ascii.encoding_fixes == 0
    assert stats_ascii.whitespace_fixes == 0
    assert stats_ascii.ligature_fixes == 0
    assert stats_ascii.punctuation_fixes == 0
    assert stats_ascii.quote_fixes == 0
    assert stats_ascii.unicode_normalizations == 0

    # Mixed ASCII whitespace/control characters where stripping NUL creates a double space.
    dirty_ws = "hello \x00 world\r\nnext\t\tline  end"
    out_ws, stats_ws = clean_text(dirty_ws, TextCleanOptions())
    assert out_ws == "hello world\nnext line end"
    assert stats_ws.whitespace_fixes == 5  # 1 ctrl + 1 crlf + 3 multi-space/tab runs

    # Non-ASCII multilingual + NFD + mojibake + ligature + quotes + punctuation in XHTML.
    nfd_word = unicodedata.normalize("NFD", "caffè")
    doc = parse_xhtml(
        (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head><body>'
            f"<p>PerchÃ© \ufb01ne  {nfd_word} ,e \u201cbonjour\u201d</p>"
            "<p>日本語テスト Привет Ελληνικά مرحبا</p>"
            "</body></html>"
        ).encode()
    )
    totals = clean_xhtml_text(doc, opts)
    paragraphs = ["".join(p.itertext()) for p in doc.iter("{http://www.w3.org/1999/xhtml}p")]
    assert paragraphs[0] == 'Perché fine caffè, e "bonjour"'
    assert paragraphs[1] == "日本語テスト Привет Ελληνικά مرحبا"
    assert totals.encoding_fixes == 1
    assert totals.ligature_fixes == 1
    assert totals.whitespace_fixes == 1
    assert totals.punctuation_fixes == 2
    assert totals.quote_fixes == 2
    assert totals.unicode_normalizations == 1
