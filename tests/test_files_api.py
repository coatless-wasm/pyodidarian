import os
from pathlib import Path

import pytest

from pyodidarian import files
from pyodidarian.config import CONFIG_NAME, load_config
from pyodidarian.errors import FilesError


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "proj"
    for rel in ("app.py", "lib/util.py", "data/a.csv", "data/b.json", "test_app.py"):
        (r / rel).parent.mkdir(parents=True, exist_ok=True)
        (r / rel).write_text("", encoding="utf-8")
    (r / CONFIG_NAME).write_text(
        "project:\n  name: proj\nfiles:\n  include: []\n  exclude: ['test_*.py']\n",
        encoding="utf-8",
    )
    return r


def test_acquire_files_directories_and_globs(root: Path) -> None:
    c = files.acquire_file(["app.py", "data", "lib/*.py"], path=root)
    assert c.files.include == ("app.py", "data/", "lib/*.py")
    assert load_config(root).files.include == ("app.py", "data/", "lib/*.py")


def test_acquire_accepts_a_single_string_and_dot_slash(root: Path) -> None:
    assert files.acquire_file("./app.py", path=root).files.include == ("app.py",)


def test_acquire_absolute_path_inside_root(root: Path) -> None:
    c = files.acquire_file(str(root / "data" / "a.csv"), path=root)
    assert c.files.include == ("data/a.csv",)


def test_acquire_rejects_missing_outside_and_empty_globs_without_writing(root: Path) -> None:
    before = (root / CONFIG_NAME).read_bytes()
    (root.parent / "elsewhere.py").write_text("", encoding="utf-8")
    with pytest.raises(FilesError) as info:
        files.acquire_file(["app.py", "nope.py", "../elsewhere.py", "*.R"], path=root)
    message = str(info.value)
    assert "nope.py does not exist in the collection" in message
    assert "../elsewhere.py resolves outside the collection" in message
    assert "*.R matches no files in the collection" in message
    assert message.endswith("nothing was changed")
    assert (root / CONFIG_NAME).read_bytes() == before


def test_acquire_rejects_the_output_directory_and_tooling(root: Path) -> None:
    (root / "_site").mkdir()
    (root / ".venv").mkdir()
    for bad in ("_site", ".venv", CONFIG_NAME):
        with pytest.raises(FilesError, match="always excluded"):
            files.acquire_file(bad, path=root)


def test_acquire_rejects_the_root_itself(root: Path) -> None:
    with pytest.raises(FilesError, match="acquire '\\*'"):
        files.acquire_file(".", path=root)


def test_acquire_warns_when_exclude_wins(root: Path, capsys) -> None:
    files.acquire_file("test_app.py", path=root)
    assert "test_app.py is also matched by files.exclude 'test_*.py'" in capsys.readouterr().err


def test_acquire_twice_is_a_no_op(root: Path, capsys) -> None:
    files.acquire_file("data/", path=root)
    before = (root / CONFIG_NAME).read_bytes()
    files.acquire_file("data", path=root)
    assert (root / CONFIG_NAME).read_bytes() == before
    assert "data/ is already included" in capsys.readouterr().err


def test_withdraw_removes_either_spelling(root: Path) -> None:
    files.acquire_file(["app.py", "data/"], path=root)
    c = files.withdraw_file(["data", "./app.py"], path=root)
    assert c.files.include == ()


def test_withdraw_explains_a_wider_pattern(root: Path, capsys) -> None:
    files.acquire_file("*.py", path=root)
    files.withdraw_file("app.py", path=root)
    err = capsys.readouterr().err
    assert "app.py is not in files.include; it is included by '*.py'" in err


def test_collection_files_lists_selected_names(root: Path) -> None:
    files.acquire_file(["*.py", "data/"], path=root)
    listing = files.collection_files(root)
    assert listing.files == ("app.py", "data/a.csv", "data/b.json", "lib/util.py")
    assert listing.exclude == ("test_*.py",)
    assert listing.mount_point == "/home/pyodide"
    assert "4 files" in repr(listing)


@pytest.mark.skipif(os.sep == "/", reason="backslash input only matters on Windows")
def test_windows_separators_are_normalised(root: Path) -> None:
    assert files.acquire_file("lib\\util.py", path=root).files.include == ("lib/util.py",)
