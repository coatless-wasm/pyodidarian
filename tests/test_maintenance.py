from pathlib import Path

import pytest

from pyodidarian import maintenance
from pyodidarian.bind import bind
from pyodidarian.errors import EngineError, FilesError
from tests.sitekit import collection


def test_clean_shelves_removes_the_site_and_leftovers(tmp_path: Path, cached_lock) -> None:
    root = collection(tmp_path / "c", "project:\n  name: c\n")
    bind(root)
    (root / "_site.tmp-4242").mkdir()
    (root / "_site.tmp-4242-old").mkdir()
    removed = maintenance.clean_shelves(root)
    assert [p.name for p in removed] == ["_site", "_site.tmp-4242", "_site.tmp-4242-old"]
    assert not (root / "_site").exists()
    assert (root / "_pyodidarian.yml").is_file()
    assert cached_lock.is_file()  # the download cache is left alone
    assert maintenance.clean_shelves(root) == []


def test_clean_shelves_never_deletes_a_folder_of_your_own(tmp_path: Path) -> None:
    root = collection(
        tmp_path / "c", "project:\n  name: c\nbuild:\n  output-dir: docs\n", {"docs/a.md": "x"}
    )
    with pytest.raises(FilesError, match="was not written by pyodidarian"):
        maintenance.clean_shelves(root)
    assert (root / "docs/a.md").is_file()


def fill(cache: Path) -> None:
    for rel, size in {
        "runtime/314.0.2/pyodide.asm.wasm": 100,
        "runtime/314.0.7/pyodide.asm.wasm": 200,
        "wheels/ab/x.whl": 30,
        "index/pypi.org/tabulate.json": 4,
        "metadata/ab.metadata": 5,
    }.items():
        (cache / rel).parent.mkdir(parents=True, exist_ok=True)
        (cache / rel).write_bytes(b"x" * size)


def test_cache_info(_isolated_cache: Path) -> None:
    fill(_isolated_cache)
    info = maintenance.pyodide_cache_info()
    assert info.path == _isolated_cache
    assert info.runtimes == {"314.0.2": 100, "314.0.7": 200}
    assert (info.wheels, info.index, info.metadata, info.total) == (30, 4, 5, 339)
    assert "314.0.7 200 B" in repr(info)


def test_cache_info_of_an_empty_cache(_isolated_cache: Path) -> None:
    info = maintenance.pyodide_cache_info()
    assert info.total == 0 and info.runtimes == {}


def test_cache_clear_one_version_or_everything(_isolated_cache: Path) -> None:
    fill(_isolated_cache)
    assert maintenance.pyodide_cache_clear("v314.0.2") == 100
    assert not (_isolated_cache / "runtime/314.0.2").exists()
    assert (_isolated_cache / "runtime/314.0.7").exists()
    # A name that is not a version never reaches outside the cache, even in a list.
    beside = _isolated_cache.with_name(f"{_isolated_cache.name}-beside")
    beside.mkdir()
    for bad in ["", "../..", str(beside), ["314.0.7", "../.."]]:
        with pytest.raises(EngineError, match="is not a Pyodide version"):
            maintenance.pyodide_cache_clear(bad)
    assert beside.is_dir()
    assert (_isolated_cache / "runtime/314.0.7").exists()
    assert maintenance.pyodide_cache_clear() == 239
    assert maintenance.pyodide_cache_info().total == 0
