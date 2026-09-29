"""``pyodide-lock.json``: the packages the Pyodide distribution ships.

Names are canonicalized (PEP 503) everywhere: the lock's keys are already canonical, but its
``depends`` lists and ``name`` fields are not (``pydantic_core``, ``Pillow``).
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packaging.utils import canonicalize_name

from pyodidarian.errors import ResolutionError


@dataclass(frozen=True)
class LockEntry:
    name: str  # canonical
    display_name: str  # as the lock spells it (used for the site lock's `name`)
    version: str
    file_name: str
    sha256: str
    depends: tuple[str, ...]  # canonical names
    imports: tuple[str, ...]
    package_type: str  # "package" | "shared_library" | ...
    install_dir: str


@dataclass(frozen=True)
class PyodideLock:
    """A parsed lock. ``raw`` is the JSON as read (P6b extends it into the site lock)."""

    info: Mapping[str, str]
    packages: Mapping[str, LockEntry]
    raw: Mapping[str, Any]

    @property
    def abi(self) -> str:
        return self.info["abi_version"]

    @property
    def platform(self) -> str:
        return self.info["platform"]

    def get(self, name: str) -> LockEntry | None:
        return self.packages.get(canonicalize_name(name))

    def closure(self, names: Iterable[str]) -> list[LockEntry]:
        """Every entry reachable from ``names`` through ``depends``, in first-seen order."""
        seen: dict[str, LockEntry] = {}
        stack: list[str] = [str(canonicalize_name(n)) for n in names][::-1]
        while stack:
            name = stack.pop()
            if name in seen:
                continue
            entry = self.packages.get(name)
            if entry is None:
                raise ResolutionError(f"{name} is not in the Pyodide distribution")
            seen[name] = entry
            stack.extend(reversed(entry.depends))
        return list(seen.values())

    def import_map(self) -> dict[str, str]:
        """Top-level import name -> canonical package name (``PIL`` -> ``pillow``)."""
        out: dict[str, str] = {}
        for entry in self.packages.values():
            for imp in entry.imports:
                out.setdefault(imp, entry.name)
        return out


def parse_pyodide_lock(data: bytes | str | Mapping[str, Any]) -> PyodideLock:
    """Parse lock JSON (bytes, text or an already-decoded mapping)."""
    try:
        raw = json.loads(data) if isinstance(data, (bytes, str)) else data
    except ValueError as err:  # JSONDecodeError, or UnicodeDecodeError for bytes
        raise ResolutionError(f"pyodide-lock.json is malformed (not valid JSON: {err})") from None
    try:
        info = {k: str(v) for k, v in raw["info"].items()}
        missing = [k for k in ("abi_version", "platform", "python") if k not in info]
        if missing:
            raise KeyError(f"info.{missing[0]}")
        packages: dict[str, LockEntry] = {}
        for key, entry in raw["packages"].items():
            name = canonicalize_name(key)
            packages[name] = LockEntry(
                name=name,
                display_name=str(entry.get("name", key)),
                version=str(entry["version"]),
                file_name=str(entry["file_name"]),
                sha256=str(entry["sha256"]),
                depends=tuple(canonicalize_name(d) for d in entry.get("depends", ())),
                imports=tuple(entry.get("imports", ())),
                package_type=str(entry.get("package_type", "package")),
                install_dir=str(entry.get("install_dir", "site")),
            )
    except (KeyError, TypeError, AttributeError) as err:
        raise ResolutionError(f"pyodide-lock.json is malformed (missing {err})") from None
    return PyodideLock(info=info, packages=packages, raw=raw)


def load_pyodide_lock_file(path: Path) -> PyodideLock:
    return parse_pyodide_lock(Path(path).read_bytes())


_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def wheel_imports(data: bytes) -> tuple[str, ...]:
    """Top-level import names in a wheel (for a site lock's ``imports`` field).

    Real top-level packages and modules only: ``*.dist-info``, ``*.data``, ``*.libs``
    (vendored shared libraries) and ``__pycache__`` are skipped; ``mod.py`` gives ``mod``.
    """
    names: set[str] = set()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for member in zf.namelist():
            first, sep, _ = member.partition("/")
            if first.endswith((".dist-info", ".data", ".libs")) or first == "__pycache__":
                continue
            if sep:
                candidate = first  # a package directory
            elif first.endswith((".py", ".so")):
                candidate = first.split(".", 1)[0]  # a top-level module or extension
            else:
                continue  # a stray top-level file such as LICENSE
            if _IDENTIFIER.match(candidate):
                names.add(candidate)
    return tuple(sorted(names))
