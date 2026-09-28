"""Copying the Pyodide runtime and wheels into a site, for offline builds and mirrors.

Every file is hashed while it is copied and checked against the sha256 the Pyodide lock, the
index or the build recorded, so a corrupt cache entry never reaches a site. The site gets its
own ``pyodide-lock.json`` listing exactly the wheels it carries, index and local ones
included, so ``loadPackage`` finds all of them without leaving the site.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import shutil
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from packaging.utils import canonicalize_name

from pyodidarian import _http, engine
from pyodidarian.engine import PyodideVersion
from pyodidarian.errors import BuildError
from pyodidarian.resolver.index import fetch_wheel
from pyodidarian.resolver.pyodide_lock import PyodideLock, wheel_imports
from pyodidarian.resolver.resolve import ClosureEntry

PLOTLY_JS = "plotly/package_data/plotly.min.js"


@dataclass(frozen=True)
class VendoredWheel:
    """A wheel copied into the site: ``rel`` is its site-relative POSIX path."""

    entry: ClosureEntry
    path: Path
    rel: str
    sha256: str


def engine_dir(version: PyodideVersion) -> str:
    """``pyodide/<version>``: the version is in the path, so its files can be immutable."""
    return f"pyodide/{version.version}"


def copy_hashed(source: Path, dest: Path) -> str:
    """Copy ``source`` to ``dest`` and return the sha256 of the bytes copied."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with Path(source).open("rb") as src, dest.open("wb") as dst:
        for chunk in iter(lambda: src.read(1 << 20), b""):
            digest.update(chunk)
            dst.write(chunk)
    return digest.hexdigest()


def vendor_runtime(version: PyodideVersion, site: Path) -> list[Path]:
    """Copy the cached runtime's core files (not its lock) into ``pyodide/<version>/``."""
    runtime = engine.ensure_runtime(version)
    target = Path(site) / engine_dir(version)
    copied = []
    for name in (*engine.CORE_FILES, *engine.OPTIONAL_FILES):
        if name == engine.LOCK_FILE or not (runtime / name).is_file():
            continue
        target.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(runtime / name, target / name)
        copied.append(target / name)
    return copied


def _fetch_verified(entry: ClosureEntry, dest: Path) -> str:
    if entry.url is None or entry.sha256 is None:
        raise BuildError(f"{entry.pin} has no download URL or sha256")
    try:
        cached = fetch_wheel(entry.url, entry.file_name, entry.sha256)
        digest = copy_hashed(cached, dest)
        if digest != entry.sha256:  # the cache entry is corrupt: fetch it once more
            cached.unlink(missing_ok=True)
            cached = fetch_wheel(entry.url, entry.file_name, entry.sha256)
            digest = copy_hashed(cached, dest)
        if digest != entry.sha256:
            raise BuildError(f"{entry.file_name} does not match its sha256")
    except BaseException:
        # never leave a corrupt or partial copy at dest, on any failure path (a mismatch
        # here or the retry's own fetch_wheel raising outright). Best-effort: a locked file
        # (more likely on Windows) must not replace the real error with a cleanup one.
        with contextlib.suppress(OSError):
            dest.unlink(missing_ok=True)
        raise
    return digest


def vendor_wheels(
    entries: Sequence[ClosureEntry], site: Path, version: PyodideVersion
) -> dict[str, VendoredWheel]:
    """Download (through the wheel cache) and copy distribution and index wheels into
    ``pyodide/<version>/``. Every failure is collected; one :class:`BuildError` lists them."""
    rel_dir = engine_dir(version)

    def one(entry: ClosureEntry) -> VendoredWheel:
        rel = f"{rel_dir}/{entry.file_name}"
        dest = Path(site) / rel
        return VendoredWheel(entry, dest, rel, _fetch_verified(entry, dest))

    outcomes = _http.map_concurrent(one, list(entries))
    failed = [o for o in outcomes if not o.ok]
    if failed:
        lines = "\n".join(f"  - {o.item.pin}: {o.error}" for o in failed)
        raise BuildError(f"could not vendor {len(failed)} package(s):\n{lines}")
    return {o.item.name: o.value for o in outcomes if o.value is not None}


def wheel_rel(entry: ClosureEntry, sha256: str) -> str:
    """``wheels/<sha8>/<file>`` for a local or GitHub wheel: a rebuild gets a new URL."""
    return f"wheels/{sha256[:8]}/{entry.file_name}"


def copy_built_wheels(entries: Iterable[ClosureEntry], site: Path) -> dict[str, VendoredWheel]:
    """Copy local and GitHub wheels into ``wheels/<sha8>/``, checking each hash."""
    out: dict[str, VendoredWheel] = {}
    for entry in entries:
        if entry.path is None or entry.sha256 is None:
            raise BuildError(f"{entry.pin} was not built in this run")
        rel = wheel_rel(entry, entry.sha256)
        dest = Path(site) / rel
        try:
            digest = copy_hashed(Path(entry.path), dest)
            if digest != entry.sha256:
                raise BuildError(f"{entry.file_name} changed while the site was being built")
        except BaseException:
            # never leave a mismatched copy at dest; best-effort, as above
            with contextlib.suppress(OSError):
                dest.unlink(missing_ok=True)
            raise
        out[entry.name] = VendoredWheel(entry, dest, rel, digest)
    return out


def site_lock(
    lock: PyodideLock, wheels: Mapping[str, VendoredWheel], version: PyodideVersion
) -> dict[str, Any]:
    """The site's ``pyodide-lock.json``: the distribution's entries for the wheels the site
    carries, plus an entry for every index, local and GitHub wheel, pointing at its file
    relative to ``pyodide/<version>/``. Raises :class:`BuildError` if a ``depends`` target
    is missing, because ``loadPackage`` would fail on it at runtime.

    A distribution entry keeps its ``depends`` as the Pyodide lock spells them
    (``pydantic_core``, ``Cartopy``): ``loadPackage`` canonicalises every name, as it does
    for the CDN's lock, so the check compares canonical names. The dependencies an extra
    added (``jsonschema[format-nongpl]``, with ``packages.extras: install``) are appended, so
    loading the package loads them too.
    """
    base = engine_dir(version)
    packages: dict[str, Any] = {}
    for name, wheel in sorted(wheels.items()):
        entry = wheel.entry
        if entry.source == "distribution":
            data = dict(lock.raw["packages"][name])
            depends = list(data.get("depends", []))
            listed = {canonicalize_name(d) for d in depends}
            depends += [d for d in entry.depends if canonicalize_name(d) not in listed]
            packages[name] = {**data, "depends": depends, "sha256": wheel.sha256}
            continue
        parent = PurePosixPath(wheel.rel).parent.as_posix()
        file_name = PurePosixPath(wheel.rel).name if parent == base else f"../../{wheel.rel}"
        packages[name] = {
            "name": name,
            "version": entry.version,
            "file_name": file_name,
            "install_dir": "site",
            "sha256": wheel.sha256,
            "package_type": "package",
            "imports": list(wheel_imports(wheel.path.read_bytes())),
            "depends": list(entry.depends),
            "unvendored_tests": False,
        }
    missing = [
        f"{name} depends on {dep}"
        for name, data in packages.items()
        for dep in data.get("depends", [])
        if canonicalize_name(dep) not in packages
    ]
    if missing:
        raise BuildError("the site's package lock is incomplete: " + "; ".join(missing))
    return {"info": dict(lock.raw["info"]), "packages": packages}


def write_site_lock(site: Path, version: PyodideVersion, data: Mapping[str, Any]) -> Path:
    path = Path(site) / engine_dir(version) / engine.LOCK_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    return path


def extract_plotly_js(wheel: Path) -> bytes | None:
    """plotly.js from a plotly wheel, so an offline site renders figures without the CDN."""
    try:
        with zipfile.ZipFile(wheel) as zf:
            return zf.read(PLOTLY_JS)
    except (KeyError, zipfile.BadZipFile, OSError):
        return None
