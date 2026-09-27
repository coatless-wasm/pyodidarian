"""Package index client: PEP 691 JSON (PEP 503 HTML fallback) and PEP 658 metadata.

* Index pages are cached under ``<cache>/index/`` for 10 minutes, then revalidated with
  their ETag. When an index cannot be reached, a cached page of any age is used with a
  warning.
* An index that cannot be reached, or refuses the request (401, 403, 407, or 429 after the
  retries), is skipped with a warning when a later index has the project. 404 means "not
  here" and is silent.
* Metadata files are cached for good under ``<cache>/metadata/<wheel sha256>.metadata``.
* ``fetch_wheel`` keeps verified wheels under ``<cache>/wheels/<sha256>/<file>``.
* Relative file URLs are resolved against the page's final URL.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import threading
import time
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

from packaging.utils import canonicalize_name

from pyodidarian import _http, _paths
from pyodidarian.errors import HttpError, ResolutionError

PYPI = "https://pypi.org/simple/"
ACCEPT = (
    "application/vnd.pypi.simple.v1+json, "
    "application/vnd.pypi.simple.v1+html;q=0.2, text/html;q=0.01"
)
TTL = 600.0
# Statuses that say "not from here" rather than "no such project": authentication (401, 407)
# and a proxy or firewall refusing the host (403), and a rate limit that outlasted the
# retries (429). The next index is tried, as for an unreachable one.
BLOCKED = frozenset({401, 403, 407, 429})


@dataclass(frozen=True)
class IndexFile:
    filename: str
    url: str  # absolute
    sha256: str | None
    requires_python: str | None
    yanked: bool
    yanked_reason: str | None
    metadata: bool  # a PEP 658 ``<url>.metadata`` file exists
    metadata_sha256: str | None
    size: int | None


@dataclass(frozen=True)
class IndexPage:
    name: str  # canonical
    index_url: str  # the index that answered
    files: tuple[IndexFile, ...]
    versions: tuple[str, ...]


def index_label(index_url: str) -> str:
    """``'PyPI'`` for pypi.org, otherwise the index's host and path (``my.corp/simple``)."""
    if index_url.rstrip("/") == PYPI.rstrip("/"):
        return "PyPI"
    parts = urlsplit(index_url)
    return (parts.netloc + parts.path.rstrip("/")) or index_url


def project_url(index_url: str, name: str) -> str:
    return index_url.rstrip("/") + "/" + canonicalize_name(name) + "/"


# --------------------------------------------------------------------------- parsing
def _metadata_flag(value: Any) -> tuple[bool, str | None]:
    if isinstance(value, dict):
        return True, value.get("sha256")
    if isinstance(value, str):  # HTML: "true" or "sha256=<hex>"
        if value.startswith("sha256="):
            return True, value.removeprefix("sha256=")
        return value.lower() == "true", None
    return bool(value), None


def parse_json_page(body: bytes, *, base_url: str, name: str, index_url: str) -> IndexPage:
    data = json.loads(body)
    out: list[IndexFile] = []
    for f in data.get("files", []):
        yanked = f.get("yanked", False)
        has_meta, meta_sha = _metadata_flag(
            f.get("core-metadata", f.get("data-dist-info-metadata", False))
        )
        out.append(
            IndexFile(
                filename=f["filename"],
                url=urljoin(base_url, f["url"]),
                sha256=(f.get("hashes") or {}).get("sha256"),
                requires_python=f.get("requires-python"),
                yanked=bool(yanked),
                yanked_reason=yanked if isinstance(yanked, str) else None,
                metadata=has_meta,
                metadata_sha256=meta_sha,
                size=f.get("size"),
            )
        )
    return IndexPage(
        canonicalize_name(name), index_url, tuple(out), tuple(data.get("versions", ()))
    )


class _AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.anchors: list[tuple[dict[str, str | None], str]] = []
        self._current: dict[str, str | None] | None = None
        self._text = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self._current, self._text = dict(attrs), ""

    def handle_data(self, data: str) -> None:
        if self._current is not None:
            self._text += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._current is not None:
            self.anchors.append((self._current, self._text.strip()))
            self._current = None


def parse_html_page(body: bytes, *, base_url: str, name: str, index_url: str) -> IndexPage:
    parser = _AnchorParser()
    parser.feed(body.decode("utf-8", errors="replace"))
    out: list[IndexFile] = []
    for attrs, text in parser.anchors:
        href = attrs.get("href")
        if not href:
            continue
        url, _, fragment = urljoin(base_url, href).partition("#")
        sha = fragment.removeprefix("sha256=") if fragment.startswith("sha256=") else None
        filename = text or unquote(urlsplit(url).path.rsplit("/", 1)[-1])
        has_meta, meta_sha = _metadata_flag(
            attrs.get("data-core-metadata", attrs.get("data-dist-info-metadata"))
        )
        yanked = "data-yanked" in attrs
        out.append(
            IndexFile(
                filename=filename,
                url=url,
                sha256=sha,
                requires_python=attrs.get("data-requires-python"),
                yanked=yanked,
                yanked_reason=(attrs.get("data-yanked") or None) if yanked else None,
                metadata=has_meta,
                metadata_sha256=meta_sha,
                size=None,
            )
        )
    return IndexPage(canonicalize_name(name), index_url, tuple(out), ())


def metadata_from_wheel(data: bytes, filename: str = "wheel") -> bytes:
    """The ``*.dist-info/METADATA`` file inside a wheel."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [
            n for n in zf.namelist() if n.count("/") == 1 and n.endswith(".dist-info/METADATA")
        ]
        if not names:
            raise ResolutionError(f"{filename} has no .dist-info/METADATA")
        return zf.read(names[0])


# --------------------------------------------------------------------------- wheel cache
def fetch_wheel(url: str, filename: str, sha256: str | None) -> Path:
    """A verified local copy of a wheel from the wheel cache, downloading it if needed.

    With ``sha256`` the file lives at ``<cache>/wheels/<sha256>/<filename>``; without one it
    is downloaded to ``<cache>/wheels/unverified/<filename>`` every time.
    """
    if sha256:
        dest = _paths.wheels_dir() / sha256 / filename
        if dest.is_file():
            return dest
        _http.download(url, dest, sha256=sha256)
        return dest
    dest = _paths.wheels_dir() / "unverified" / filename
    _http.download(url, dest)
    return dest


def _why(err: HttpError) -> str:
    if err.status is None or err.status >= 500:
        return "could not be reached"
    return f"refused the request (HTTP {err.status})"


# --------------------------------------------------------------------------- client
class IndexClient:
    """Look projects up across ``index_urls`` in order; the first index that has the project
    answers. Safe to call from several threads."""

    def __init__(self, index_urls: Sequence[str] = (PYPI,), *, ttl: float = TTL) -> None:
        self.index_urls = tuple(index_urls) or (PYPI,)
        self.ttl = ttl
        self.warnings: list[str] = []
        self._memo: dict[str, IndexPage | None] = {}
        self._lock = threading.Lock()

    # ---- pages -----------------------------------------------------------------
    def _cache_path(self, url: str) -> Path:
        return _paths.index_dir() / (hashlib.sha256(url.encode()).hexdigest() + ".json")

    def _read_cache(self, url: str) -> dict[str, Any] | None:
        path = self._cache_path(url)
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _write_cache(self, url: str, entry: dict[str, Any]) -> None:
        path = self._cache_path(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.tmp-{os.getpid()}-{threading.get_ident()}")
        tmp.write_text(json.dumps(entry), encoding="utf-8")
        tmp.replace(path)

    def _page(self, index_url: str, name: str) -> IndexPage | None:
        url = project_url(index_url, name)
        cached = self._read_cache(url)
        now = time.time()
        if cached and now - cached["fetched"] < self.ttl:
            return self._from_cache(cached, name, index_url)
        headers = {"If-None-Match": cached["etag"]} if cached and cached.get("etag") else None
        try:
            resp = _http.get(url, accept=ACCEPT, headers=headers)
        except HttpError as err:
            if err.status == 404:
                self._write_cache(url, {"missing": True, "fetched": now})
                return None
            if cached:
                self.warnings.append(
                    f"{index_label(index_url)} {_why(err)}; using its cached page "
                    f"for {canonicalize_name(name)}"
                )
                return self._from_cache(cached, name, index_url)
            raise
        if resp.status == 304 and cached:
            cached["fetched"] = now
            self._write_cache(url, cached)
            return self._from_cache(cached, name, index_url)
        entry = {
            "fetched": now,
            "etag": resp.headers.get("etag"),
            "final_url": resp.url,
            "content_type": resp.headers.get("content-type", ""),
            "body": resp.body.decode("utf-8", errors="replace"),
        }
        self._write_cache(url, entry)
        return self._from_cache(entry, name, index_url)

    def _from_cache(self, entry: dict[str, Any], name: str, index_url: str) -> IndexPage | None:
        if entry.get("missing"):
            return None
        body = entry["body"].encode("utf-8")
        parse = parse_json_page if "json" in entry["content_type"] else parse_html_page
        return parse(body, base_url=entry["final_url"], name=name, index_url=index_url)

    def project(self, name: str) -> IndexPage | None:
        """The first index's page for ``name``, or None when no index has it."""
        key = canonicalize_name(name)
        with self._lock:
            if key in self._memo:
                return self._memo[key]
        page: IndexPage | None = None
        unreachable: list[tuple[str, HttpError]] = []
        for index_url in self.index_urls:
            try:
                page = self._page(index_url, key)
            except HttpError as err:
                if err.status is not None and err.status < 500 and err.status not in BLOCKED:
                    raise
                unreachable.append((index_url, err))  # try the next index before giving up
                continue
            if page is not None:
                break
        if unreachable and page is None:
            raise unreachable[0][1]
        if unreachable and page is not None:
            down = ", ".join(f"{index_label(url)} {_why(err)}" for url, err in unreachable)
            self.warnings.append(f"{down}; {key} came from {index_label(page.index_url)}")
        with self._lock:
            self._memo[key] = page
        return page

    # ---- metadata --------------------------------------------------------------
    def metadata(self, file: IndexFile) -> bytes:
        """The file's core metadata: PEP 658 when offered, else read from the wheel."""
        cache = _paths.metadata_dir() / f"{file.sha256}.metadata" if file.sha256 else None
        if cache and cache.is_file():
            return cache.read_bytes()
        data: bytes | None = None
        if file.metadata:
            try:
                data = _http.get(file.url + ".metadata").body
            except HttpError as err:
                if err.status != 404:
                    raise
            if (
                data is not None
                and file.metadata_sha256
                and hashlib.sha256(data).hexdigest() != file.metadata_sha256
            ):
                raise ResolutionError(f"{file.filename}.metadata failed its sha256 check")
        if data is None:
            data = metadata_from_wheel(
                fetch_wheel(file.url, file.filename, file.sha256).read_bytes(), file.filename
            )
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(data)
        return data
