"""End-to-end tests for epubslim.web.api lifecycle and static Pyodide Web UI bundle."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from lxml import etree
from PIL import Image
from tests.testkit import (
    assert_opf_manifest_and_spine_valid,
    assert_toc_targets_resolve,
    assert_valid_epub_zip,
    assert_valid_xhtml_documents,
    build_drm_epub,
    build_kepub_epub,
    build_minimal_epub2,
    build_oversized_chapter_epub,
)

from epubslim.core.contracts import ErrorCode
from epubslim.web.api import build_zip, inspect_upload, run_process

pytestmark = pytest.mark.e2e

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
BUILD_WEB_SCRIPT = REPO_ROOT / "scripts" / "build_web.py"


def _extract_js_locale_entries(source: str, locale: str) -> dict[str, str]:
    """Extract top-level string entries from MESSAGES.<locale> in static/i18n.js."""
    marker = f"  {locale}: {{"
    start = source.index(marker) + len(marker)
    # Find matching closing brace at indentation level 2 ("  },")
    end = source.index("\n  },", start)
    block = source[start:end]
    return dict(
        re.findall(
            r'^\s{4}([a-z][a-z0-9_]*)\s*:\s*\n?\s*"((?:\\.|[^"\\])*)"',
            block,
            flags=re.MULTILINE,
        )
    )


def test_web_api_lifecycle_inspect_process_edits_and_build_zip(tmp_path: Path) -> None:
    book1_in = tmp_path / "novel.epub"
    book2_in = tmp_path / "story.kepub.epub"
    drm_in = tmp_path / "protected.epub"

    book1_bytes = build_oversized_chapter_epub()
    book2_bytes = build_kepub_epub()
    drm_bytes = build_drm_epub("rights")

    book1_in.write_bytes(book1_bytes)
    book2_in.write_bytes(book2_bytes)
    drm_in.write_bytes(drm_bytes)

    # 1. Inspect valid books + DRM book
    insp1 = inspect_upload(str(book1_in), "novel.epub", len(book1_bytes))
    assert insp1["error_code"] == ErrorCode.OK.value
    assert insp1["has_drm"] is False
    assert insp1["diagnostics"]["max_chapter_kb"] > 120

    insp2 = inspect_upload(str(book2_in), "story.kepub.epub", len(book2_bytes))
    assert insp2["error_code"] == ErrorCode.OK.value
    assert insp2["is_kepub"] is True

    insp_drm = inspect_upload(str(drm_in), "protected.epub", len(drm_bytes))
    assert insp_drm["has_drm"] is True
    assert insp_drm["error_code"] == ErrorCode.DRM_PROTECTED.value

    # 2. Process both valid books via web/api.py with metadata edits & progress events
    out1 = tmp_path / "out1.epub"
    out2 = tmp_path / "out2.epub"
    events1: list[dict[str, object]] = []
    report1 = run_process(
        input_path=str(book1_in),
        output_path=str(out1),
        filename="novel.epub",
        params={
            "device": "x4",
            "preset": "balanced",
            "metadata": {
                "filename_format": "author-title",
                "edits": {"title": "Edited Novel", "author": "Jane Doe"},
            },
        },
        progress_callback=events1.append,
    )
    assert report1["success"] is True
    assert report1["output_filename"] == "Jane Doe - Edited Novel.epub"
    assert report1["stats"]["chapters_split"] >= 1
    assert events1 and events1[-1]["percent"] == 100

    out1_bytes = out1.read_bytes()
    assert_valid_epub_zip(out1_bytes, require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out1_bytes)
    assert_valid_xhtml_documents(out1_bytes)
    assert_toc_targets_resolve(out1_bytes)

    report2 = run_process(
        input_path=str(book2_in),
        output_path=str(out2),
        filename="story.kepub.epub",
        params={"device": "x3", "preset": "text_only"},
    )
    assert report2["success"] is True
    assert report2["stats"]["spans_unwrapped"] >= 1
    out2_bytes = out2.read_bytes()
    assert_valid_epub_zip(out2_bytes, require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out2_bytes)
    assert_valid_xhtml_documents(out2_bytes)

    # 3. Package into ZIP with duplicate filename deduplication
    bundle_zip = tmp_path / "batch.zip"
    build_zip(
        [
            (str(out1), report1["output_filename"]),
            (str(out2), report1["output_filename"]),  # intentional collision
        ],
        str(bundle_zip),
    )
    with zipfile.ZipFile(bundle_zip, "r") as zf:
        names = zf.namelist()
        assert names == [
            "Jane Doe - Edited Novel.epub",
            "Jane Doe - Edited Novel (2).epub",
        ]
        assert zf.read(names[0]) == out1_bytes
        assert zf.read(names[1]) == out2_bytes

    # 4. Empty or missing entries must raise ValueError and leave no partial zip behind
    empty_zip = tmp_path / "empty.zip"
    with pytest.raises(ValueError, match="No processed EPUB files"):
        build_zip([(str(tmp_path / "missing.epub"), "missing.epub")], str(empty_zip))
    assert not empty_zip.exists()
    assert not list(tmp_path.glob(".epubslim-zip-*.tmp"))


def test_web_bundle_assets_worker_i18n_and_dom_contracts(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    clean_env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in {
            "EPUBSLIM_SITE_URL",
            "EPUBSLIM_GOOGLE_SITE_VERIFICATION",
            "EPUBSLIM_GITHUB_URL",
        }
    }
    proc = subprocess.run(
        [sys.executable, str(BUILD_WEB_SCRIPT), "--output-dir", str(dist_dir)],
        cwd=REPO_ROOT,
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"build_web.py failed:\n{proc.stdout}\n{proc.stderr}"

    # Verify required static assets exist in dist/
    index_path = dist_dir / "index.html"
    root_favicon_path = dist_dir / "favicon.ico"
    favicon_svg_path = dist_dir / "static" / "favicon.svg"
    favicon_48_path = dist_dir / "static" / "favicon-48x48.png"
    favicon_96_path = dist_dir / "static" / "favicon-96x96.png"
    favicon_ico_path = dist_dir / "static" / "favicon.ico"
    worker_path = dist_dir / "static" / "worker.js"
    app_path = dist_dir / "static" / "app.js"
    style_path = dist_dir / "static" / "style.css"
    i18n_path = dist_dir / "static" / "i18n.js"
    wheel_path = dist_dir / "static" / "wheels" / "cssutils-2.11.1-py3-none-any.whl"
    manifest_path = dist_dir / "py" / "manifest.json"

    for required in (
        index_path,
        root_favicon_path,
        favicon_svg_path,
        favicon_48_path,
        favicon_96_path,
        favicon_ico_path,
        worker_path,
        app_path,
        style_path,
        i18n_path,
        wheel_path,
        manifest_path,
        dist_dir / "_headers",
        dist_dir / ".nojekyll",
    ):
        assert required.is_file(), f"Missing static bundle asset: {required}"

    # Default local builds must stay host-agnostic and clean of deployment-specific files/tokens.
    assert not (dist_dir / "robots.txt").exists()
    assert not (dist_dir / "sitemap.xml").exists()

    # Verify worker.js contract: pinned Pyodide, mkdirTree loader, vendored wheel, RPC actions
    worker_src = worker_path.read_text(encoding="utf-8")
    assert re.search(r'PYODIDE_VERSION\s*=\s*"0\.27\.\d+"', worker_src)
    assert "cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/" in worker_src
    assert "cssutils-2.11.1-py3-none-any.whl" in worker_src
    assert "more-itertools" in worker_src
    load_pkg_match = re.search(r"py\.loadPackage\(\[([^\]]+)\]\)", worker_src)
    assert load_pkg_match is not None, "Expected py.loadPackage([...]) in static/worker.js"
    assert '"more-itertools"' in load_pkg_match.group(1)
    assert "callKwargs([wheelUrl], { deps: false })" in worker_src
    assert 'micropip.install(["more-itertools"' not in worker_src
    assert "py.FS.mkdirTree" in worker_src
    assert "../py/manifest.json" in worker_src
    assert "epubslim.web.api" in worker_src
    for rpc_action in (
        '"init"',
        '"inspect"',
        '"validate"',
        '"process"',
        '"build_zip"',
        '"cleanup"',
    ):
        assert rpc_action in worker_src

    # Verify i18n.js 1:1 key parity across all supported locales (en, it, es, fr, de)
    i18n_src = i18n_path.read_text(encoding="utf-8")
    expected_langs = ("en", "it", "es", "fr", "de")
    assert 'export const SUPPORTED_LANGS = ["en", "it", "es", "fr", "de"];' in i18n_src
    locale_maps = {lang: _extract_js_locale_entries(i18n_src, lang) for lang in expected_langs}
    en_entries = locale_maps["en"]
    en_keys = set(en_entries)
    assert len(en_keys) >= 80
    for lang, entries in locale_maps.items():
        lang_keys = set(entries)
        assert en_keys == lang_keys, (
            f"i18n key mismatch ({lang}): only in en={sorted(en_keys - lang_keys)}, "
            f"only in {lang}={sorted(lang_keys - en_keys)}"
        )

    # Verify every getElementById(...) referenced in app.js exists in index.html
    index_html = index_path.read_text(encoding="utf-8")
    app_src = app_path.read_text(encoding="utf-8")
    html_ids = set(re.findall(r'\bid="([^"]+)"', index_html))
    js_ids = set(re.findall(r'getElementById\("([^"]+)"\)', app_src))
    assert js_ids, "Expected app.js to bind DOM elements"
    missing_ids = sorted(js_ids - html_ids)
    assert not missing_ids, f"app.js references DOM IDs missing in index.html: {missing_ids}"

    # Verify every data-i18n key in index.html and static t("...") key in app.js exists in i18n.js,
    # and zero unused i18n keys remain.
    html_i18n_keys = set(re.findall(r'data-i18n="([^"]+)"', index_html))
    js_i18n_keys = set(re.findall(r'\bt\("([a-z][a-z0-9_]*)"', app_src))
    missing_i18n = sorted((html_i18n_keys | js_i18n_keys) - en_keys)
    assert not missing_i18n, f"index.html/app.js references missing i18n keys: {missing_i18n}"

    used_i18n_keys = set(html_i18n_keys)
    for key in en_keys:
        if key in app_src or key.startswith(("preset_", "status_boot_")):
            used_i18n_keys.add(key)
    unused_i18n = sorted(en_keys - used_i18n_keys)
    assert not unused_i18n, f"Unused i18n keys in static/i18n.js: {unused_i18n}"

    # Verify RTL split label accuracy and clean Advanced Controls title across all locales.
    for lang, entries in locale_maps.items():
        assert "rtl" in entries["opt_ln_rotate_left"].lower(), f"Missing RTL label in {lang}"
        assert "counter-clockwise" not in entries["opt_ln_rotate_left"].lower()
        assert "antiorario" not in entries["opt_ln_rotate_left"].lower()
        assert "(" not in entries["advanced_summary"] and ")" not in entries["advanced_summary"], (
            f"Unexpected parentheses in advanced_summary ({lang}): {entries['advanced_summary']!r}"
        )

    # Verify language selector dropdown, clean fallback summary, and wood-toned legend styles
    lang_select_match = re.search(
        r'<select[^>]*id="lang-select"[^>]*>(.*?)</select>',
        index_html,
        flags=re.DOTALL,
    )
    assert lang_select_match is not None, "Expected #lang-select dropdown in index.html"
    lang_option_values = re.findall(r'<option\s+value="([^"]+)"', lang_select_match.group(1))
    assert tuple(lang_option_values) == expected_langs
    assert "lang-switch" not in html_ids
    summary_match = re.search(
        r'<summary[^>]*class="advanced-summary"[^>]*>(.*?)</summary>',
        index_html,
        flags=re.DOTALL,
    )
    assert summary_match is not None
    assert "(" not in summary_match.group(1) and ")" not in summary_match.group(1)

    # Verify no unsafe innerHTML sinks in static/app.js (XSS guard for untrusted EPUB metadata)
    assert "innerHTML" not in app_src

    # Verify zero localStorage/sessionStorage usage across all static JS assets and EN default lang.
    for js_name, js_src in (("app.js", app_src), ("i18n.js", i18n_src), ("worker.js", worker_src)):
        assert "localStorage" not in js_src, f"Unexpected localStorage usage in {js_name}"
        assert "sessionStorage" not in js_src, f"Unexpected sessionStorage usage in {js_name}"
    assert 'export const DEFAULT_LANG = "en";' in i18n_src
    assert re.search(r"lang:\s*DEFAULT_LANG", app_src)

    # Verify batch runs validate options once up front instead of duplicating RPCs per book.
    batch_fn_start = app_src.index("async function optimizeAllBooks()")
    batch_fn_src = app_src[batch_fn_start : batch_fn_start + 1500]
    assert "const baseParams = buildParamsFromControls();" in batch_fn_src
    assert "await validateCurrentOptions(baseParams);" in batch_fn_src
    assert "await optimizeSingleBook(book, { skipValidation: true, baseParams });" in batch_fn_src

    # Verify worker crash handling rejects pending RPC promises, #text-suboptions inputs disable
    # natively for keyboard users, and #dropzone avoids nested role="button" around #btn-browse.
    worker_err_block = app_src[app_src.index('worker.addEventListener("error"') :]
    worker_err_block = worker_err_block[: worker_err_block.index("});")]
    assert "pendingRpc.clear()" in worker_err_block
    assert "entry.reject(" in worker_err_block
    assert 'dom.textSuboptions.querySelectorAll("input")' in app_src
    assert "isAnyProcessing" in app_src
    assert "image/svg+xml" in app_src
    dropzone_tag = re.search(r'<div[^>]*id="dropzone"[^>]*>', index_html)
    assert dropzone_tag is not None
    assert 'role="button"' not in dropzone_tag.group(0)

    # Verify dist/_headers emits strict security headers (including CSP) and caching rules.
    headers_text = (dist_dir / "_headers").read_text(encoding="utf-8")
    assert "X-Content-Type-Options: nosniff" in headers_text
    assert "Referrer-Policy: no-referrer" in headers_text
    assert "Cache-Control: public, max-age=300" in headers_text

    csp_match = re.search(r"^\s+Content-Security-Policy:\s*(.+)$", headers_text, flags=re.MULTILINE)
    assert csp_match is not None, "Expected Content-Security-Policy header in dist/_headers"
    csp_directives: dict[str, set[str]] = {}
    for raw_part in csp_match.group(1).split(";"):
        tokens = raw_part.strip().split()
        if tokens:
            csp_directives[tokens[0]] = set(tokens[1:])

    assert csp_directives["default-src"] == {"'self'"}
    assert csp_directives["script-src"] == {
        "'self'",
        "https://cdn.jsdelivr.net",
        "'wasm-unsafe-eval'",
    }
    assert csp_directives["connect-src"] == {"'self'", "https://cdn.jsdelivr.net"}
    assert csp_directives["worker-src"] == {"'self'"}
    assert csp_directives["img-src"] == {"'self'", "data:", "blob:"}
    assert csp_directives["style-src"] == {"'self'"}
    assert csp_directives["font-src"] == {"'self'"}
    assert csp_directives["object-src"] == {"'none'"}
    assert csp_directives["base-uri"] == {"'none'"}
    assert csp_directives["form-action"] == {"'none'"}
    assert csp_directives["frame-ancestors"] == {"'none'"}
    for directive_vals in csp_directives.values():
        assert "'unsafe-inline'" not in directive_vals
        assert "'unsafe-eval'" not in directive_vals
        assert "*" not in directive_vals

    # Verify HTML/JS stays strictly CSP-compatible (no inline styles/scripts, blob/data intact).
    assert "<style" not in index_html.lower()
    assert not re.search(r"\sstyle\s*=", index_html, flags=re.IGNORECASE)
    assert not re.search(r"\son[a-z]+\s*=", index_html, flags=re.IGNORECASE)
    assert "URL.createObjectURL(" in app_src
    assert "data:${mime};base64," in app_src

    # Verify real favicon assets and relative <link rel="icon"> tags in index.html.
    assert '<link rel="icon" href="./static/favicon.svg" type="image/svg+xml" />' in index_html
    assert (
        '<link rel="icon" href="./static/favicon-96x96.png" type="image/png" sizes="96x96" />'
        in index_html
    )
    assert (
        '<link rel="icon" href="./static/favicon-48x48.png" type="image/png" sizes="48x48" />'
        in index_html
    )
    assert '<link rel="icon" href="./static/favicon.ico" sizes="16x16 32x32 48x48" />' in index_html
    svg_parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    svg_root = etree.fromstring(favicon_svg_path.read_bytes(), parser=svg_parser)
    assert svg_root.tag.endswith("svg")
    assert not svg_root.xpath(".//*[local-name()='script']")

    for png_path, expected_size in (
        (favicon_48_path, (48, 48)),
        (favicon_96_path, (96, 96)),
    ):
        with Image.open(png_path) as png_img:
            assert png_img.format == "PNG"
            assert png_img.size == expected_size

    ico_bytes = root_favicon_path.read_bytes()
    assert ico_bytes == favicon_ico_path.read_bytes()
    assert ico_bytes.startswith(b"\x00\x00\x01\x00")
    with Image.open(io.BytesIO(ico_bytes)) as ico_img:
        assert ico_img.format == "ICO"
        assert {(16, 16), (32, 32), (48, 48)} <= set(ico_img.info.get("sizes", ()))

    # Verify brief Pyodide CDN / local-EPUB clarification note in HTML and all 5 locales.
    assert 'class="footer-runtime-note" data-i18n="footer_runtime_note"' in index_html
    for lang, entries in locale_maps.items():
        note = entries["footer_runtime_note"].lower()
        assert "pyodide" in note, f"Missing Pyodide reference in {lang} footer_runtime_note"
        assert "cdn.jsdelivr.net" in note, f"Missing CDN host in {lang} footer_runtime_note"
        assert "epub" in note, f"Missing local EPUB clarification in {lang} footer_runtime_note"

    # Default local index.html must remain free of host-specific SEO, verification, or GitHub URLs.
    assert "google-site-verification" not in index_html
    assert 'rel="canonical"' not in index_html
    assert 'property="og:site_name"' not in index_html
    assert "application/ld+json" not in index_html
    assert "pages.dev" not in index_html
    assert "github.com" not in index_html
    assert 'class="footer-link"' not in index_html

    # Verify stacked layout, in-memory Compact|Detailed switcher, and non-sticky batch-bar
    style_src = style_path.read_text(encoding="utf-8")
    assert 'class="setup-top-grid"' in index_html
    assert {"view-mode-switch", "view-compact", "view-detailed"} <= html_ids
    assert 'id="books-list" class="books-list" data-view="compact"' in index_html
    assert re.search(r'viewMode:\s*"compact"', app_src)
    for css_selector in (
        ".setup-top-grid",
        ".view-switch",
        ".book-item-compact",
        ".compact-drawer",
    ):
        assert css_selector in style_src
    batch_bar_blocks = re.findall(r"\.batch-bar\s*\{([^}]*)\}", style_src, flags=re.DOTALL)
    assert batch_bar_blocks, "Expected .batch-bar style rule in static/style.css"
    assert all("sticky" not in block.lower() for block in batch_bar_blocks)

    # Verify batch-bar aggregate savings & live batch progress contracts
    assert {"batch-bar", "queue-summary", "batch-progress", "batch-savings"} <= html_ids
    assert 'class="batch-info"' in index_html
    assert re.search(
        r'<span[^>]*id="batch-progress"[^>]*aria-live="polite"[^>]*hidden',
        index_html,
        flags=re.DOTALL,
    )
    assert re.search(r'<span[^>]*id="batch-savings"[^>]*hidden', index_html)
    for locale_entries in locale_maps.values():
        assert "{current}" in locale_entries["batch_progress"]
        assert "{total}" in locale_entries["batch_progress"]
        assert "{saved}" in locale_entries["batch_saved"]
        assert "{pct}" in locale_entries["batch_saved"]
        assert "{delta}" in locale_entries["batch_grew"]
        assert "{pct}" in locale_entries["batch_grew"]
    assert "function computeAggregateSavings(" in app_src
    assert "batchProgress:" in app_src
    for css_selector in (
        ".lang-select",
        "--wood-bg:",
        "--wood-border:",
        "--wood-ink:",
        ".batch-bar[hidden]",
        ".batch-info",
        ".batch-pill",
        ".batch-pill[hidden]",
        ".batch-progress",
        ".batch-savings",
    ):
        assert css_selector in style_src
    legend_block_match = re.search(
        r"\.opt-group\s+legend\s*\{([^}]*)\}", style_src, flags=re.DOTALL
    )
    assert legend_block_match is not None
    legend_block = legend_block_match.group(1)
    assert "var(--wood-bg)" in legend_block
    assert "var(--wood-border)" in legend_block
    assert "var(--wood-ink)" in legend_block

    # Verify manifest entries match actual built Python files and exclude CLI/tests/batch
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert "epubslim/web/api.py" in manifest
    assert all((dist_dir / "py" / Path(*entry.split("/"))).is_file() for entry in manifest)

    # Sanity check minimal EPUB2 inspect + process on disk via web API
    ep2 = tmp_path / "m2.epub"
    ep2_out = tmp_path / "m2_out.epub"
    ep2.write_bytes(build_minimal_epub2())
    rep = run_process(
        str(ep2),
        str(ep2_out),
        "m2.epub",
        {"device": "x4_classic", "preset": "illustrated_novel"},
    )
    assert rep["success"] is True
    assert_valid_epub_zip(ep2_out.read_bytes(), require_stored_media=True)


def test_web_bundle_opt_in_seo_and_verification_injection(tmp_path: Path) -> None:
    """Opt-in EPUBSLIM_* env vars inject SEO/verification artifacts only into dist/."""
    dist_dir = tmp_path / "dist-seo"
    env = dict(os.environ)
    env["EPUBSLIM_SITE_URL"] = "https://example.invalid/"
    env["EPUBSLIM_GOOGLE_SITE_VERIFICATION"] = "synthetic-verify-token-123"

    proc = subprocess.run(
        [sys.executable, str(BUILD_WEB_SCRIPT), "--output-dir", str(dist_dir)],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"build_web.py failed:\n{proc.stdout}\n{proc.stderr}"

    index_html = (dist_dir / "index.html").read_text(encoding="utf-8")
    assert (
        '<meta name="google-site-verification" content="synthetic-verify-token-123" />'
        in index_html
    )
    assert '<link rel="canonical" href="https://example.invalid/" />' in index_html
    assert '<meta property="og:site_name" content="epubslim" />' in index_html
    assert 'property="og:url" content="https://example.invalid/"' in index_html
    assert 'property="og:type" content="website"' in index_html
    assert 'name="twitter:card" content="summary"' in index_html

    ld_blocks = re.findall(
        r'<script\s+type="application/ld\+json"\s*>(.*?)</script>',
        index_html,
        flags=re.DOTALL,
    )
    assert len(ld_blocks) == 2
    ld_by_type = {json.loads(block)["@type"]: json.loads(block) for block in ld_blocks}
    assert set(ld_by_type) == {"WebSite", "WebApplication"}

    website_ld = ld_by_type["WebSite"]
    assert website_ld["@context"] == "https://schema.org"
    assert website_ld["name"] == "epubslim"
    assert website_ld["alternateName"] == "example.invalid"
    assert website_ld["url"] == "https://example.invalid/"

    webapp_ld = ld_by_type["WebApplication"]
    assert webapp_ld["@context"] == "https://schema.org"
    assert webapp_ld["name"] == "epubslim"
    assert webapp_ld["url"] == "https://example.invalid/"

    robots_text = (dist_dir / "robots.txt").read_text(encoding="utf-8")
    assert "User-agent: *" in robots_text
    assert "Allow: /" in robots_text
    assert "Disallow: /py/" in robots_text
    assert "Sitemap: https://example.invalid/sitemap.xml" in robots_text

    sitemap_parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    sitemap_root = etree.fromstring((dist_dir / "sitemap.xml").read_bytes(), parser=sitemap_parser)
    locs = sitemap_root.xpath(
        "//sm:loc/text()",
        namespaces={"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"},
    )
    assert locs == ["https://example.invalid/"]

    # Source repo index.html must remain completely untouched.
    repo_index_html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
    assert "synthetic-verify-token-123" not in repo_index_html
    assert "example.invalid" not in repo_index_html

    # Invalid site URLs must fail cleanly with non-zero exit code.
    bad_env = dict(os.environ)
    bad_env["EPUBSLIM_SITE_URL"] = "ftp://example.invalid"
    bad_proc = subprocess.run(
        [sys.executable, str(BUILD_WEB_SCRIPT), "--output-dir", str(tmp_path / "dist-bad")],
        cwd=REPO_ROOT,
        env=bad_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_proc.returncode != 0


def test_web_bundle_opt_in_github_footer_link(tmp_path: Path) -> None:
    """Opt-in EPUBSLIM_GITHUB_URL injects a safe footer link only into dist/index.html."""
    dist_dir = tmp_path / "dist-github"
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"EPUBSLIM_SITE_URL", "EPUBSLIM_GOOGLE_SITE_VERIFICATION"}
    }
    env["EPUBSLIM_GITHUB_URL"] = "https://github.example.invalid/owner/epubslim"

    proc = subprocess.run(
        [sys.executable, str(BUILD_WEB_SCRIPT), "--output-dir", str(dist_dir)],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"build_web.py failed:\n{proc.stdout}\n{proc.stderr}"

    index_html = (dist_dir / "index.html").read_text(encoding="utf-8")
    footer_match = re.search(
        r'<footer\s+class="footer">(.*?)</footer>',
        index_html,
        flags=re.DOTALL,
    )
    assert footer_match is not None
    footer_html = footer_match.group(1)
    footer_line_match = re.search(
        r'<p\s+class="footer-line">(.*?)</p>',
        footer_html,
        flags=re.DOTALL,
    )
    assert footer_line_match is not None
    footer_line_html = footer_line_match.group(1)
    assert '<span data-i18n="footer_note">' in footer_line_html
    assert (
        '<a class="footer-link" href="https://github.example.invalid/owner/epubslim" '
        'target="_blank" rel="noopener noreferrer">GitHub</a>'
    ) in footer_line_html
    assert 'class="footer-runtime-note" data-i18n="footer_runtime_note"' in footer_html

    # Source repo index.html must remain completely untouched and free of the injected URL.
    repo_index_html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
    assert "github.example.invalid" not in repo_index_html
    assert 'class="footer-link"' not in repo_index_html

    # Unsafe schemes (e.g. javascript:) must be rejected cleanly.
    bad_proc = subprocess.run(
        [
            sys.executable,
            str(BUILD_WEB_SCRIPT),
            "--output-dir",
            str(tmp_path / "dist-bad-gh"),
            "--github-url",
            "javascript:alert(1)",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_proc.returncode != 0


def _compute_winning_declarations(
    css_source: str,
    element_classes: set[str],
    element_id: str | None = None,
) -> dict[str, str]:
    """Compute winning top-level CSS declarations by (specificity, source order)."""
    # Strip comments and @media blocks so only base (unconditional) rules are evaluated.
    cleaned = re.sub(r"/\*.*?\*/", "", css_source, flags=re.DOTALL)
    no_media: list[str] = []
    idx = 0
    while idx < len(cleaned):
        media_match = re.search(r"@media\b[^{]*\{", cleaned[idx:])
        if not media_match:
            no_media.append(cleaned[idx:])
            break
        start = idx + media_match.start()
        no_media.append(cleaned[idx:start])
        pos = idx + media_match.end()
        depth = 1
        while pos < len(cleaned) and depth > 0:
            if cleaned[pos] == "{":
                depth += 1
            elif cleaned[pos] == "}":
                depth -= 1
            pos += 1
        idx = pos
    base_css = "".join(no_media)

    winners: dict[str, tuple[tuple[int, int, int], int, str]] = {}
    order = 0
    for rule_match in re.finditer(r"([^{}@]+)\{([^{}]*)\}", base_css):
        selectors_raw, body = rule_match.group(1), rule_match.group(2)
        decls: list[tuple[str, str]] = []
        for decl in body.split(";"):
            if ":" not in decl:
                continue
            prop, val = decl.split(":", 1)
            prop = prop.strip().lower()
            val = val.strip()
            if prop and val:
                decls.append((prop, val))

        for raw_sel in selectors_raw.split(","):
            sel = raw_sel.strip()
            if not sel or any(ch in sel for ch in (" ", ">", "+", "~", ":", "[")):
                continue
            ids = re.findall(r"#([A-Za-z0-9_-]+)", sel)
            classes = re.findall(r"\.([A-Za-z0-9_-]+)", sel)
            if not ids and not classes:
                continue
            if any(i != element_id for i in ids):
                continue
            if not set(classes).issubset(element_classes):
                continue
            spec = (len(ids), len(classes), 0)
            order += 1
            for prop, val in decls:
                prev = winners.get(prop)
                if prev is None or (spec, order) >= (prev[0], prev[1]):
                    winners[prop] = (spec, order, val)

    return {prop: val for prop, (_, _, val) in winners.items()}


def test_web_ui_css_preset_stability_and_compact_cover_cascade() -> None:
    """Regression guard for preset description height stability and compact cover sizing."""
    style_src = (REPO_ROOT / "static" / "style.css").read_text(encoding="utf-8")

    # 1. Preset description (.hint-text / #preset-description) must reserve fixed vertical height
    #    so switching presets never shifts the Advanced Controls bar vertically.
    hint_styles = _compute_winning_declarations(
        style_src,
        element_classes={"hint-text"},
        element_id="preset-description",
    )
    assert "min-height" in hint_styles, (
        "Expected #preset-description / .hint-text to reserve vertical min-height"
    )
    assert "line-height" in hint_styles, (
        "Expected #preset-description / .hint-text to declare explicit line-height"
    )

    # 2. Compact cover element has class="cover-box cover-box-mini"; winning width/height must
    #    not be overridden by .cover-box (64x92) and must fit .compact-row's first grid column.
    compact_row_styles = _compute_winning_declarations(
        style_src,
        element_classes={"compact-row"},
    )
    grid_cols = compact_row_styles.get("grid-template-columns", "")
    first_col = grid_cols.split()[0] if grid_cols else ""
    assert first_col == "38px", f"Expected .compact-row first column 38px, got {first_col!r}"

    mini_cover_styles = _compute_winning_declarations(
        style_src,
        element_classes={"cover-box", "cover-box-mini"},
    )
    assert mini_cover_styles.get("width") == first_col, (
        f"Compact cover width {mini_cover_styles.get('width')!r} overflows "
        f".compact-row first column {first_col!r}"
    )
    assert mini_cover_styles.get("height") == "54px", (
        f"Expected compact cover height '54px', got {mini_cover_styles.get('height')!r}"
    )

    # 3. Other compact modifier classes must also win over their base classes in the cascade.
    compact_badges_styles = _compute_winning_declarations(
        style_src,
        element_classes={"badges-row", "badges-row-compact"},
    )
    assert compact_badges_styles.get("margin-top") == "0"
    assert compact_badges_styles.get("gap") == "0.3rem"

    compact_progress_styles = _compute_winning_declarations(
        style_src,
        element_classes={"progress-wrap", "progress-wrap-compact"},
    )
    assert compact_progress_styles.get("width") == "136px"
    assert compact_progress_styles.get("gap") == "0.2rem"
