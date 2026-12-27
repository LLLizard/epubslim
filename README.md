# epubslim

Deterministic, 100% local EPUB optimizer for pocket ESP32 e-ink readers (**Xteink X4 Classic**, **Xteink X4**, and **Xteink X3** across **CrossPoint** and **Stock** firmwares), sharing a single pure-Python core between a local CLI and a zero-upload Pyodide static Web App.

> **Status:** Early development (`v0.1.0a0` — core walking skeleton complete; optimization pipeline, CLI, and static Web UI in progress).

## Highlights

- **100% Local & Private:** Zero servers, zero uploads, zero telemetry — runs locally via Python CLI or in-browser via Pyodide Web Worker.
- **Book Integrity First:** Source `.epub` files are never mutated in place; outputs are written atomically via `os.replace()`. Safely handles multilingual EPUBs (Latin/accented, Greek, Cyrillic, CJK `<ruby>` / vertical text, RTL `dir`).
- **MCU-Friendly Output:** `mimetype` stored first (`ZIP_STORED`), pre-compressed images stored uncompressed (`ZIP_STORED`), strict UTF-8 XHTML, oversized chapter chunking, and synchronized EPUB 2 (`toc.ncx`) + EPUB 3 (`nav.xhtml`) navigation.

## Development Setup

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
