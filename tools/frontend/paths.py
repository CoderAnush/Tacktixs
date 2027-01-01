"""Where the sibling tool packages live, so each page module can import them without its own sys.path set-up.

    import paths
    paths.use("board")          # then:  import tboard

The release package keeps the same layout (`board/`, `humanmode/` and `opponent/` beside `frontend/`).
"""
from __future__ import annotations

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]


def use(*names: str) -> None:
    """Make the named tool packages importable (once each)."""
    for name in names:
        folder = str(TOOLS / name)
        if folder not in sys.path:
            sys.path.insert(0, folder)
