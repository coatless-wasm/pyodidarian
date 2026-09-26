"""Collections: find them, read and change their settings.

``catalog()`` and ``collection_example()`` join this module in a later task.
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from pyodidarian import _ui
from pyodidarian.config import (
    CONFIG_NAME,
    Config,
    apply_update,
    check_key,
    emit_warnings,
    load_config,
    normalize_key,
    read_raw,
    write_config,
)
from pyodidarian.errors import ConfigError

PathLike = str | os.PathLike[str]


def is_collection(path: PathLike = ".") -> bool:
    """True when ``path`` itself holds a ``_pyodidarian.yml``."""
    return (Path(path) / CONFIG_NAME).is_file()


def collection_root(path: PathLike = ".") -> Path | None:
    """The nearest directory at or above ``path`` holding ``_pyodidarian.yml``, or None."""
    start = Path(path).resolve()
    if start.is_file():
        start = start.parent
    for candidate in (start, *start.parents):
        if (candidate / CONFIG_NAME).is_file():
            return candidate
    return None


def require_root(path: PathLike = ".") -> Path:
    """Like :func:`collection_root` but raises :class:`ConfigError` when there is none."""
    root = collection_root(path)
    if root is None:
        raise ConfigError(
            f"{Path(path).resolve()} is not inside a pyodidarian collection (no {CONFIG_NAME} "
            "here or in any parent directory); run `pyodidarian catalog` to start one",
            source=CONFIG_NAME,
        )
    return root


def collection_settings(path: PathLike = ".") -> Config:
    """Read and validate the collection's settings; unknown-key warnings are printed."""
    config = load_config(require_root(path))
    emit_warnings(config)
    return config


def settings_get(config: Config | Mapping[str, Any], key: str, default: Any = None) -> Any:
    """One setting by dotted (or slashed) key, e.g. ``settings_get(c, "build.output-dir")``.

    Unset or missing keys return ``default``. Underscores and hyphens are interchangeable.
    """
    node: Any = config.to_dict() if isinstance(config, Config) else config
    for part in normalize_key(key):
        if not isinstance(node, Mapping) or part not in node:
            return default
        node = node[part]
    return default if node is None else node


def _leaf_paths(parts: tuple[str, ...], value: Any) -> Iterator[tuple[str, ...]]:
    if isinstance(value, Mapping) and value and parts[0] != "brand":
        for k, v in value.items():
            yield from _leaf_paths(parts + normalize_key(str(k)), v)
    else:
        yield parts


def settings_set(
    path: PathLike = ".", updates: Mapping[str, Any] | None = None, **kwargs: Any
) -> Config:
    """Change settings and rewrite ``_pyodidarian.yml``; returns the new :class:`Config`.

    Keys may use ``.`` or ``/`` and underscores or hyphens:
    ``settings_set(".", {"build.output-dir": "site"})`` or
    ``settings_set(build={"output_dir": "site"})``. A mapping value is merged; ``None`` removes
    the key so its default applies. The file is written to a temporary name, read back and
    validated, then renamed into place. Comments in the file are not preserved.
    """
    root = require_root(path)
    merged: dict[str, Any] = {**(updates or {}), **kwargs}
    if not merged:
        raise ConfigError("settings_set() needs at least one setting to change", source=CONFIG_NAME)
    raw = read_raw(root / CONFIG_NAME)
    changed: list[str] = []
    for key, value in merged.items():
        parts = normalize_key(key)
        for leaf in _leaf_paths(parts, value):
            check_key(leaf)
            changed.append(".".join(leaf))
        apply_update(raw, parts, value)
    config = write_config(raw, root / CONFIG_NAME)
    emit_warnings(config)
    _ui.success(f"Updated {', '.join(changed)} in {CONFIG_NAME}")
    return config
