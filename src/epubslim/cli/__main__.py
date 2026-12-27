"""CLI entry point stub (full subcommands implemented in S4-01)."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from epubslim import __version__


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="epubslim",
        description="Deterministic EPUB optimizer for Xteink pocket e-ink readers.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"epubslim {__version__}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the epubslim CLI."""
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
