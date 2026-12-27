# epubslim

Deterministic, 100% local EPUB optimizer for pocket ESP32 e-ink readers (**Xteink X4 Classic**, **Xteink X4**, and **Xteink X3** across **CrossPoint** and **Stock** firmwares), sharing a single pure-Python core between a local CLI and a zero-upload Pyodide static Web App.

> **Status:** Early development (`v0.1.0a0`) — core XHTML, DOM, text, CSS, table, and footnote pipeline complete; image optimization, splitting, TOC sync, CLI, and static Web UI in progress.

## Highlights

- **100% Local & Private:** Zero servers, zero uploads, zero telemetry — runs locally via Python CLI or in-browser via a Pyodide Web Worker.
- **Book Integrity First:** Source `.epub` files are never mutated in place; outputs are written atomically via `os.replace()`. Safely preserves multilingual EPUBs (Latin/accented, Greek, Cyrillic, CJK `<ruby>` / vertical text, RTL `dir`).
- **MCU-Friendly Output:** `mimetype` stored first (`ZIP_STORED`), pre-compressed media stored uncompressed (`ZIP_STORED`), compact UTF-8 XHTML, small-screen CSS cleanup, and clean reader navigation.

## Current Progress

- **Done:** Safe ZIP container (zip-slip & bomb guards, DRM rejection, `.kepub.epub` handling, atomic writes), device/firmware profiles, metadata extraction & planner, XXE-safe XHTML parsing/serialization, DOM & script/media pruning, multilingual text cleanup & BCP-47 language normalization, 4.3" e-ink CSS sanitization, wide-table linearization, and footnote anchor hoisting.
- **In Progress:** Image optimization & cover generation, chapter/double-page splitting, EPUB 2/3 TOC sync & repair, local CLI, and static Pyodide Web UI.

## Development Setup

Requires **Python 3.12+**.

```bash
python -m venv .venv
# Activate .venv, then:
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
