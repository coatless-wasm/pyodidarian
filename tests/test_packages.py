from pathlib import Path

import pytest

from pyodidarian import packages
from pyodidarian.config import CONFIG_NAME, load_config
from pyodidarian.errors import ConfigError, ResolutionError
from pyodidarian.resolver.index import index_label


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "proj"
    r.mkdir()
    (r / CONFIG_NAME).write_text("project:\n  name: proj\n", encoding="utf-8")
    return r


def test_requirement_inputs_merge_list_and_file(root: Path) -> None:
    (root / "requirements.txt").write_text("numpy\ntabulate>=0.9\n", encoding="utf-8")
    (root / CONFIG_NAME).write_text(
        "packages:\n  requirements: [Tabulate==0.9.0, seaborn]\n"
        "  requirements-file: requirements.txt\n",
        encoding="utf-8",
    )
    assert packages.requirement_inputs(load_config(root)) == [
        "Tabulate==0.9.0",
        "seaborn",
        "numpy",
    ]


def test_requirement_inputs_warn_when_the_list_overrides_the_file(root: Path, capsys) -> None:
    (root / "requirements.txt").write_text("numpy\ntabulate>=0.10\n", encoding="utf-8")
    (root / CONFIG_NAME).write_text(
        "packages:\n  requirements: [tabulate==0.9.0, numpy]\n"
        "  requirements-file: requirements.txt\n",
        encoding="utf-8",
    )
    config = load_config(root)
    assert packages.requirement_inputs(config) == ["tabulate==0.9.0", "numpy"]
    # numpy is spelled the same in both places, so only tabulate is reported.
    assert capsys.readouterr().err == (
        "! `tabulate>=0.10` in requirements.txt is overridden by packages.requirements "
        "`tabulate==0.9.0`\n"
    )
    packages.requirement_inputs(config, warn=False)
    assert capsys.readouterr().err == ""


def test_acquire_prebuilt_resolves_then_writes(root: Path, pypi, capsys) -> None:
    pypi.add("tabulate", "0.9.0")
    pypi.add("tabulate", "0.10.0")
    c = packages.acquire_package(["tabulate==0.9.0", "numpy"], path=root)
    assert c.packages.requirements == ("tabulate==0.9.0", "numpy")
    err = capsys.readouterr().err
    assert f"✓ Added tabulate==0.9.0 (0.9.0 from {index_label(pypi.url)})" in err
    assert "✓ Added numpy (2.4.6 from the Pyodide distribution)" in err


def test_acquire_replaces_the_same_name(root: Path, pypi) -> None:
    pypi.add("tabulate", "0.9.0")
    pypi.add("tabulate", "0.10.0")
    packages.acquire_package("tabulate==0.9.0", path=root)
    c = packages.acquire_package("Tabulate>=0.10", path=root)
    assert c.packages.requirements == ("Tabulate>=0.10",)


def test_acquire_unavailable_package_changes_nothing(root: Path, pypi) -> None:
    before = (root / CONFIG_NAME).read_bytes()
    with pytest.raises(
        ResolutionError,
        match="no index has a project named nosuchpkg.*_pyodidarian.yml was not changed",
    ):
        packages.acquire_package("nosuchpkg", path=root)
    assert (root / CONFIG_NAME).read_bytes() == before


def test_acquire_without_network_changes_nothing(root: Path, cached_lock) -> None:
    before = (root / CONFIG_NAME).read_bytes()
    with pytest.raises(ResolutionError, match="pypi.org.*was not changed"):
        packages.acquire_package("tabulate", path=root)
    assert (root / CONFIG_NAME).read_bytes() == before


def test_acquire_invalid_requirement(root: Path) -> None:
    with pytest.raises(ConfigError, match="'numpy>>2' is not a valid requirement"):
        packages.acquire_package("numpy>>2", path=root)


def test_acquire_local(root: Path, tmp_path: Path) -> None:
    (root / "mypkg").mkdir()
    (root / "mypkg" / "pyproject.toml").write_text("[project]\nname='mypkg'\n", encoding="utf-8")
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared" / "setup.py").write_text("", encoding="utf-8")
    c = packages.acquire_package(["mypkg", "../shared"], path=root, source="local")
    assert c.packages.local == ("./mypkg", "../shared")
    (root / "empty").mkdir()
    with pytest.raises(ConfigError) as info:
        packages.acquire_package(["empty", "missing"], path=root, source="local")
    assert "empty has no pyproject.toml or setup.py" in str(info.value)
    assert "missing is not a directory" in str(info.value)


def test_acquire_local_different_drive_raises_config_error(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (root / "mypkg").mkdir()
    (root / "mypkg" / "pyproject.toml").write_text("[project]\nname='mypkg'\n", encoding="utf-8")
    before = (root / CONFIG_NAME).read_bytes()

    def fake_relpath(path: object, start: object) -> str:
        raise ValueError("path is on mount 'D:', start on mount 'C:'")

    monkeypatch.setattr(packages.os.path, "relpath", fake_relpath)
    with pytest.raises(ConfigError, match="mypkg is on a different drive"):
        packages.acquire_package("mypkg", path=root, source="local")
    assert (root / CONFIG_NAME).read_bytes() == before


def test_acquire_github_replaces_the_ref(root: Path) -> None:
    packages.acquire_package("me/tool@v1", path=root, source="github")
    c = packages.acquire_package(["me/tool@v2", "me/mono/sub@main"], path=root, source="github")
    assert c.packages.github == ("me/tool@v2", "me/mono/sub@main")
    with pytest.raises(ConfigError, match="not a GitHub package spec"):
        packages.acquire_package("not a spec", path=root, source="github")


def test_acquire_rejects_an_unknown_source(root: Path) -> None:
    with pytest.raises(ConfigError, match="source must be prebuilt, local or github"):
        packages.acquire_package("x", path=root, source="conda")  # type: ignore[arg-type]


def test_withdraw_by_name_path_and_repo(root: Path, capsys) -> None:
    (root / "mypkg").mkdir()
    (root / "mypkg" / "setup.py").write_text("", encoding="utf-8")
    (root / "requirements.txt").write_text("pandas\ntabulate\n", encoding="utf-8")
    (root / CONFIG_NAME).write_text(
        "packages:\n  requirements: [tabulate==0.9.0, numpy]\n  local: [./mypkg]\n"
        "  github: [me/tool@v1]\n  requirements-file: requirements.txt\n",
        encoding="utf-8",
    )
    c = packages.withdraw_package(["TABULATE", "mypkg", "me/tool", "pandas", "ghost"], path=root)
    assert c.packages.requirements == ("numpy",)
    assert c.packages.local == ()
    assert c.packages.github == ()
    err = capsys.readouterr().err
    assert "pandas comes from requirements.txt; edit that file to remove it" in err
    assert "TABULATE also comes from requirements.txt" in err
    assert "ghost is not one of the collection's packages" in err


def test_collection_packages(root: Path) -> None:
    (root / "requirements.txt").write_text("pandas\n", encoding="utf-8")
    (root / CONFIG_NAME).write_text(
        "packages:\n  requirements: [numpy]\n  requirements-file: requirements.txt\n",
        encoding="utf-8",
    )
    listing = packages.collection_packages(root)
    assert listing.requirements == ("numpy",)
    assert listing.from_file == ("pandas",)
    assert repr(listing) == "CollectionPackages(requirements=['numpy'], from_file=['pandas'])"
