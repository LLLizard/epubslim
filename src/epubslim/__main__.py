"""Module entry point for ``python -m epubslim``."""

from __future__ import annotations

import sys

from epubslim.cli.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
