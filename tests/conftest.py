"""Shared fixtures.

* Every test gets its own empty cache (``PYODIDARIAN_CACHE_DIR``).
* Tests without the ``network`` or ``micropip`` marker cannot resolve any host except
  localhost: an accidental real download fails loudly instead of passing on a dev machine
  and failing in CI.
* ``http_server`` serves canned responses from 127.0.0.1 for the HTTP, index, engine and
  GitHub tests.
"""

from __future__ import annotations

import socket
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from pyodidarian import _http, _ui

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_real_getaddrinfo = socket.getaddrinfo


@pytest.fixture(autouse=True)
def _isolated_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> Path:
    cache = tmp_path_factory.mktemp("cache")
    monkeypatch.setenv("PYODIDARIAN_CACHE_DIR", str(cache))
    return cache


@pytest.fixture(autouse=True)
def _no_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.get_closest_marker("network") or request.node.get_closest_marker("micropip"):
        return

    def guarded(host, *args, **kwargs):
        if host is None or str(host) in _LOCAL_HOSTS:
            return _real_getaddrinfo(host, *args, **kwargs)
        raise socket.gaierror(socket.EAI_NONAME, f"network disabled in unit tests: {host}")

    monkeypatch.setattr(socket, "getaddrinfo", guarded)


@pytest.fixture(autouse=True)
def _no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_http, "_sleep", lambda seconds: None)


@pytest.fixture(autouse=True)
def _normal_verbosity() -> Iterator[None]:
    """``pyodidarian --quiet`` and ``--verbose`` set a module-level level; put it back."""
    yield
    _ui.set_verbosity("normal")


@dataclass
class Route:
    body: bytes = b""
    status: int = 200
    headers: dict[str, str] = field(default_factory=dict)
    fail_times: int = 0  # answer 503 this many times first
    etag: str | None = None
    ranges: bool = False
    truncate_first: int | None = None  # first answer sends only this many bytes then closes
    hits: int = 0


class FixtureServer:
    """A tiny HTTP server: ``route(path, ...)`` registers a canned response."""

    def __init__(self) -> None:
        self.routes: dict[str, Route] = {}
        self.requests: list[tuple[str, dict[str, str]]] = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # silence
                pass

            def do_GET(self) -> None:
                server.requests.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
                route = server.routes.get(self.path.split("?")[0])
                if route is None:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                route.hits += 1
                if route.hits <= route.fail_times:
                    self.send_response(503)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if route.etag and self.headers.get("If-None-Match") == route.etag:
                    self.send_response(304)
                    self.send_header("ETag", route.etag)
                    self.end_headers()
                    return
                body, status = route.body, route.status
                rng = self.headers.get("Range")
                extra = {}
                if route.ranges and rng and rng.startswith("bytes="):
                    start = int(rng[6:].split("-")[0])
                    if start >= len(body):
                        self.send_response(416)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    extra["Content-Range"] = f"bytes {start}-{len(body) - 1}/{len(body)}"
                    body, status = body[start:], 206
                self.send_response(status)
                for k, v in {**route.headers, **extra}.items():
                    self.send_header(k, v)
                if route.etag:
                    self.send_header("ETag", route.etag)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if route.truncate_first is not None and route.hits == route.fail_times + 1:
                    self.wfile.write(body[: route.truncate_first])
                    self.wfile.flush()
                    self.close_connection = True
                    return
                self.wfile.write(body)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        self._thread.start()

    @property
    def url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def route(self, path: str, body: bytes | str = b"", **kwargs) -> Route:
        data = body.encode() if isinstance(body, str) else body
        self.routes[path] = Route(body=data, **kwargs)
        return self.routes[path]

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


@pytest.fixture
def http_server() -> Iterator[FixtureServer]:
    server = FixtureServer()
    yield server
    server.close()


@pytest.fixture
def fake_index(http_server: FixtureServer):
    from tests.fakeindex import FakeIndex

    return FakeIndex(http_server)


FIXTURE_LOCK = Path(__file__).parent / "fixtures" / "pyodide-lock-314.0.7.json"


@pytest.fixture
def cached_lock(_isolated_cache: Path) -> Path:
    """Put the Pyodide 314.0.7 lock in the cache, as if it had been downloaded."""
    dest = _isolated_cache / "runtime" / "314.0.7" / "pyodide-lock.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(FIXTURE_LOCK.read_bytes())
    return dest


@pytest.fixture
def pypi(monkeypatch: pytest.MonkeyPatch, fake_index, cached_lock):
    """Make the fake index stand in for PyPI in the high-level API."""
    from pyodidarian import packages

    monkeypatch.setattr(packages, "PYPI", fake_index.url)
    return fake_index


@pytest.fixture
def mini_runtime(_isolated_cache: Path):
    """A fake Pyodide 314.0.7 runtime and a small distribution, installed in the cache."""
    from tests.sitekit import standard

    return standard(_isolated_cache)
