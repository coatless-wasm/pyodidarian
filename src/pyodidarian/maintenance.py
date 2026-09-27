"""Housekeeping: remove a collection's build output, and report or clear the cache."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from packaging.version import InvalidVersion, Version

from pyodidarian import _output, _paths, _ui
from pyodidarian.collection import PathLike, require_root
from pyodidarian.config import load_config
from pyodidarian.errors import EngineError


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def clean_shelves(path: PathLike = ".") -> list[Path]:
    """Remove the collection's output directory and any ``<output>.tmp-*`` leftovers from
    interrupted builds; return what was removed. The download cache is left alone.

    The output directory is removed only when it passes the same guard ``bind`` uses: a
    directory without the build marker is never deleted.
    """
    config = load_config(require_root(path))
    target = _output.check_output_dir(config)
    removed = []
    for candidate in (target, *_output.leftover_builds(target)):
        if candidate.exists():
            _output.remove_tree(candidate)
            removed.append(candidate)
    if removed:
        _ui.success(f"Removed {', '.join(p.name for p in removed)}")
    else:
        _ui.info("Nothing to remove")
    return removed


@dataclass(frozen=True)
class CacheInfo:
    """What the download cache holds, in bytes."""

    path: Path
    runtimes: dict[str, int] = field(default_factory=dict)
    wheels: int = 0
    index: int = 0
    metadata: int = 0

    @property
    def total(self) -> int:
        return sum(self.runtimes.values()) + self.wheels + self.index + self.metadata

    def __repr__(self) -> str:
        runtimes = ", ".join(f"{v} {_ui.human_size(n)}" for v, n in self.runtimes.items())
        return (
            f"CacheInfo({self.path}: {_ui.human_size(self.total)}; runtimes [{runtimes}], "
            f"wheels {_ui.human_size(self.wheels)}, index {_ui.human_size(self.index)}, "
            f"metadata {_ui.human_size(self.metadata)})"
        )


def pyodide_cache_info() -> CacheInfo:
    """Sizes of the cached Pyodide runtimes, wheels, index pages and package metadata."""
    root = _paths.cache_dir()
    runtime_root = root / "runtime"
    runtimes = (
        {p.name: _size(p) for p in sorted(runtime_root.iterdir()) if p.is_dir()}
        if runtime_root.is_dir()
        else {}
    )
    info = CacheInfo(
        path=root,
        runtimes=runtimes,
        wheels=_size(_paths.wheels_dir()) if _paths.wheels_dir().exists() else 0,
        index=_size(_paths.index_dir()) if _paths.index_dir().exists() else 0,
        metadata=_size(_paths.metadata_dir()) if _paths.metadata_dir().exists() else 0,
    )
    _ui.info(f"{root}: {_ui.human_size(info.total)}")
    for version, size in info.runtimes.items():
        _ui.info(f"  Pyodide {version}: {_ui.human_size(size)}")
    _ui.info(
        f"  wheels {_ui.human_size(info.wheels)}, index pages {_ui.human_size(info.index)}, "
        f"metadata {_ui.human_size(info.metadata)}"
    )
    return info


def _runtime_name(version: str) -> str:
    """``"v314.0.2"`` gives ``"314.0.2"``, the name of its runtime directory. Anything that is
    not a version (``""``, ``"../.."``, a path) raises, so a clear never leaves the cache."""
    text = str(version).strip().lstrip("v")
    try:
        Version(text)
    except InvalidVersion:
        raise EngineError(f"{version!r} is not a Pyodide version") from None
    return text


def pyodide_cache_clear(versions: str | Iterable[str] | None = None) -> int:
    """Delete cached downloads; return the bytes freed.

    ``versions=None`` clears everything: every runtime, wheel, index page and metadata file.
    Named versions (``"314.0.2"``) remove only those runtimes; every name is checked first,
    and one that is not a version raises :class:`EngineError` before anything is deleted.
    """
    root = _paths.cache_dir()
    if versions is None:
        targets = [root / "runtime", _paths.wheels_dir(), _paths.index_dir(), _paths.metadata_dir()]
    else:
        names = [versions] if isinstance(versions, str) else list(versions)
        targets = [_paths.runtime_dir(_runtime_name(v)) for v in names]
    freed = 0
    for target in targets:
        if target.exists():
            freed += _size(target)
            _output.remove_tree(target)
    _ui.success(f"Freed {_ui.human_size(freed)} from {root}")
    return freed
