import http.client
import os
import socket
import sys
import time
import types
from pathlib import Path

import pytest

from pyodidarian import _output, serve
from pyodidarian.errors import ConfigError, FilesError, PyodidarianError
from tests.sitekit import collection


@pytest.fixture(autouse=True)
def _close_rooms():
    yield
    serve.reading_room_close()


@pytest.fixture
def site(tmp_path: Path) -> Path:
    """A built site directory (the marker makes it one) with a mix of file types."""
    s = tmp_path / "site"
    for rel, data in {
        "index.html": b"<html><body>home</body></html>",
        "pyodide/314.0.7/pyodide.mjs": b"export {}",
        "pyodide/314.0.7/pyodide.asm.wasm": b"\0asm",
        "pyodide/314.0.7/x-1.0-py3-none-any.whl": b"PK",
        "pyodide/314.0.7/python_stdlib.zip": b"PK",
        "pyodide/314.0.7/pyodide-lock.json": b"{}",
        "a.data": b"d",
        "lock.toml": b"x = 1",
        "plotly.0123abcd.min.js": b"/* plotly */",
        "vfs-files/data/my data #1.csv": b"a,b\n",
        "sub/index.html": b"<html><body>sub</body></html>",
        "empty-dir/.keep": b"",
    }.items():
        (s / rel).parent.mkdir(parents=True, exist_ok=True)
        (s / rel).write_bytes(data)
    _output.write_marker(s)
    return s


def request(room, method: str, path: str) -> http.client.HTTPResponse:
    conn = http.client.HTTPConnection("127.0.0.1", room.port, timeout=10)
    conn.request(method, path)
    return conn.getresponse()


def test_serves_a_built_site_with_isolation_headers(site: Path) -> None:
    room = serve.reading_room(site, block=False, open_browser=False)
    assert room.url == f"http://127.0.0.1:{room.port}/"
    resp = request(room, "GET", "/")
    assert resp.status == 200 and resp.read() == b"<html><body>home</body></html>"
    assert resp.getheader("Cross-Origin-Opener-Policy") == "same-origin"
    assert resp.getheader("Cross-Origin-Embedder-Policy") == "require-corp"
    assert resp.getheader("Cross-Origin-Resource-Policy") == "same-origin"
    assert resp.getheader("Cache-Control") == "no-store"
    missing = request(room, "GET", "/nope.js")
    assert missing.status == 404
    assert missing.getheader("Cross-Origin-Embedder-Policy") == "require-corp"
    # A sandboxed figure frame has an opaque origin: plotly.js must be embeddable from it.
    plotly = request(room, "GET", "/plotly.0123abcd.min.js")
    assert plotly.status == 200
    assert plotly.getheader("Cross-Origin-Resource-Policy") == "cross-origin"


@pytest.mark.parametrize(
    ("path", "mime"),
    [
        ("/pyodide/314.0.7/pyodide.mjs", "text/javascript; charset=utf-8"),
        ("/pyodide/314.0.7/pyodide.asm.wasm", "application/wasm"),
        ("/pyodide/314.0.7/x-1.0-py3-none-any.whl", "application/zip"),
        ("/pyodide/314.0.7/python_stdlib.zip", "application/zip"),
        ("/pyodide/314.0.7/pyodide-lock.json", "application/json"),
        ("/a.data", "application/octet-stream"),
        ("/lock.toml", "application/toml"),
    ],
)
def test_mime_types(site: Path, path: str, mime: str) -> None:
    room = serve.reading_room(site, block=False, open_browser=False)
    resp = request(room, "GET", path)
    assert resp.status == 200 and resp.getheader("Content-Type") == mime


def test_head_sends_headers_only(site: Path) -> None:
    room = serve.reading_room(site, block=False, open_browser=False)
    resp = request(room, "HEAD", "/pyodide/314.0.7/pyodide.asm.wasm")
    assert resp.status == 200
    assert resp.getheader("Content-Length") == "4"
    assert resp.read() == b""


def test_percent_encoded_names_and_queries(site: Path) -> None:
    room = serve.reading_room(site, block=False, open_browser=False)
    assert request(room, "GET", "/vfs-files/data/my%20data%20%231.csv").read() == b"a,b\n"
    assert request(room, "GET", "/?code=abc&run=true").read() == b"<html><body>home</body></html>"


def test_no_directory_listing_and_a_slash_redirect(site: Path) -> None:
    room = serve.reading_room(site, block=False, open_browser=False)
    assert request(room, "GET", "/empty-dir/").status == 404
    moved = request(room, "GET", "/sub")
    assert moved.status == 301 and moved.getheader("Location") == "/sub/"
    assert request(room, "GET", "/sub/").read() == b"<html><body>sub</body></html>"


@pytest.mark.parametrize(
    "path", ["/../secret.txt", "/%2e%2e/secret.txt", "/sub/../../secret.txt", "/..%2fsecret.txt"]
)
def test_traversal_is_refused(site: Path, path: str) -> None:
    (site.parent / "secret.txt").write_text("secret", encoding="utf-8")
    room = serve.reading_room(site, block=False, open_browser=False)
    resp = request(room, "GET", path)
    assert resp.status == 404 and b"secret" not in resp.read()


@pytest.mark.skipif(sys.platform == "win32", reason="creating symlinks needs privileges on Windows")
def test_symlinks_out_of_the_site_are_refused(site: Path) -> None:
    (site.parent / "secret.txt").write_text("secret", encoding="utf-8")
    os.symlink(site.parent / "secret.txt", site / "link.txt")
    room = serve.reading_room(site, block=False, open_browser=False)
    assert request(room, "GET", "/link.txt").status == 404


def test_a_busy_port_suggests_port_none(site: Path) -> None:
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        with pytest.raises(PyodidarianError, match=f"port {port} is already in use.*port=None"):
            serve.reading_room(site, port=port, block=False, open_browser=False)


def test_a_second_room_on_the_same_site_closes_the_first(site: Path, capsys) -> None:
    first = serve.reading_room(site, block=False, open_browser=False)
    second = serve.reading_room(site, block=False, open_browser=False)
    assert first.closed and not second.closed
    assert "was already open; it was closed" in capsys.readouterr().err
    with pytest.raises(OSError):
        request(first, "GET", "/")


def test_reading_room_close_closes_all(site: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    (other / "index.html").write_text("x", encoding="utf-8")
    _output.write_marker(other)
    rooms = [serve.reading_room(p, block=False, open_browser=False) for p in (site, other)]
    serve.reading_room_close()
    assert all(r.closed for r in rooms)


def test_block_serves_until_ctrl_c(site: Path, monkeypatch) -> None:
    def interrupted(self, poll_interval=0.5):
        raise KeyboardInterrupt

    monkeypatch.setattr(serve._Server, "serve_forever", interrupted)
    room = serve.reading_room(site, open_browser=False)
    assert room.closed


def test_opens_the_browser(site: Path, monkeypatch) -> None:
    opened = []
    monkeypatch.setattr(serve.webbrowser, "open", opened.append)
    room = serve.reading_room(site, block=False)
    assert opened == [room.url]


def test_jupyter_shows_an_iframe_and_never_blocks(site: Path, monkeypatch, capsys) -> None:
    shown = []
    display = types.ModuleType("IPython.display")
    display.IFrame = lambda url, width, height: ("iframe", url, width, height)
    display.display = shown.append
    ipython = types.ModuleType("IPython")
    ipython.get_ipython = lambda: types.SimpleNamespace(kernel=object())
    ipython.display = display
    monkeypatch.setitem(sys.modules, "IPython", ipython)
    monkeypatch.setitem(sys.modules, "IPython.display", display)
    room = serve.reading_room(site)  # block=True is ignored in Jupyter
    assert shown == [("iframe", room.url, "100%", 650)]
    assert "notebook page is not cross-origin isolated" in capsys.readouterr().err
    assert request(room, "GET", "/").status == 200


def test_a_collection_is_built_first(tmp_path: Path, cached_lock) -> None:
    root = collection(
        tmp_path / "c", "project:\n  name: c\nfiles:\n  include: ['*.py']\n", {"a.py": ""}
    )
    room = serve.reading_room(root, block=False, open_browser=False)
    assert (root / "_site/index.html").is_file()
    assert b"<title>c</title>" in request(room, "GET", "/").read()


def test_an_output_dir_pyodidarian_did_not_write_is_not_served(tmp_path: Path, cached_lock) -> None:
    # `docs/` already holds the user's own page (the GitHub Pages habit): no build marker, so
    # reading_room must build, and Task 2's guard must refuse, not serve the folder as the site.
    own = "<html><body>my own docs page</body></html>"
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nfiles:\n  include: ['*.py']\nbuild:\n  output-dir: docs\n",
        {"a.py": "", "docs/index.html": own},
    )
    with pytest.raises(FilesError, match="was not written by pyodidarian"):
        serve.reading_room(root, block=False, open_browser=False)
    assert (root / "docs/index.html").read_text(encoding="utf-8") == own
    assert not serve._ROOMS


def test_watch_needs_a_collection(site: Path) -> None:
    with pytest.raises(ConfigError, match="watch mode needs the collection"):
        serve.reading_room(site, watch=True, block=False, open_browser=False)


def wait_for(predicate, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def watched(tmp_path: Path, cached_lock, monkeypatch):
    monkeypatch.setattr(serve, "WATCH_INTERVAL", 0.05)
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nfiles:\n  include: ['*.py']\n",
        {"a.py": "print('one')\n"},
    )
    room = serve.reading_room(root, watch=True, block=False, open_browser=False)
    return root, room


def build_id(room) -> str:
    return request(room, "GET", serve.WATCH_PATH).read().decode()


def test_watch_injects_the_reload_script_only_when_serving(
    tmp_path: Path, cached_lock, monkeypatch
) -> None:
    # Only into the site's pages: an included .html file is data the page loads into Pyodide
    # and must arrive byte for byte, as the deployed site serves it (Review Focus 2).
    monkeypatch.setattr(serve, "WATCH_INTERVAL", 0.05)
    data = b"<html><body>caf\xe9</body></html>"  # Latin-1, not UTF-8
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nfiles:\n  include: ['*.py', '*.html']\n",
        {"a.py": "", "page.html": data},
    )
    room = serve.reading_room(root, watch=True, block=False, open_browser=False)
    page = request(room, "GET", "/").read().decode()
    assert serve.RELOAD_SCRIPT in page
    assert serve.RELOAD_SCRIPT not in (root / "_site/index.html").read_text(encoding="utf-8")
    assert request(room, "GET", "/vfs-files/page.html").read() == data
    assert build_id(room) == "0"


def test_a_file_edit_refreshes_the_files_in_place(watched, monkeypatch) -> None:
    root, room = watched
    calls = []
    real_build = serve.build_site
    monkeypatch.setattr(serve, "build_site", lambda *a, **k: calls.append(1) or real_build(*a, **k))
    time.sleep(0.05)
    (root / "a.py").write_text("print('two')\n", encoding="utf-8")
    (root / "b.py").write_text("print('new')\n", encoding="utf-8")
    assert wait_for(lambda: build_id(room) == "1")
    assert request(room, "GET", "/vfs-files/a.py").read() == b"print('two')\n"
    assert request(room, "GET", "/vfs-files/b.py").status == 200
    assert calls == []  # files only: no full bind


def test_a_config_edit_rebuilds_everything(watched) -> None:
    root, room = watched
    (root / "_pyodidarian.yml").write_text(
        "project:\n  name: renamed\nfiles:\n  include: ['*.py']\n", encoding="utf-8"
    )
    assert wait_for(lambda: build_id(room) == "1")
    assert b"<title>renamed</title>" in request(room, "GET", "/").read()


def test_a_logo_edit_rebuilds_everything(tmp_path: Path, cached_lock, monkeypatch) -> None:
    # The logo is copied into assets/brand/ by a full build; editing it must rebuild, or the
    # preview keeps serving the old copy.
    monkeypatch.setattr(serve, "WATCH_INTERVAL", 0.05)
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nfiles:\n  include: ['*.py']\n",
        {"a.py": "", "_brand.yml": "logo: logo.png\n", "logo.png": b"\x89PNG old"},
    )
    room = serve.reading_room(root, watch=True, block=False, open_browser=False)
    assert request(room, "GET", "/assets/brand/logo.png").read() == b"\x89PNG old"
    (root / "logo.png").write_bytes(b"\x89PNG the new logo")
    assert wait_for(lambda: build_id(room) == "1")
    assert request(room, "GET", "/assets/brand/logo.png").read() == b"\x89PNG the new logo"


def test_a_failed_file_refresh_keeps_the_last_good_files(
    tmp_path: Path, cached_lock, monkeypatch, capsys
) -> None:
    # A files-only change that fails half-way (an empty notebook, which converts before a.py)
    # must leave the served files as they were, not an emptied vfs-files/ (Task 10 stages it).
    monkeypatch.setattr(serve, "WATCH_INTERVAL", 0.05)
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nfiles:\n  include: ['*.py', '*.ipynb']\n",
        {"a.py": "print('one')\n"},
    )
    room = serve.reading_room(root, watch=True, block=False, open_browser=False)
    (root / "0.ipynb").write_text("", encoding="utf-8")
    assert wait_for(lambda: "Rebuild failed" in capsys.readouterr().err)
    assert build_id(room) == "0"
    assert request(room, "GET", "/vfs-files/a.py").read() == b"print('one')\n"


def test_a_failed_rebuild_keeps_serving_and_waits_for_the_next_change(watched, capsys) -> None:
    root, room = watched
    before = request(room, "GET", "/").read()
    (root / "_pyodidarian.yml").write_text(
        "project:\n  name: c\nfiles:\n  include: ['*.py']\nrepl:\n  auto-run: [gone.py]\n",
        encoding="utf-8",
    )
    assert wait_for(lambda: "Rebuild failed" in capsys.readouterr().err)
    time.sleep(0.3)  # several polls: no retry without a change
    assert build_id(room) == "0"
    assert request(room, "GET", "/").read() == before
    (root / "gone.py").write_text("print('back')\n", encoding="utf-8")
    assert wait_for(lambda: build_id(room) == "1")
