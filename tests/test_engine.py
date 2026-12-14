import base64
import hashlib
import io
import json
import tarfile
import tempfile
from pathlib import Path

import pytest

from pyodidarian import _paths, engine
from pyodidarian.errors import EngineError

FIXTURE_LOCK = (Path(__file__).parent / "fixtures" / "pyodide-lock-314.0.8.json").read_bytes()


def test_table_is_sorted_and_default_is_newest() -> None:
    versions = [v.version for v in engine.tested_versions()]
    assert versions == ["314.0.2", "314.0.7", "314.0.8"]
    d = engine.default_version()
    assert (d.version, d.python, d.abi, d.tested) == ("314.0.8", "3.14.2", "2026_0", True)
    assert d.minor_line == "314.0"
    assert d.python_short == "3.14"
    assert d.cdn_url == "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"


def test_select_version() -> None:
    assert engine.select_version(None) == engine.default_version()
    assert engine.select_version("314.0.2").version == "314.0.2"
    assert engine.select_version("v314.0.8").version == "314.0.8"


def test_untested_patch_on_a_tested_line_warns(capsys) -> None:
    v = engine.select_version("314.0.5")
    assert (v.version, v.python, v.abi, v.tested) == ("314.0.5", "3.14.2", "2026_0", False)
    assert (
        "Pyodide 314.0.5 is not in the tested list (314.0.2, 314.0.7, 314.0.8)"
        in capsys.readouterr().err
    )


def test_other_lines_are_errors() -> None:
    with pytest.raises(EngineError, match="0.26.0 is not supported; tested versions: 314.0.2"):
        engine.select_version("0.26.0")
    with pytest.raises(EngineError, match="is not a Pyodide version"):
        engine.select_version("latest")
    with pytest.raises(EngineError, match="is not a full Pyodide version"):
        engine.select_version("314.0")


def test_load_lock_downloads_once_then_uses_the_cache(http_server) -> None:
    http_server.route("/full/pyodide-lock.json", FIXTURE_LOCK)
    v = engine.select_version("314.0.8")
    lock = engine.load_lock(v, base_url=http_server.url + "/full/")
    assert lock.get("numpy").version == "2.4.6"
    assert (_paths.runtime_dir("314.0.8") / "pyodide-lock.json").read_bytes() == FIXTURE_LOCK
    engine.load_lock(v, base_url=http_server.url + "/full/")
    assert len(http_server.requests) == 1


def test_load_lock_offline_without_cache_explains() -> None:
    with pytest.raises(EngineError, match="could not download the Pyodide 314.0.8 lock"):
        engine.load_lock(engine.select_version("314.0.8"))


def test_load_lock_rejects_an_abi_mismatch(http_server) -> None:
    lock = json.loads(FIXTURE_LOCK)
    lock["info"]["abi_version"] = "2099_0"
    http_server.route("/full/pyodide-lock.json", json.dumps(lock))
    with pytest.raises(EngineError, match="has ABI 2099_0, but pyodidarian expects 2026_0"):
        engine.load_lock(engine.select_version("314.0.8"), base_url=http_server.url + "/full/")


def fake_tarball(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(f"package/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def serve_npm(http_server, tarball: bytes, *, integrity: str | None = None) -> None:
    sri = "sha512-" + base64.b64encode(hashlib.sha512(tarball).digest()).decode()
    meta = {"dist": {"tarball": http_server.url + "/pyodide.tgz", "integrity": integrity or sri}}
    http_server.route("/pyodide/314.0.8", json.dumps(meta))
    http_server.route("/pyodide.tgz", tarball)


CORE = {name: f"<{name}>".encode() for name in engine.CORE_FILES if name != "pyodide-lock.json"}


def test_ensure_runtime_verifies_extracts_and_marks(http_server) -> None:
    serve_npm(
        http_server,
        fake_tarball(
            {**CORE, "pyodide-lock.json": FIXTURE_LOCK, "pyodide.js.map": b"{}", "README.md": b"x"}
        ),
    )
    v = engine.select_version("314.0.8")
    directory = engine.ensure_runtime(v, registry=http_server.url)
    assert directory == _paths.runtime_dir("314.0.8")
    assert sorted(p.name for p in directory.iterdir()) == sorted(
        [*engine.CORE_FILES, "pyodide.js.map", ".complete"]
    )
    marker = json.loads((directory / ".complete").read_text())
    assert marker["files"]["pyodide.asm.wasm"] == hashlib.sha256(b"<pyodide.asm.wasm>").hexdigest()
    assert engine.runtime_complete(v)
    requests = len(http_server.requests)
    engine.ensure_runtime(v, registry=http_server.url)
    assert len(http_server.requests) == requests  # cached: no new requests


def test_ensure_runtime_redownloads_a_corrupted_file(http_server) -> None:
    serve_npm(http_server, fake_tarball({**CORE, "pyodide-lock.json": FIXTURE_LOCK}))
    v = engine.select_version("314.0.8")
    directory = engine.ensure_runtime(v, registry=http_server.url)
    (directory / "pyodide.asm.wasm").write_bytes(b"truncated")
    assert not engine.runtime_complete(v)
    engine.ensure_runtime(v, registry=http_server.url)
    assert (directory / "pyodide.asm.wasm").read_bytes() == b"<pyodide.asm.wasm>"


def test_ensure_runtime_rejects_a_bad_integrity(http_server) -> None:
    serve_npm(
        http_server,
        fake_tarball({**CORE, "pyodide-lock.json": FIXTURE_LOCK}),
        integrity="sha512-AAAA",
    )
    v = engine.select_version("314.0.8")
    with pytest.raises(EngineError, match="failed its npm integrity check"):
        engine.ensure_runtime(v, registry=http_server.url)
    assert not (_paths.runtime_dir("314.0.8") / ".complete").exists()


def test_ensure_runtime_requires_every_core_file(http_server) -> None:
    partial = {k: v for k, v in CORE.items() if k != "python_stdlib.zip"}
    serve_npm(http_server, fake_tarball({**partial, "pyodide-lock.json": FIXTURE_LOCK}))
    with pytest.raises(EngineError, match="has no python_stdlib.zip"):
        engine.ensure_runtime(engine.select_version("314.0.8"), registry=http_server.url)
    assert not (_paths.runtime_dir("314.0.8") / ".complete").exists()


def test_failed_runtime_download_leaves_no_temp_files(http_server, tmp_path, monkeypatch) -> None:
    scratch = tmp_path / "tmp"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    serve_npm(
        http_server,
        fake_tarball({**CORE, "pyodide-lock.json": FIXTURE_LOCK}),
        integrity="sha512-AAAA",
    )
    with pytest.raises(EngineError):
        engine.ensure_runtime(engine.select_version("314.0.8"), registry=http_server.url)
    assert list(scratch.iterdir()) == []


def test_a_corrupt_cached_lock_is_fetched_again(http_server) -> None:
    cached = _paths.runtime_dir("314.0.8") / "pyodide-lock.json"
    cached.parent.mkdir(parents=True)
    cached.write_text("{not json", encoding="utf-8")
    http_server.route("/full/pyodide-lock.json", FIXTURE_LOCK)
    lock = engine.load_lock(engine.select_version("314.0.8"), base_url=http_server.url + "/full/")
    assert lock.abi == "2026_0"
    assert cached.read_bytes() == FIXTURE_LOCK
