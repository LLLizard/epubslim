# epubslim

Deterministic, 100% local EPUB (and `.kepub.epub`) optimizer for pocket ESP32 e-ink readers (**Xteink X4 Classic**, **Xteink X4**, and **Xteink X3**), sharing a single pure-Python core between a local CLI and a zero-upload Pyodide static Web App.

> **Status:** Feature-complete pre-release (`v0.1.0a0`) — the full optimization pipeline, local batch CLI, static Pyodide Web App, and CI suite are implemented and verified; currently undergoing Web UI polish and `v1.0.0` pre-release verification.

## Highlights

- **Faster Loading & Lower RAM Pressure:** Automatically splits oversized XHTML chapters (`100–120 KB`), strips embedded fonts, scripts, audio/video, SMIL, Adobe XPGT, and orphan files, and stores pre-compressed images uncompressed (`ZIP_STORED`) so ESP32 readers open books and turn pages faster with less memory and battery overhead.
- **Crisper Small-Screen Readability:** Sanitizes desktop CSS for pocket e-ink displays (removing fixed widths, floats, shadows, colors, and forced justification), linearizes wide multi-column tables, hoists footnote anchors, and optimizes images with continuous 8-bit grayscale baseline JPEG (or 2-bit indexed PNG for diagrams and Light Novel double-page spread splitting).
- **Automatic Book & Navigation Repair:** Recovers malformed HTML into compact strict UTF-8 XHTML, unwraps Kobo `.kepub.epub` spans, fixes European mojibake without corrupting other scripts, normalizes BCP-47 language metadata for proper hyphenation, repairs broken TOC links, and synchronizes both EPUB 2 (`toc.ncx`) and EPUB 3 (`nav.xhtml`) tables of contents.
- **Book Integrity & Multilingual Safety:** Source `.epub` files are never mutated in place (outputs are committed atomically via `os.replace()`). Enforces DRM rejection, zip-slip, decompression-bomb, and XXE protections, and preserves multilingual typography across Latin/accented, Greek, Cyrillic, CJK (`<ruby>` / vertical text), and RTL (`dir`) books by default.
- **100% Local, Private & Dual-Surface:** Zero servers, zero uploads, zero telemetry. The same pure-Python engine powers both a batch-capable CLI and an offline-capable browser Web UI (`en`/`it`) with five presets: `balanced`, `text_only`, `illustrated_novel`, `light_novel`, and `custom`.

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

## Quick Start

Requires **Python 3.12+**.

```bash
python -m venv .venv
# Activate .venv, then install:
pip install -e .

# Optimize a single book (defaults: --device x4_classic --preset balanced)
epubslim optimize book.epub

# Batch-optimize a library folder for Xteink X3 in Text-Only mode
epubslim optimize ./library -r -d ./optimized --device x3 --preset text_only

# Inspect an EPUB or list all device profiles & presets
epubslim inspect book.epub
epubslim profiles
```

To build and preview the static Pyodide Web App locally:

```bash
python scripts/build_web.py
python -m http.server -d dist 8000
```

## Development & Verification

```bash
pip install -e ".[dev]"

# Fast offline checks (lint, format, mypy, pure unit tests)
python scripts/verify.py --fast

# Standard suite + E2E + static Pyodide bundle build
python scripts/verify.py

# Full verification & security audit
python scripts/verify.py --full
python scripts/verify.py --security
```

## License

MIT — see [LICENSE](LICENSE).
