from pathlib import Path

import pytest

from pyodidarian import collection, inventory
from pyodidarian.bind import bind
from pyodidarian.errors import ConfigError, ResolutionError
from pyodidarian.resolver.index import index_label
from tests.buildkit import make_project
from tests.sitekit import collection as make_collection


def test_rows_say_where_each_package_comes_from(tmp_path: Path, pypi, capsys) -> None:
    pypi.add("tabulate", "0.10.0")
    rows = inventory.check_inventory(["numpy", "tabulate", "nosuchpkg", "numpy>>2"], tmp_path)
    by = {r.requirement: r for r in rows}
    assert by["numpy"].status == "distribution" and by["numpy"].version == "2.4.6"
    assert by["numpy"].detail == "2.4.6 from the Pyodide distribution"
    assert by["tabulate"].status == "pypi"
    assert by["tabulate"].detail == f"0.10.0 from {index_label(pypi.url)}"
    assert by["nosuchpkg"].status == "unavailable" and "nosuchpkg" in by["nosuchpkg"].detail
    assert by["numpy>>2"].status == "unavailable"
    assert by["numpy>>2"].detail.startswith("not a valid requirement")
    err = capsys.readouterr().err
    assert "✓ numpy: 2.4.6 from the Pyodide distribution" in err
    assert "✗ nosuchpkg:" in err
    assert repr(by["numpy"]) == "InventoryRow('numpy': distribution 2.4.6)"


def test_dependencies_are_counted(tmp_path: Path, cached_lock) -> None:
    (row,) = inventory.check_inventory("pandas", tmp_path)
    assert row.detail == "3.0.2 from the Pyodide distribution, with 4 dependencies"


def test_no_network_means_unknown_with_one_warning(tmp_path: Path, cached_lock, capsys) -> None:
    rows = inventory.check_inventory(["tabulate", "humanize"], tmp_path)
    assert [r.status for r in rows] == ["unknown", "unknown"]
    err = capsys.readouterr().err
    assert err.count("could not be reached, so 2 package(s) are unknown") == 1


def test_no_lock_and_no_network_means_unknown(tmp_path: Path, capsys, monkeypatch) -> None:
    rows = inventory.check_inventory(["numpy"], tmp_path)
    assert rows[0].status == "unknown"
    assert "the packages could not be checked" in capsys.readouterr().err

    # A lock that downloads but does not parse (a proxy's page served with 200) is no lock
    # either: rows are unknown, and catalog() still finishes after writing the config.
    def malformed(version, **kwargs):
        raise ResolutionError("pyodide-lock.json is malformed (not valid JSON: x)")

    monkeypatch.setattr(inventory.engine, "load_lock", malformed)
    rows = inventory.check_inventory(["numpy"], tmp_path)
    assert rows[0].status == "unknown"
    assert "the packages could not be checked" in capsys.readouterr().err
    root = tmp_path / "proj"
    root.mkdir()
    (root / "app.py").write_text("import nosuchpkg\n", encoding="utf-8")
    collection.catalog(root)
    err = capsys.readouterr().err
    assert "the packages could not be checked" in err
    assert "cannot be installed in Pyodide" not in err


def test_the_collections_own_packages(tmp_path: Path, pypi) -> None:
    pypi.add("tabulate", "0.10.0")
    root = make_collection(
        tmp_path / "c",
        "project:\n  name: c\npackages:\n  requirements: [numpy]\n"
        "  requirements-file: requirements.txt\n  local: [./greeter, ./nothing]\n"
        "  github: [user/repo@v1]\n",
        {"requirements.txt": "tabulate\n", "nothing/README": "x"},
    )
    make_project(root / "greeter", "greeter", "0.1.0", requires=())
    rows = inventory.check_inventory(path=root)
    assert [(r.requirement, r.status) for r in rows] == [
        ("numpy", "distribution"),
        ("tabulate", "pypi"),
        ("./greeter", "local"),
        ("./nothing", "unavailable"),
        ("user/repo@v1", "github"),
    ]


def test_outside_a_collection_names_are_required(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="needs package names outside a collection"):
        inventory.check_inventory(path=tmp_path)


def test_catalog_warns_about_detected_packages_pyodide_cannot_install(
    tmp_path: Path, pypi, capsys
) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "app.py").write_text("import numpy\nimport nosuchpkg\n", encoding="utf-8")
    collection.catalog(root)
    err = capsys.readouterr().err
    assert "Detected 2 package(s)" in err
    assert "! nosuchpkg cannot be installed in Pyodide (" in err
    assert "`pyodidarian withdraw-package nosuchpkg` removes it" in err
    assert "numpy cannot" not in err


def test_diagnose_builds_git_versioned_local_packages_at_the_locked_version(
    tmp_path: Path, cached_lock
) -> None:
    # A local package versioned from git builds a new version at every commit; diagnose
    # builds it as the locked version, as bind does, so a fresh lock is not reported stale.
    root = tmp_path / "c"
    make_project(root / "mylib", "mylib", "0.1.0", requires=(), scm=True)
    make_collection(root, "project:\n  name: c\npackages:\n  local: [./mylib]\n", {"a.py": ""})
    bind(root)
    diagnosis = inventory.diagnose_collection(root)
    assert [p for p in diagnosis.problems if p.area == "lock"] == []
    assert diagnosis.ok
