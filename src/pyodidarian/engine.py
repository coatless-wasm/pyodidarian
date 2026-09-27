"""The Pyodide engine: which versions are supported, their lock, and the cached runtime.

``_data/pyodide-versions.json`` lists every Pyodide version tested with the vendored
exlibris-py. A version on a tested minor line (``314.0.x``) that is not listed is accepted
with a warning; anything else is an error listing the tested versions.

The runtime comes from the npm ``pyodide`` tarball, verified against the registry's
``dist.integrity`` (SHA-512), and is cached under ``<cache>/runtime/<version>/``. The
``.complete`` marker (file -> sha256) is written only after every file verified.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import tarfile
import tempfile
from dataclasses import dataclass
from functools import cache
from importlib import resources
from pathlib import Path

from packaging.version import InvalidVersion, Version

from pyodidarian import _http, _paths, _ui
from pyodidarian.errors import EngineError, HttpError, ResolutionError
from pyodidarian.resolver.pyodide_lock import PyodideLock, parse_pyodide_lock

CDN_TEMPLATE = "https://cdn.jsdelivr.net/pyodide/v{version}/full/"
NPM_REGISTRY = "https://registry.npmjs.org"
CORE_FILES = (
    "pyodide.js",
    "pyodide.mjs",
    "pyodide.asm.mjs",
    "pyodide.asm.wasm",
    "python_stdlib.zip",
    "pyodide-lock.json",
)
OPTIONAL_FILES = ("pyodide.js.map", "pyodide.mjs.map")
MARKER = ".complete"
LOCK_FILE = "pyodide-lock.json"


@dataclass(frozen=True)
class PyodideVersion:
    """One Pyodide release. ``tested`` is False for an unlisted patch on a tested line."""

    version: str
    python: str  # runtime Python, e.g. "3.14.2"
    abi: str  # e.g. "2026_0"
    released: str  # ISO date; "" for an untested version
    tested: bool = True

    @property
    def minor_line(self) -> str:
        v = Version(self.version)
        return f"{v.major}.{v.minor}"

    @property
    def python_short(self) -> str:
        v = Version(self.python)
        return f"{v.major}.{v.minor}"

    @property
    def cdn_url(self) -> str:
        return CDN_TEMPLATE.format(version=self.version)


@cache
def tested_versions() -> tuple[PyodideVersion, ...]:
    """The version table, oldest first."""
    text = (
        resources.files("pyodidarian")
        .joinpath("_data/pyodide-versions.json")
        .read_text(encoding="utf-8")
    )
    rows = json.loads(text)["versions"]
    versions = [PyodideVersion(r["version"], r["python"], r["abi"], r["released"]) for r in rows]
    return tuple(sorted(versions, key=lambda v: Version(v.version)))


def default_version() -> PyodideVersion:
    """The newest tested version."""
    return tested_versions()[-1]


def select_version(requested: str | None = None, *, warn: bool = True) -> PyodideVersion:
    """Map ``pyodide.version`` (None = default) to a :class:`PyodideVersion`."""
    table = tested_versions()
    if requested is None:
        return default_version()
    text = str(requested).strip().lstrip("v")
    listed = ", ".join(v.version for v in table)
    try:
        wanted = Version(text)
    except InvalidVersion:
        raise EngineError(f"{requested!r} is not a Pyodide version; tested: {listed}") from None
    if len(wanted.release) != 3:
        raise EngineError(f"{requested!r} is not a full Pyodide version (x.y.z); tested: {listed}")
    for v in table:
        if Version(v.version) == wanted:
            return v
    line = [v for v in table if v.minor_line == f"{wanted.major}.{wanted.minor}"]
    if not line:
        raise EngineError(f"Pyodide {text} is not supported; tested versions: {listed}")
    base = line[-1]
    if warn:
        _ui.warning(
            f"Pyodide {text} is not in the tested list ({listed}); using it with the "
            f"{base.minor_line} line's settings (Python {base.python}, ABI {base.abi})"
        )
    return PyodideVersion(text, base.python, base.abi, "", tested=False)


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def load_lock(version: PyodideVersion, *, base_url: str | None = None) -> PyodideLock:
    """The version's ``pyodide-lock.json``: from the cache, else downloaded once from the CDN
    (``base_url`` overrides the CDN directory, for mirrors and tests)."""
    path = _paths.runtime_dir(version.version) / LOCK_FILE
    if path.is_file():
        try:
            return _checked_lock(parse_pyodide_lock(path.read_bytes()), version)
        except (ValueError, ResolutionError, EngineError):  # corrupt entry: fetch it again
            path.unlink(missing_ok=True)
    url = (base_url or version.cdn_url) + LOCK_FILE
    try:
        body = _http.get(url).body
    except HttpError as err:
        raise EngineError(
            f"could not download the Pyodide {version.version} lock ({err}); it is cached after "
            "the first successful download"
        ) from None
    lock = _checked_lock(parse_pyodide_lock(body), version)
    _write_atomic(path, body)
    return lock


def _checked_lock(lock: PyodideLock, version: PyodideVersion) -> PyodideLock:
    if lock.abi != version.abi:
        raise EngineError(
            f"Pyodide {version.version}'s lock has ABI {lock.abi}, but pyodidarian expects "
            f"{version.abi}; pick a tested version"
        )
    return lock


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def runtime_complete(version: PyodideVersion) -> bool:
    """True when the cached runtime has its marker and every file still matches it."""
    directory = _paths.runtime_dir(version.version)
    marker = directory / MARKER
    if not marker.is_file():
        return False
    try:
        recorded = json.loads(marker.read_text(encoding="utf-8"))["files"]
    except (ValueError, KeyError):
        return False
    if not set(CORE_FILES) <= set(recorded):
        return False
    return all(
        (directory / name).is_file() and _sha256(directory / name) == digest
        for name, digest in recorded.items()
    )


def _check_integrity(path: Path, integrity: str) -> None:
    algo, _, expected = integrity.partition("-")
    if algo != "sha512":
        raise EngineError(f"unsupported npm integrity {integrity!r}")
    digest = hashlib.sha512()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    if base64.b64encode(digest.digest()).decode() != expected:
        raise EngineError("the Pyodide tarball failed its npm integrity check; try again")


def ensure_runtime(version: PyodideVersion, *, registry: str = NPM_REGISTRY) -> Path:
    """Download (once), verify and cache the runtime; return its directory.

    The directory holds :data:`CORE_FILES` (and :data:`OPTIONAL_FILES` when the release has
    them) plus the ``.complete`` marker.
    """
    directory = _paths.runtime_dir(version.version)
    if runtime_complete(version):
        return directory
    (directory / MARKER).unlink(missing_ok=True)
    try:
        meta = json.loads(_http.get(f"{registry.rstrip('/')}/pyodide/{version.version}").body)
        tarball, integrity = meta["dist"]["tarball"], meta["dist"]["integrity"]
    except HttpError as err:
        raise EngineError(f"could not look up Pyodide {version.version} on npm ({err})") from None
    except (ValueError, KeyError):
        raise EngineError(f"npm returned no tarball for Pyodide {version.version}") from None
    recorded: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="pyodidarian-runtime-") as tmp:
        archive = Path(tmp) / "pyodide.tgz"
        try:
            _http.download(tarball, archive)
        except HttpError as err:
            raise EngineError(f"could not download Pyodide {version.version} ({err})") from None
        _check_integrity(archive, integrity)
        with tarfile.open(archive, "r:gz") as tar:
            members = {m.name: m for m in tar.getmembers() if m.isfile()}
            for name in (*CORE_FILES, *OPTIONAL_FILES):
                member = members.get(f"package/{name}")
                if member is None:
                    if name in CORE_FILES:
                        raise EngineError(f"the Pyodide {version.version} tarball has no {name}")
                    continue
                fh = tar.extractfile(member)
                assert fh is not None
                data = fh.read()
                _write_atomic(directory / name, data)
                recorded[name] = hashlib.sha256(data).hexdigest()
    _checked_lock(parse_pyodide_lock((directory / LOCK_FILE).read_bytes()), version)
    marker = {"version": version.version, "source": tarball, "files": recorded}
    _write_atomic(directory / MARKER, json.dumps(marker, indent=2).encode())
    return directory
