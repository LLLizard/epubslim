# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.1.0] - 2027-01-01

### Added
- **Multilingual Web UI (`en`/`it`/`es`/`fr`/`de`):** Replaced the two-language header toggle with an in-memory 5-locale `<select>` (`en`, `it`, `es`, `fr`, `de`) with 1:1 translation key parity and warm wood-toned category plaques in Advanced Controls.
- **Opt-In Deploy Metadata & Security Headers:** Added opt-in build-time SEO/Search Console metadata (`--site-url`, `--google-site-verification`), opt-in GitHub footer link (`--github-url`), strict `Content-Security-Policy` headers in `dist/_headers`, SVG/ICO favicons, and a localized Pyodide CDN privacy note across all 5 locales.

### Changed
- **Core & Engine Pipeline Throughput:** Cached and fast-pathed CSS sanitization (`css_cleaner.py`), switched RGB-to-grayscale conversion ahead of `LANCZOS` resizing (`image_processor.py`), removed redundant ZIP opens, `resolve()` calls, repeated CSS re-reads, and directory walks (`container.py`, `pipeline.py`), and added ASCII/trigger and non-copying XHTML serialization fast-paths (`text_cleaner.py`, `xhtml.py`, `chapter_splitter.py`).
- **Web Runtime Boot & Batch Overhead:** Preloaded `more-itertools` via `py.loadPackage` with `deps=False` for the vendored `cssutils` wheel in `static/worker.js`, and eliminated duplicate per-book `validateCurrentOptions()` RPC calls during batch runs in `static/app.js`.
- **Docs & Test Hygiene:** Aligned `README.md` with all five Web UI locales (`en`/`it`/`es`/`fr`/`de`) and migrated image pixel assertions in tests to a Pillow 10–14 compatible `get_flattened_data()` fallback helper.

## [1.0.0] - 2026-12-29

Initial public release of **epubslim** — a deterministic, 100% local EPUB and `.kepub.epub` optimizer for pocket ESP32 e-ink readers (**Xteink X4 Classic**, **Xteink X4**, and **Xteink X3**), sharing a single pure-Python optimization engine across a local batch CLI and a zero-upload Pyodide static Web App.

### Added

#### Core Domain & Optimization Pipeline (`epubslim.core`)
- **Device Profiles & Presets:** Data-driven hardware profiles for `x4_classic` (default, 480×800, 120 KB split threshold), `x4` (480×800, 100 KB), and `x3` (528×792, 100 KB), plus five content-focused presets: `balanced`, `text_only`, `illustrated_novel`, `light_novel`, and `custom`.
- **Strict XHTML Recovery & DOM Cleanup:** XXE-safe `lxml` XHTML parser (`resolve_entities=False`, `no_network=True`, `load_dtd=False`), compact UTF-8 XHTML serializer, Kobo `.kepub.epub` `koboSpan` and redundant `<span>`/`<div>` unwrapping, script/audio/video/SMIL/Adobe XPGT pruning, and opt-in heading page breaks.
- **Multilingual Text & Language Normalization:** Safe European mojibake repair validated against CJK, Cyrillic, Greek, and RTL scripts; NFC Unicode normalization; CJK-safe whitespace cleanup; opt-in quote/punctuation normalization (off by default); and universal BCP-47 `dc:language` / `xml:lang` normalization.
- **4.3" E-Ink CSS Sanitization:** Strips embedded fonts and dangling `font-family` rules, prunes unused selectors and empty stylesheets, removes desktop layout hacks (fixed widths, floats, shadows, colors, forced justification), and strips inline styles while preserving `direction` and `writing-mode`.
- **Tables & Footnotes Optimization:** Linearizes wide multi-column tables (with `rowspan` tracking) into readable small-screen blocks and hoists inline footnote anchors to block level while preserving `epub:type="noteref"` / `footnote` semantics.
- **Image Processing & Cover Generation:** Supports `grayscale_jpeg` (continuous 8-bit grayscale baseline JPEG, default), `indexed_png_auto` (2-bit indexed PNG for diagrams/line-art + grayscale JPEG for photos), lossless `dithered_4level` PNG, `color_jpeg`, and `strip_all`, with small-JPEG fast-path skipping, orphan/post-CSS image pruning, inline `<svg>` unwrapping, and automatic missing-cover generation registered for EPUB 2 + EPUB 3.
- **Light Novel Spreads & Oversized Chapter Splitting:** Splits landscape double-page spreads in reading order with full OPF manifest registration, and chunks oversized XHTML chapters with `<head>` cloning, spine/manifest updates, and cross-file `#fragment` link rewriting.
- **TOC Repair & Bidirectional Sync:** Repairs broken TOC hrefs and synchronizes nested hierarchy across both EPUB 2 (`toc.ncx`) and EPUB 3 (`nav.xhtml`).
- **Extract-Before-Strip Metadata & Filenames:** Extracts `{title}`, `{author}`, `{series}`, `{series_index}`, and `{year}` before stripping store/Calibre clutter so custom output filename templates remain accurate.

#### Container, Engine & Batch Execution (`epubslim.engine`)
- **Hardened Archive Handling:** Enforces zip-slip path traversal rejection, decompression-bomb size/count/ratio limits, DRM detection and clean rejection, `.kepub.epub` acceptance, and atomic `os.replace()` output commits (source `.epub` files are never mutated in place).
- **MCU-Friendly Repackaging:** Stores `mimetype` first uncompressed (`ZIP_STORED`), keeps pre-compressed media uncompressed (`ZIP_STORED`), deflates text/XML/CSS, drops unreferenced extra-manifest junk files, and isolates pipeline exceptions with guaranteed temporary-directory cleanup.
- **Single-Threaded Pipeline & CLI Batch Pool:** Pyodide-safe `process_epub()` / `inspect_epub()` pipeline plus CLI-only recursive discovery, conflict policies (`fail`, `skip`, `overwrite`, `rename`), pre-flight planning, and optional `--jobs` worker pool (`engine/batch.py`).

#### Local CLI (`epubslim.cli`)
- Thin `argparse` CLI with `optimize`, `inspect`, and `profiles` subcommands, `--dry-run`, machine-readable `--json` output, structured progress on `stderr`, and canonical exit codes (`0`, `1`, `2`, `3`, `130`).

#### Static Pyodide Web App (`epubslim.web`, `index.html`, `static/`)
- 100% client-side browser interface powered by a Pyodide Web Worker with zero uploads and zero `localStorage` tracking.
- Full-width stacked layout with Device + Preset selectors, collapsible Advanced Controls (all v1 options), `Compact` / `Detailed` queue switcher, per-book inspection diagnostics & optimization report cards, aggregate batch savings & live progress bar, individual or ZIP downloads, and English (`en`) / Italian (`it`) localization.
- Cross-platform static bundle builder (`scripts/build_web.py`) outputting deploy-ready `dist/` artifacts with `.nojekyll` (GitHub Pages) and `_headers` (Cloudflare Pages).

#### Quality Gates, Verification & CI
- Unified cross-platform verification runner (`scripts/verify.py`) supporting `--fast`, standard, `--full`, `--security`, and composable `--agent` modes (`ruff`, `mypy --strict`, pure offline unit tests, consolidated E2E & omnibus stress tests, static bundle boundary checks, AST security checks, and `pip-audit`).
- GitHub Actions CI matrix across Linux and Windows on Python 3.12 and 3.13 (`.github/workflows/ci.yml`).

[Unreleased]: https://github.com/LLLizard/epubslim/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/LLLizard/epubslim/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/LLLizard/epubslim/releases/tag/v1.0.0
