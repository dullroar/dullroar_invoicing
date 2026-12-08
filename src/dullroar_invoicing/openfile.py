"""Open a file or a folder with the default program of the operating system."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path


def default_opener(platform: str | None = None) -> Callable[[str], object]:
    """Return the function that opens a path on `platform` (default: this system)."""
    platform = sys.platform if platform is None else platform
    if platform.startswith("win"):
        return _start_file
    program = "open" if platform == "darwin" else "xdg-open"
    return lambda target: subprocess.Popen([program, target])


def open_path(p: str | Path, *, opener: Callable[[str], object] | None = None) -> None:
    """Open `p` with the viewer of the operating system.

    Windows uses `os.startfile`, macOS uses `open` and Linux uses `xdg-open`.
    Tests give an `opener`, so no program starts.
    """
    if opener is None:
        opener = default_opener()
    opener(str(p))


def _start_file(target: str) -> None:
    os.startfile(target)  # Windows only
