# epubslim

Deterministic, 100% local EPUB (and `.kepub.epub`) optimizer for pocket ESP32 e-ink readers (**Xteink X4 Classic**, **Xteink X4**, and **Xteink X3**), sharing a single pure-Python core between a local batch CLI and a zero-upload Pyodide static Web App.

## Highlights

- **Faster Loading & Lower RAM Pressure:** Splits oversized XHTML chapters (`100–120 KB`), strips embedded fonts, scripts, audio/video, SMIL, Adobe XPGT, and extra-manifest junk, and stores pre-compressed images uncompressed (`ZIP_STORED`) so ESP32 readers open books and turn pages faster with less RAM and battery overhead.
- **Crisper Small-Screen Readability:** Sanitizes desktop CSS for pocket e-ink displays (removing fixed widths, floats, shadows, colors, and forced justification), linearizes wide multi-column tables, hoists footnote anchors, and optimizes images with continuous 8-bit grayscale baseline JPEG (or 2-bit indexed PNG for diagrams and Light Novel double-page spread splitting).
- **Automatic Book & Navigation Repair:** Recovers malformed HTML into compact strict UTF-8 XHTML, unwraps Kobo `.kepub.epub` spans, repairs European mojibake without corrupting other scripts, normalizes BCP-47 language metadata for proper hyphenation, repairs broken TOC links, and synchronizes both EPUB 2 (`toc.ncx`) and EPUB 3 (`nav.xhtml`) tables of contents.
- **Book Integrity & Multilingual Safety:** Source `.epub` files are never mutated in place (outputs are committed atomically via `os.replace()`). Enforces DRM rejection, zip-slip, decompression-bomb, and XXE protections, and preserves multilingual typography across Latin/accented, Greek, Cyrillic, CJK (`<ruby>` / vertical writing modes), and RTL (`dir`) books by default.
- **100% Local, Private & Dual-Surface:** Zero servers, zero uploads, zero telemetry. The same pure-Python engine powers both a batch-capable CLI and an offline-capable browser Web UI (`en`/`it`).

## Supported Xteink Devices

| Specification | Xteink X4 Classic *(default)* | Xteink X4 | Xteink X3 |
| --- | --- | --- | --- |
| **Profile ID** | `x4_classic` | `x4` | `x3` |
| **Display** | 4.3" E-Ink (4-level grayscale) | 4.3" E-Ink (4-level grayscale) | 3.7" E-Ink (4-level grayscale) |
| **Resolution / Density** | 480 × 800 (~219 PPI) | 480 × 800 (~219 PPI) | 528 × 792 (~250 PPI) |
| **MCU** | ESP32-S3 (dual-core) | ESP32-C3 (single-core) | ESP32-C3 (single-core) |
| **RAM** | 512 KB SRAM + 8 MB PSRAM | ~380 KB usable SRAM (no PSRAM) | ~380 KB usable SRAM (no PSRAM) |
| **Image Target Bounds** | 480 × 800 (max 1024 px) | 480 × 800 (max 1024 px) | 528 × 792 (max 1024 px) |
| **Default Chapter Split** | 120 KB | 100 KB | 100 KB |

## Presets Guide

| Preset ID | Best For | Image Handling | Chapter Split & Layout |
| --- | --- | --- | --- |
| `balanced` *(default)* | Novels, essays, general non-fiction | Continuous 8-bit grayscale baseline JPEG (Q80, 1.25× contrast boost; skips small baseline JPEGs ≤ 40 KB) | Device default (`120 KB` on `x4_classic`, `100 KB` on `x4`/`x3`), full CSS/font cleanup, table linearization, footnote hoisting, typography-safe text repair |
| `text_only` | Pure prose, minimal file size, Stock firmware | Strips all interior images (retains or generates cover) | `100 KB` chapter chunking + full CSS, DOM, and table cleanup |
| `illustrated_novel` | Books with maps, diagrams, line-art, and photos | Auto-selects 2-bit indexed PNG for low-color diagrams/ornaments and 8-bit grayscale JPEG (Q82, 1.20× contrast) for photos | Device default chapter split + full CSS/DOM/TOC optimization |
| `light_novel` | Light novels and illustrated spreads | 8-bit grayscale JPEG + automatic landscape double-page spread splitting in reading order | Device default chapter split; preserves HTML tables (`linearize_tables=False`) |
| `custom` | Fine-grained overrides | Starts from `balanced` defaults | Customize any option via CLI flags or the Web UI **Advanced Controls** panel |

## CLI Usage

Requires **Python 3.12+** (Windows, macOS, or Linux).

### Installation

```bash
python -m venv .venv
# Activate .venv (Windows: .venv\Scripts\activate | macOS/Linux: source .venv/bin/activate)
pip install -e .
```

### Common Commands

```bash
# Check installed version
epubslim --version

# Optimize a single book (defaults: --device x4_classic --preset balanced)
epubslim optimize book.epub

# Write a single book to an explicit output path
epubslim optimize book.epub -o book-x4.epub --device x4 --preset balanced

# Batch-optimize a library folder recursively for Xteink X3 in Text-Only mode
epubslim optimize ./library -r -d ./optimized --preserve-tree --device x3 --preset text_only --jobs 4

# Preview batch output paths, DRM status, and collisions without writing files
epubslim optimize ./library -r -d ./optimized --dry-run

# Inspect metadata, DRM status, and structural diagnostics (read-only)
epubslim inspect book.epub
epubslim inspect ./library -r --json

# List all supported device profiles and presets
epubslim profiles
epubslim profiles --json
```

### Useful `optimize` Flags

- **Target & Preset:** `--device {x4_classic,x4,x3}`, `--preset {balanced,text_only,illustrated_novel,light_novel,custom}`
- **Images:** `--image-mode {grayscale_jpeg,indexed_png_auto,dithered_4level,color_jpeg,strip_all}`, `--jpeg-quality <40-95>`, `--contrast <1.0-2.5>` / `--no-contrast`
- **CSS, DOM & Structure:** `--chapter-max-kb <N>` / `--no-split-chapters`, `--keep-fonts`, `--no-css-sanitize`, `--no-linearize-tables`, `--no-normalize-footnotes`, `--language <BCP-47>`
- **Text & Filenames:** `--text-cleanup` / `--no-text-cleanup`, `--normalize-quotes`, `--fix-punctuation`, `--filename-format {author-title,title-author,title,original,custom}`, `--filename-template "{series} #{series_index} - {title}"`
- **Batch & Automation:** `-r` / `--recursive`, `-o` / `--output`, `-d` / `--output-dir`, `--preserve-tree`, `--on-conflict {fail,skip,overwrite,rename}`, `--jobs <N>`, `--dry-run`, `--json`

### CLI Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Success (all files processed or inspected cleanly) |
| `1` | Partial or total processing error |
| `2` | Invalid arguments/options or output path conflict (`--on-conflict fail`) |
| `3` | All inputs rejected due to DRM protection or unsupported format |
| `130` | Interrupted by user (`Ctrl+C`), with temporary files cleaned up |

## Static Pyodide Web App

The Web App runs the exact same Python optimization engine locally inside a browser **Pyodide Web Worker** — books never leave your device.

### Features
- English (`en`) and Italian (`it`) UI language switcher.
- Side-by-side **Device** and **Preset** selectors with collapsible **Advanced Controls** for every v1 option.
- **Books Queue** with `Compact` and `Detailed` views, live inspection diagnostics, before/after size savings, per-book reports, aggregate batch savings & progress counter, and single-file or ZIP download.

### Local Preview

```bash
python scripts/build_web.py
python -m http.server -d dist 8000
# Open http://localhost:8000 in a modern browser
```

### Static Hosting (GitHub Pages / Cloudflare Pages)

`python scripts/build_web.py` generates a self-contained static site in `dist/`:
- Includes `dist/.nojekyll` for **GitHub Pages** static publishing.
- Includes `dist/_headers` for **Cloudflare Pages** (security & caching headers).
- Contains only runtime-safe Python modules (`epubslim/core`, `epubslim/engine` minus `batch.py`, `epubslim/web`), static UI assets, and the vendored pure-Python `cssutils` wheel (`tests/` and `cli/` are strictly excluded).

## Development & Verification

```bash
pip install -e ".[dev]"

# Fast offline loop (ruff format/lint, mypy --strict, pure unit tests)
python scripts/verify.py --fast

# Standard suite + consolidated E2E + static Pyodide bundle build
python scripts/verify.py

# Full verification (adds omnibus stress & preset-matrix tests)
python scripts/verify.py --full

# Security & boundary audit (pip-audit, XML/XXE, zip-slip, AST guards)
python scripts/verify.py --security
```

## Changelog & License

- Release history: see [CHANGELOG.md](CHANGELOG.md).
- License: **MIT** — see [LICENSE](LICENSE).
