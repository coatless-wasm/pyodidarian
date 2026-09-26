"""Where pyodidarian keeps downloaded things.

The cache root is ``PYODIDARIAN_CACHE_DIR`` when set, otherwise the platform's user cache
directory. Everything under it can be deleted at any time; it is re-downloaded on demand.

Layout::

    <cache>/runtime/<pyodide-version>/   Pyodide core files + pyodide-lock.json (+ .complete)
    <cache>/wheels/                      wheels by sha256 (distribution, index, built)
    <cache>/index/                       PEP 691/503 index pages (10 minute TTL, ETag)
    <cache>/metadata/                    PEP 658 / wheel METADATA, keyed by wheel sha256
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ENV_VAR = "PYODIDARIAN_CACHE_DIR"


def cache_dir() -> Path:
    """The cache root. Not created here; callers create the subdirectory they write to."""
    override = os.environ.get(ENV_VAR, "").strip()
    if override:
        return Path(override).expanduser()
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Caches" / "pyodidarian"
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local) if local else home / "AppData" / "Local"
        return base / "pyodidarian" / "Cache"
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else home / ".cache"
    return base / "pyodidarian"


def runtime_dir(version: str) -> Path:
    return cache_dir() / "runtime" / version


def wheels_dir() -> Path:
    return cache_dir() / "wheels"


def index_dir() -> Path:
    return cache_dir() / "index"


def metadata_dir() -> Path:
    return cache_dir() / "metadata"
