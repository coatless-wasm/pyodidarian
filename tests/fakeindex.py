"""Build wheels in memory and serve them from a fake PEP 691 / PEP 503 index."""

from __future__ import annotations

import hashlib
import html
import io
import json
import zipfile
from dataclasses import dataclass, field

from packaging.utils import canonicalize_name


def build_wheel(
    name: str,
    version: str,
    *,
    tag: str = "py3-none-any",
    requires: tuple[str, ...] = (),
    extras: dict[str, tuple[str, ...]] | None = None,
    requires_python: str | None = None,
) -> tuple[str, bytes, bytes]:
    """Return (filename, wheel bytes, METADATA bytes)."""
    dist = canonicalize_name(name).replace("-", "_")
    filename = f"{dist}-{version}-{tag}.whl"
    lines = ["Metadata-Version: 2.1", f"Name: {name}", f"Version: {version}"]
    if requires_python:
        lines.append(f"Requires-Python: {requires_python}")
    lines += [f"Requires-Dist: {r}" for r in requires]
    for extra, reqs in (extras or {}).items():
        lines.append(f"Provides-Extra: {extra}")
        lines += [f'Requires-Dist: {r}; extra == "{extra}"' for r in reqs]
    metadata = ("\n".join(lines) + "\n").encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{dist}/__init__.py", "")
        zf.writestr(f"{dist}-{version}.dist-info/METADATA", metadata)
        zf.writestr(
            f"{dist}-{version}.dist-info/WHEEL",
            f"Wheel-Version: 1.0\nGenerator: fake\nRoot-Is-Purelib: true\nTag: {tag}\n",
        )
    return filename, buf.getvalue(), metadata


@dataclass
class _File:
    filename: str
    data: bytes
    metadata: bytes | None
    requires_python: str | None
    yanked: str | bool
    pep658: bool


@dataclass
class FakeIndex:
    server: object  # tests.conftest.FixtureServer
    prefix: str = "/simple"
    html: bool = False
    relative_urls: bool = False
    projects: dict[str, list[_File]] = field(default_factory=dict)

    @property
    def url(self) -> str:
        return self.server.url + self.prefix + "/"

    def add(
        self,
        name: str,
        version: str,
        *,
        tag: str = "py3-none-any",
        requires: tuple[str, ...] = (),
        extras: dict[str, tuple[str, ...]] | None = None,
        requires_python: str | None = None,
        yanked: str | bool = False,
        pep658: bool = True,
    ) -> str:
        filename, data, metadata = build_wheel(
            name,
            version,
            tag=tag,
            requires=requires,
            extras=extras,
            requires_python=requires_python,
        )
        self._add_file(name, _File(filename, data, metadata, requires_python, yanked, pep658))
        return filename

    def add_sdist(self, name: str, version: str) -> str:
        filename = f"{canonicalize_name(name).replace('-', '_')}-{version}.tar.gz"
        self._add_file(name, _File(filename, b"sdist", None, None, False, False))
        return filename

    def _add_file(self, name: str, f: _File) -> None:
        key = canonicalize_name(name)
        self.projects.setdefault(key, []).append(f)
        self.server.route(f"{self.prefix}-files/{f.filename}", f.data)
        if f.metadata is not None and f.pep658:
            self.server.route(f"{self.prefix}-files/{f.filename}.metadata", f.metadata)
        self._publish(key)

    def sha256(self, filename: str) -> str:
        for files in self.projects.values():
            for f in files:
                if f.filename == filename:
                    return hashlib.sha256(f.data).hexdigest()
        raise KeyError(filename)

    def _file_url(self, f: _File) -> str:
        if self.relative_urls:
            return f"../../{self.prefix.strip('/')}-files/{f.filename}"
        return f"{self.server.url}{self.prefix}-files/{f.filename}"

    def _publish(self, key: str) -> None:
        files = self.projects[key]
        if self.html:
            anchors = []
            for f in files:
                attrs = [f'href="{self._file_url(f)}#sha256={hashlib.sha256(f.data).hexdigest()}"']
                if f.requires_python:
                    attrs.append(f'data-requires-python="{html.escape(f.requires_python)}"')
                if f.yanked:
                    reason = f.yanked if isinstance(f.yanked, str) else ""
                    attrs.append(f'data-yanked="{html.escape(reason)}"')
                if f.metadata is not None and f.pep658:
                    digest = hashlib.sha256(f.metadata).hexdigest()
                    attrs.append(f'data-core-metadata="sha256={digest}"')
                anchors.append(f"<a {' '.join(attrs)}>{f.filename}</a><br/>")
            body = "<!DOCTYPE html><html><body>" + "".join(anchors) + "</body></html>"
            self.server.route(
                f"{self.prefix}/{key}/", body, headers={"Content-Type": "text/html; charset=utf-8"}
            )
            return
        page = {
            "meta": {"api-version": "1.1"},
            "name": key,
            "files": [
                {
                    "filename": f.filename,
                    "url": self._file_url(f),
                    "hashes": {"sha256": hashlib.sha256(f.data).hexdigest()},
                    "requires-python": f.requires_python,
                    "yanked": f.yanked,
                    "core-metadata": (
                        {"sha256": hashlib.sha256(f.metadata).hexdigest()}
                        if f.metadata is not None and f.pep658
                        else False
                    ),
                    "size": len(f.data),
                }
                for f in files
            ],
            "versions": sorted({f.filename.split("-")[1] for f in files}),
        }
        self.server.route(
            f"{self.prefix}/{key}/",
            json.dumps(page),
            headers={"Content-Type": "application/vnd.pypi.simple.v1+json"},
        )
