import sys
from pathlib import Path

import pytest

from pyodidarian import _paths


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("PYODIDARIAN_CACHE_DIR", "XDG_CACHE_HOME", "LOCALAPPDATA"):
        monkeypatch.delenv(var, raising=False)


def test_env_var_wins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PYODIDARIAN_CACHE_DIR", str(tmp_path / "c"))
    assert _paths.cache_dir() == tmp_path / "c"
    assert _paths.runtime_dir("314.0.8") == tmp_path / "c" / "runtime" / "314.0.8"
    assert _paths.wheels_dir() == tmp_path / "c" / "wheels"
    assert _paths.index_dir() == tmp_path / "c" / "index"
    assert _paths.metadata_dir() == tmp_path / "c" / "metadata"


def test_blank_env_var_is_ignored(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PYODIDARIAN_CACHE_DIR", "  ")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert _paths.cache_dir() == tmp_path / ".cache" / "pyodidarian"


def test_macos(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert _paths.cache_dir() == tmp_path / "Library" / "Caches" / "pyodidarian"


def test_linux_xdg(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert _paths.cache_dir() == tmp_path / "xdg" / "pyodidarian"


def test_linux_relative_xdg_is_ignored(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # The XDG spec says a relative value is invalid and must be ignored.
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CACHE_HOME", "relative/cache")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert _paths.cache_dir() == tmp_path / ".cache" / "pyodidarian"


def test_windows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert _paths.cache_dir() == tmp_path / "Local" / "pyodidarian" / "Cache"


def test_windows_without_localappdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert _paths.cache_dir() == tmp_path / "AppData" / "Local" / "pyodidarian" / "Cache"
