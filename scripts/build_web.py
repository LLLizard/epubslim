"""Cross-platform stdlib builder for the static Pyodide web bundle in dist/.

Copies index.html, static/, and Pyodide-safe src/epubslim/ runtime modules
(strictly excluding cli/, tests/, __pycache__/, __main__.py, and engine/batch.py)
into dist/py/epubslim/, writes sorted POSIX dist/py/manifest.json, dist/_headers,
and dist/.nojekyll for Cloudflare Pages and GitHub Pages compatibility.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_DIR = REPO_ROOT / "dist"

EXCLUDED_DIR_NAMES: frozenset[str] = frozenset({"cli", "tests", "__pycache__"})
EXCLUDED_REL_FILES: frozenset[str] = frozenset({"__main__.py", "engine/batch.py"})
EXCLUDED_SUFFIXES: frozenset[str] = frozenset({".pyc", ".pyo"})

HEADERS_CONTENT = (
    "/*\n"
    "  X-Content-Type-Options: nosniff\n"
    "  Referrer-Policy: no-referrer\n"
    "/py/*\n"
    "  Cache-Control: public, max-age=300\n"
    "/static/*\n"
    "  Cache-Control: public, max-age=300\n"
)


def _should_include_py_module(rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    if any(part in EXCLUDED_DIR_NAMES for part in parts):
        return False
    if rel_posix in EXCLUDED_REL_FILES:
        return False
    if any(rel_posix.endswith(suffix) for suffix in EXCLUDED_SUFFIXES):
        return False
    return rel_posix.endswith(".py")


def build_web_bundle(
    output_dir: Path | None = None,
    repo_root: Path | None = None,
) -> list[str]:
    """Assemble the static web bundle and return the sorted manifest entries."""
    root = (repo_root or REPO_ROOT).resolve()
    dist_dir = (output_dir or (root / "dist")).resolve()

    index_src = root / "index.html"
    static_src = root / "static"
    pkg_src = root / "src" / "epubslim"

    if not index_src.is_file():
        raise FileNotFoundError(f"Missing index.html at {index_src}")
    if not static_src.is_dir():
        raise FileNotFoundError(f"Missing static/ directory at {static_src}")
    if not pkg_src.is_dir():
        raise FileNotFoundError(f"Missing src/epubslim/ package at {pkg_src}")

    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    dist_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(index_src, dist_dir / "index.html")
    shutil.copytree(
        static_src,
        dist_dir / "static",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )

    py_root = dist_dir / "py"
    pkg_dst = py_root / "epubslim"
    pkg_dst.mkdir(parents=True, exist_ok=True)

    manifest_entries: list[str] = []
    for src_file in sorted(pkg_src.rglob("*.py")):
        if not src_file.is_file():
            continue
        rel_in_pkg = src_file.relative_to(pkg_src).as_posix()
        if not _should_include_py_module(rel_in_pkg):
            continue
        dst_file = pkg_dst / Path(*rel_in_pkg.split("/"))
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, dst_file)
        manifest_entries.append(f"epubslim/{rel_in_pkg}")

    manifest_entries.sort()
    manifest_path = py_root / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest_entries, indent=2) + "\n",
        encoding="utf-8",
    )

    (dist_dir / "_headers").write_text(HEADERS_CONTENT, encoding="utf-8")
    (dist_dir / ".nojekyll").write_text("", encoding="utf-8")

    return manifest_entries


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="build_web.py",
        description="Build the static Pyodide web bundle for epubslim.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Target output directory for the static bundle (default: ./dist).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    entries = build_web_bundle(output_dir=args.output_dir)
    print(f"Built web bundle in {args.output_dir} ({len(entries)} Python modules).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
