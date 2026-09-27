"""``reading_room()``: preview a site on this computer, optionally rebuilding it as you edit.

The server binds 127.0.0.1 only. Every response is cross-origin isolated (COOP, COEP and
CORP ``same-origin``, except the vendored plotly.js, which exlibris's sandboxed figure frame
loads from an opaque origin and so gets ``cross-origin``), never cached (``no-store``), and
typed from a fixed table, so ``.mjs`` and ``.wasm``
are served correctly on every platform (Windows can map ``.js`` to ``text/plain`` in its
registry). A request path is decoded and must resolve inside the site, symlinks included;
there are no directory listings.

With ``watch=True`` the collection is polled once a second. A change to the included files
refreshes ``vfs-files/`` and the page in place; any other change (the config, the lock, the
brand, a local package) runs a full ``bind()``. The page polls
``/__reading_room__/build-id`` and reloads after a successful rebuild; that script is added
to the site's HTML pages by the server and never written to disk (the included files under
``vfs-files/`` are served byte for byte). A failed rebuild is reported and the last good
build keeps being served until the next change.
"""

from __future__ import annotations

import importlib
import io
import os
import sys
import threading
import urllib.parse
import webbrowser
from dataclasses import dataclass, field
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from pyodidarian import _output, _ui, headers, viewer
from pyodidarian import brand as branding
from pyodidarian.bind import Built, build_site, refresh_files
from pyodidarian.collection import PathLike, require_root
from pyodidarian.config import CONFIG_NAME, LOCK_NAME, Config, emit_warnings, load_config
from pyodidarian.errors import ConfigError, PyodidarianError
from pyodidarian.files import select_files

HOST = "127.0.0.1"
WATCH_PATH = "/__reading_room__/build-id"
WATCH_INTERVAL = 1.0
ISOLATION = {
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Embedder-Policy": "require-corp",
    "Cross-Origin-Resource-Policy": "same-origin",
}
MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".map": "application/json",
    ".wasm": "application/wasm",
    ".whl": "application/zip",
    ".zip": "application/zip",
    ".tar": "application/x-tar",
    ".data": "application/octet-stream",
    ".toml": "application/toml",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".py": "text/x-python; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
}
RELOAD_SCRIPT = (
    "<script>(function () { var id = null; function poll() {"
    ' fetch("' + WATCH_PATH + '", { cache: "no-store" })'
    ".then(function (r) { return r.text(); }).then(function (t) {"
    " if (id === null) { id = t; } else if (t !== id) { location.reload(); return; }"
    " setTimeout(poll, 1000); }).catch(function () { setTimeout(poll, 1000); }); }"
    " poll(); })();</script>"
)
_EXCLUDED_DIRS = {".git", "__pycache__", "build", "dist", ".venv", "node_modules"}


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second server bind a port that is in use.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, address: tuple[str, int], site: Path, *, watch: bool) -> None:
        self.site = site
        self.watch = watch
        self.build_id = 0
        self.serving = False
        super().__init__(address, _Handler)

    def serve_forever(self, poll_interval: float = 0.5) -> None:
        self.serving = True
        super().serve_forever(poll_interval)

    def stop(self) -> None:
        # shutdown() waits for serve_forever() to finish, so only call it once it has started.
        if self.serving:
            self.shutdown()
        self.server_close()


class _Handler(SimpleHTTPRequestHandler):
    server: _Server

    def __init__(self, request: Any, client_address: Any, server: _Server) -> None:
        super().__init__(request, client_address, server, directory=str(server.site))

    def log_message(self, format: str, *args: Any) -> None:
        _ui.detail(f"{self.address_string()} {format % args}")

    def end_headers(self) -> None:
        rel = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path).lstrip("/")
        for name, value in ISOLATION.items():
            if name == "Cross-Origin-Resource-Policy" and headers.is_figure_script(rel):
                value = "cross-origin"  # loaded by a sandboxed figure frame (headers.py)
            self.send_header(name, value)
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _send(self, body: bytes, content_type: str) -> io.BytesIO:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        return io.BytesIO(body)

    def send_head(self):
        url_path = urllib.parse.urlsplit(self.path).path
        if url_path == WATCH_PATH and self.server.watch:
            return self._send(str(self.server.build_id).encode(), "text/plain; charset=utf-8")
        root = self.server.site.resolve()
        try:
            real = Path(self.translate_path(self.path)).resolve()
        except (OSError, ValueError):
            self.send_error(404)
            return None
        if not real.is_relative_to(root):
            self.send_error(404)
            return None
        if real.is_dir():
            if not url_path.endswith("/"):
                self.send_response(301)
                self.send_header("Location", url_path + "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
            real = real / "index.html"
            if not real.is_file():
                self.send_error(404, "No directory listing")
                return None
        if not real.is_file():
            self.send_error(404)
            return None
        content_type = MIME_TYPES.get(real.suffix.lower(), "application/octet-stream")
        if self.server.watch and _is_page(real, root):
            body = real.read_bytes()
            at = body.rfind(b"</body>")
            script = RELOAD_SCRIPT.encode("ascii")
            body = body[:at] + script + body[at:] if at >= 0 else body + script
            return self._send(body, content_type)
        fh = real.open("rb")
        size = os.fstat(fh.fileno()).st_size
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.end_headers()
        return fh


def _is_page(real: Path, root: Path) -> bool:
    """An HTML page of the site, where watch mode adds the reload script.

    The included files under ``vfs-files/`` are data the page loads into Pyodide: they are
    served byte for byte, as the deployed site serves them.
    """
    return real.suffix.lower() == ".html" and not real.is_relative_to(root / viewer.VFS_DIR)


# --------------------------------------------------------------------------- watching
def _stat(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _tree(directory: Path) -> dict[str, tuple[int, int] | None]:
    out: dict[str, tuple[int, int] | None] = {}
    for dirpath, dirnames, filenames in os.walk(directory):
        dirnames[:] = [
            d for d in dirnames if d not in _EXCLUDED_DIRS and not d.endswith(".egg-info")
        ]
        for name in filenames:
            path = Path(dirpath) / name
            out[path.as_posix()] = _stat(path)
    return out


@dataclass(frozen=True)
class _Snapshot:
    files: dict[str, tuple[int, int] | None]
    other: dict[str, Any]


def _snapshot(root: Path) -> _Snapshot:
    """The watched state: the included files, and everything whose change needs a full bind."""
    other: dict[str, Any] = {
        CONFIG_NAME: _stat(root / CONFIG_NAME),
        LOCK_NAME: _stat(root / LOCK_NAME),
    }
    files: dict[str, tuple[int, int] | None] = {}
    try:
        config = load_config(root)
    except ConfigError:
        return _Snapshot(files, other)
    try:
        files = {f.name: _stat(f.source) for f in select_files(config).files}
    except PyodidarianError:
        files = {"<unreadable>": None}
    extra = [config.packages.requirements_file, config.ui.custom_css]
    extra.append(config.brand if isinstance(config.brand, str) else "_brand.yml")
    for rel in extra:
        if rel:
            other[rel] = _stat(root / rel)
    og_image = config.ui.meta.og_image
    if og_image and not og_image.startswith(("http://", "https://")):
        other[og_image] = _stat(root / og_image)
    for path in _brand_files(config):
        other[path.as_posix()] = _stat(path)
    for spec in config.packages.local:
        other[spec] = _tree(root / spec)
    return _Snapshot(files, other)


def _brand_files(config: Config) -> list[Path]:
    """The files the brand names and ``bind`` copies into ``assets/``: its logos and the
    ``source: file`` font files. Empty when the brand cannot be read (the brand file itself
    is watched, and the rebuild reports the error)."""
    try:
        brand = branding.load_brand(config)
    except ConfigError:
        return []
    if brand is None:
        return []
    paths = [branding.logo_file(brand, size) for size in ("small", "medium", "large")]
    fonts = brand.get("typography", "fonts")
    for font in fonts if isinstance(fonts, list) else []:
        entries = font.get("files") if isinstance(font, dict) else None
        for entry in entries if isinstance(entries, list) else []:
            rel = entry if isinstance(entry, str) else (entry or {}).get("path")
            if isinstance(rel, str):
                paths.append(brand.base / rel)
    return [p for p in paths if p is not None]


class _Watcher:
    def __init__(self, config: Config, built: Built, server: _Server) -> None:
        self.root = config.root
        self.built = built
        self.server = server
        self.stop = threading.Event()
        self.snapshot = _snapshot(self.root)
        self.failed: _Snapshot | None = None
        self.thread = threading.Thread(target=self._run, name="pyodidarian-watch", daemon=True)

    def _run(self) -> None:
        while not self.stop.wait(WATCH_INTERVAL):
            self.poll()

    def poll(self) -> None:
        current = _snapshot(self.root)
        if current == self.snapshot or current == self.failed:
            return
        files_only = current.other == self.snapshot.other
        try:
            config = load_config(self.root)
            emit_warnings(config)
            if files_only:
                self.built = refresh_files(config, self.built)
            else:
                self.built = build_site(config)
        except (PyodidarianError, OSError) as err:
            _ui.failure(f"Rebuild failed: {err}")
            _ui.info("Still serving the last good build; fix it and save again")
            self.failed = current
            return
        self.snapshot = _snapshot(self.root)
        self.failed = None
        self.server.build_id += 1
        _ui.success("Rebuilt; the page reloads")


# --------------------------------------------------------------------------- rooms
@dataclass(frozen=True)
class ReadingRoom:
    """A running preview. ``close()`` stops it."""

    url: str
    port: int
    site: Path = field(repr=False)
    _server: _Server = field(repr=False, compare=False)
    _watcher: _Watcher | None = field(default=None, repr=False, compare=False)
    _state: dict[str, bool] = field(default_factory=lambda: {"closed": False}, repr=False)

    @property
    def closed(self) -> bool:
        return self._state["closed"]

    def close(self) -> None:
        if self._state["closed"]:
            return
        self._state["closed"] = True
        if self._watcher is not None:
            self._watcher.stop.set()
        self._server.stop()
        with _LOCK:
            if _ROOMS.get(self.site) is self:
                del _ROOMS[self.site]
        _ui.info(f"Closed the reading room at {self.url}")


_ROOMS: dict[Path, ReadingRoom] = {}
_LOCK = threading.Lock()


def _in_jupyter() -> bool:
    """True inside a Jupyter (IPython kernel) session."""
    ipython = sys.modules.get("IPython")
    if ipython is None:
        return False
    shell = ipython.get_ipython()
    return shell is not None and hasattr(shell, "kernel")


def _show_in_jupyter(url: str) -> None:
    display = importlib.import_module("IPython.display")  # IPython is not a dependency
    display.display(display.IFrame(url, width="100%", height=650))
    _ui.info(
        "Ctrl+C interrupt is not available in this preview: the notebook page is not "
        "cross-origin isolated. Reload the preview to stop a busy loop."
    )


def _site_for(path: PathLike) -> tuple[Path, Config | None]:
    candidate = Path(path).resolve()
    if _output.is_site(candidate):
        return candidate, None
    config = load_config(require_root(path))
    emit_warnings(config)
    return _output.output_path(config), config


def reading_room(
    path: PathLike = ".",
    port: int | None = None,
    watch: bool = False,
    block: bool = True,
    open_browser: bool = True,
) -> ReadingRoom:
    """Serve a collection's site (building it first when there is none) on 127.0.0.1.

    ``path`` may also be a built site or a mirror directory. ``port=None`` picks a free
    port. ``watch=True`` rebuilds as you edit and reloads the page. ``block=True`` serves
    until Ctrl+C; ``block=False`` serves from a background thread and returns at once. In
    Jupyter the preview is shown inline and never blocks. Starting a room for a site that
    already has one closes the old one.
    """
    site, config = _site_for(path)
    if watch and config is None:
        raise ConfigError(f"{site} is a built site; watch mode needs the collection that builds it")
    built: Built | None = None
    if config is not None and (watch or not _output.is_site(site)):
        # Not `index.html`: an output directory of the user's own must reach Task 2's guard.
        built = build_site(config)
    with _LOCK:
        previous = _ROOMS.get(site)
    if previous is not None:
        previous.close()
        _ui.info("A reading room for this site was already open; it was closed")
    try:
        server = _Server((HOST, port or 0), site, watch=watch)
    except OSError as err:
        if port:
            raise PyodidarianError(
                f"port {port} is already in use ({err.strerror}); pass port=None "
                "(on the command line, leave out --port) to use a free one"
            ) from None
        raise
    watcher = _Watcher(config, built, server) if watch and config and built else None
    room = ReadingRoom(
        url=f"http://{HOST}:{server.server_port}/",
        port=server.server_port,
        site=site,
        _server=server,
        _watcher=watcher,
    )
    with _LOCK:
        _ROOMS[site] = room
    if watcher is not None:
        watcher.thread.start()
    _ui.success(f"Serving {site} at {room.url}" + (" (watching for changes)" if watch else ""))
    jupyter = _in_jupyter()
    if jupyter:
        block = False
    if not block:
        threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True
        ).start()
    if jupyter:
        _show_in_jupyter(room.url)
    elif open_browser:
        webbrowser.open(room.url)
    if block:
        _ui.info("Press Ctrl+C to stop")
        try:
            server.serve_forever(poll_interval=0.25)
        except KeyboardInterrupt:
            pass
        finally:
            room.close()
    return room


def reading_room_close(room: ReadingRoom | None = None) -> None:
    """Close one reading room, or every open one when ``room`` is None."""
    if room is not None:
        room.close()
        return
    with _LOCK:
        rooms = list(_ROOMS.values())
    for r in rooms:
        r.close()
