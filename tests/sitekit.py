"""A tiny Pyodide runtime and distribution in the cache, so bind() and collection_mirror()
can vendor sites in unit tests without the network.

``MiniDistribution`` writes ``<cache>/runtime/314.0.8/`` (fake core files, a small
``pyodide-lock.json`` and a ``.complete`` marker that verifies) and puts every wheel in the
wheel cache under its sha256, where ``resolver.index.fetch_wheel`` finds it without a download.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from packaging.utils import canonicalize_name

from pyodidarian import engine

VERSION = "314.0.8"
INFO = {
    "abi_version": "2026_0",
    "arch": "wasm32",
    "platform": "emscripten_5_0_3",
    "python": "3.14.2",
}
PLATFORM_TAG = "cp314-cp314-pyemscripten_2026_0_wasm32"
_EPOCH = (1980, 1, 1, 0, 0, 0)


def make_wheel(
    name: str,
    version: str,
    *,
    tag: str = "py3-none-any",
    files: Mapping[str, bytes] | None = None,
    license: str | None = None,
    requires: tuple[str, ...] = (),
    extras: tuple[str, ...] = (),
) -> tuple[str, bytes]:
    """(file name, bytes) of a small wheel with fixed timestamps. ``extras`` are its
    ``Provides-Extra`` names; give their dependencies in ``requires`` with an
    ``extra == "…"`` marker."""
    dist = canonicalize_name(name).replace("-", "_")
    filename = f"{dist}-{version}-{tag}.whl"
    meta = ["Metadata-Version: 2.4", f"Name: {name}", f"Version: {version}"]
    if license:
        meta.append(f"License-Expression: {license}")
    meta += [f"Provides-Extra: {e}" for e in extras]
    meta += [f"Requires-Dist: {r}" for r in requires]
    members = {f"{dist}/__init__.py": f"__version__ = {version!r}\n".encode(), **(files or {})}
    members[f"{dist}-{version}.dist-info/METADATA"] = ("\n".join(meta) + "\n").encode()
    members[f"{dist}-{version}.dist-info/WHEEL"] = (
        f"Wheel-Version: 1.0\nGenerator: sitekit\nRoot-Is-Purelib: true\nTag: {tag}\n"
    ).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for path, data in members.items():
            zf.writestr(zipfile.ZipInfo(path, _EPOCH), data)
    return filename, buf.getvalue()


@dataclass
class MiniDistribution:
    cache: Path
    packages: dict[str, dict] = field(default_factory=dict)
    wheels: dict[str, bytes] = field(default_factory=dict)

    @property
    def runtime(self) -> Path:
        return self.cache / "runtime" / VERSION

    def add(
        self,
        name: str,
        version: str,
        *,
        depends: tuple[str, ...] = (),
        tag: str = "py3-none-any",
        files: Mapping[str, bytes] | None = None,
        license: str | None = "MIT",
        requires: tuple[str, ...] = (),
        extras: tuple[str, ...] = (),
    ) -> str:
        """Add a package; ``depends`` are written as given, like the real lock's
        (``pydantic_core``, not ``pydantic-core``)."""
        filename, data = make_wheel(
            name, version, tag=tag, files=files, license=license, requires=requires, extras=extras
        )
        key = str(canonicalize_name(name))
        self.packages[key] = {
            "name": name,
            "version": version,
            "file_name": filename,
            "install_dir": "site",
            "sha256": hashlib.sha256(data).hexdigest(),
            "package_type": "package",
            "imports": [canonicalize_name(name).replace("-", "_")],
            "depends": list(depends),
            "unvendored_tests": False,
        }
        self.wheels[filename] = data
        return filename

    def install(self) -> Path:
        """Write the runtime, its lock and marker, and the cached wheels."""
        self.runtime.mkdir(parents=True, exist_ok=True)
        lock = {"info": INFO, "packages": self.packages}
        (self.runtime / engine.LOCK_FILE).write_text(json.dumps(lock), encoding="utf-8")
        recorded = {}
        for name in engine.CORE_FILES:
            path = self.runtime / name
            if name != engine.LOCK_FILE:
                path.write_bytes(f"// fake {name}\n".encode())
            recorded[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        marker = {"version": VERSION, "source": "sitekit", "files": recorded}
        (self.runtime / engine.MARKER).write_text(json.dumps(marker), encoding="utf-8")
        for filename, data in self.wheels.items():
            dest = self.cache / "wheels" / hashlib.sha256(data).hexdigest() / filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        return self.runtime


def standard(cache: Path) -> MiniDistribution:
    """numpy, pandas and its dependencies, micropip, a plotly carrying plotly.min.js, and
    pydantic, whose lock entry names its dependency ``pydantic_core`` as the real lock does."""
    dist = MiniDistribution(cache)
    dist.add("numpy", "2.4.6", tag=PLATFORM_TAG, license="BSD-3-Clause")
    dist.add("six", "1.17.0")
    dist.add("pytz", "2026.1.post1")
    dist.add("python-dateutil", "2.9.0.post0", depends=("six",))
    dist.add("pandas", "3.0.2", depends=("numpy", "python-dateutil", "pytz"), tag=PLATFORM_TAG)
    dist.add("micropip", "0.11.1", license="MPL-2.0")
    dist.add(
        "plotly",
        "6.3.0",
        files={"plotly/package_data/plotly.min.js": b"/* plotly.js stand-in */\n"},
    )
    dist.add("pydantic_core", "2.41.5", tag=PLATFORM_TAG)
    dist.add("pydantic", "2.12.5", depends=("pydantic_core",))
    dist.install()
    return dist


def collection(root: Path, config: str, files: Mapping[str, str | bytes] | None = None) -> Path:
    """Write ``_pyodidarian.yml`` and ``files`` under ``root``; return the root."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "_pyodidarian.yml").write_text(config, encoding="utf-8")
    for rel, data in (files or {}).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            # \n on every platform: tests compare the bytes a site serves.
            path.write_text(data, encoding="utf-8", newline="\n")
    return root


def page_config(site: Path) -> dict:
    """The viewer config injected into ``site/index.html``."""
    text = (site / "index.html").read_text(encoding="utf-8")
    start = text.index("window.__VIEWER_CONFIG__=") + len("window.__VIEWER_CONFIG__=")
    return json.loads(text[start : text.index(";</script>", start)])
