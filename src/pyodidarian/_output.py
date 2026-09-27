"""The site directory: which paths may be replaced, and replacing them safely.

A build never writes into the live site. It writes ``<site>.tmp-<pid>`` and swaps it in only
when everything succeeded: the old site is renamed aside to ``<site>.tmp-<pid>-old``, the new
one is renamed in, and the old one is deleted. Any failure, including Ctrl+C, removes the
temporary directory and leaves the previous site exactly as it was.

A directory may be replaced only when it is empty or carries the build marker
``.pyodidarian-build`` that every build writes, so pointing ``build.output-dir`` at a folder
of your own (``docs``, ``data``, ``.``) is refused instead of deleted.
"""

from __future__ import annotations

import os
import shutil
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pyodidarian._version import __version__
from pyodidarian.config import CONFIG_NAME, Config
from pyodidarian.errors import FilesError

MARKER = ".pyodidarian-build"
TMP_INFIX = ".tmp-"
# Windows refuses to rename a directory while another process holds a handle inside it: an
# antivirus scanner or the search indexer looking at new files, or the preview server
# mid-response. Those handles are brief, so the swap retries (0.1 + 0.2 + 0.4 + 0.8 s).
RENAME_ATTEMPTS = 5 if sys.platform == "win32" else 1
RENAME_BACKOFF = 0.1


def output_path(config: Config) -> Path:
    """``build.output-dir`` as an absolute path (relative values are under the root)."""
    raw = Path(config.build.output_dir.replace("\\", "/")).expanduser()
    return (raw if raw.is_absolute() else config.root / raw).resolve()


def is_site(path: Path) -> bool:
    """True when ``path`` is a directory a pyodidarian build or mirror wrote."""
    return (Path(path) / MARKER).is_file()


def check_inside_root(target: Path, root: Path, *, setting: str = "build.output-dir") -> Path:
    """Refuse a ``target`` that is not strictly inside the collection ``root``; return it
    resolved. This is the part of :func:`check_site_dir` that does not look inside the
    directory, so ``deploy`` can check ``build.output-dir`` before a site exists."""
    target = Path(target).resolve()
    root = Path(root).resolve()
    if target == root or target in root.parents:
        raise FilesError(
            f"{setting} is {target}, which is the collection itself or one of its parent "
            "directories; building there would replace your files. Use a subdirectory "
            "such as _site"
        )
    if not target.is_relative_to(root):
        raise FilesError(
            f"{setting} is {target}, which is outside the collection {root}; use a "
            "directory inside it such as _site"
        )
    return target


def check_site_dir(target: Path, *, root: Path | None = None) -> Path:
    """Refuse a site directory that must not be replaced; return it resolved.

    With ``root`` (a collection), the target must lie strictly inside it
    (:func:`check_inside_root`). Always refused: a directory holding ``_pyodidarian.yml``, and
    an existing non-empty directory without the build marker.
    """
    target = Path(target).resolve()
    setting = "build.output-dir" if root is not None else "the destination"
    if root is not None:
        target = check_inside_root(target, root, setting=setting)
    if target.exists() and not target.is_dir():
        raise FilesError(f"{setting} {target} exists and is not a directory")
    if (target / CONFIG_NAME).is_file():
        raise FilesError(f"{target} holds a {CONFIG_NAME}; it is a collection, not a site")
    if target.is_dir() and any(target.iterdir()) and not is_site(target):
        raise FilesError(
            f"{target} already exists and was not written by pyodidarian (it has no "
            f"{MARKER} file), so it will not be replaced. Pick another {setting} or empty it "
            "yourself"
        )
    return target


def check_output_dir(config: Config) -> Path:
    """The collection's output directory, after :func:`check_site_dir`."""
    return check_site_dir(output_path(config), root=config.root)


def write_marker(site: Path) -> None:
    (Path(site) / MARKER).write_text(f"pyodidarian {__version__}\n", encoding="utf-8")


def repo_root(start: Path) -> Path | None:
    """The nearest directory at or above ``start`` holding ``.git`` (a directory or a file)."""
    start = Path(start)
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def leftover_builds(target: Path) -> list[Path]:
    """Temporary directories an interrupted build or swap left next to ``target``."""
    target = Path(target)
    if not target.parent.is_dir():
        return []
    prefix = target.name + TMP_INFIX
    return sorted(p for p in target.parent.iterdir() if p.is_dir() and p.name.startswith(prefix))


def remove_tree(path: Path) -> None:
    """Delete a directory tree, clearing read-only bits (Windows) on the way."""

    def _retry(func, name, _exc):
        os.chmod(name, 0o700)
        func(name)

    if not Path(path).exists():
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_retry)
    else:
        shutil.rmtree(path, onerror=_retry)


def _replace(source: Path, dest: Path) -> None:
    """``os.replace``, retried with backoff while Windows reports the directory busy."""
    for attempt in range(RENAME_ATTEMPTS):
        try:
            os.replace(source, dest)
            return
        except PermissionError:
            if attempt == RENAME_ATTEMPTS - 1:
                raise
            time.sleep(RENAME_BACKOFF * 2**attempt)


@contextmanager
def staged(target: Path) -> Iterator[Path]:
    """Yield an empty ``<target>.tmp-<pid>`` to build into; swap it in if the block succeeds."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}{TMP_INFIX}{os.getpid()}")
    old = target.with_name(f"{target.name}{TMP_INFIX}{os.getpid()}-old")
    remove_tree(tmp)
    remove_tree(old)
    tmp.mkdir()
    try:
        yield tmp
    except BaseException:
        remove_tree(tmp)
        raise
    moved = False
    try:
        if target.exists():
            _replace(target, old)
            moved = True
        _replace(tmp, target)
    except BaseException:
        if moved and not target.exists():
            _replace(old, target)
        remove_tree(tmp)
        raise
    remove_tree(old)
