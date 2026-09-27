import os
import stat
import sys
from pathlib import Path

import pytest

from pyodidarian import _output
from pyodidarian.config import CONFIG_NAME, load_config
from pyodidarian.errors import FilesError


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "proj"
    r.mkdir()
    (r / CONFIG_NAME).write_text("project:\n  name: proj\n", encoding="utf-8")
    return r


def with_output(root: Path, value: str):
    (root / CONFIG_NAME).write_text(
        f"project:\n  name: proj\nbuild:\n  output-dir: '{value}'\n", encoding="utf-8"
    )
    return load_config(root)


def test_default_output_is_site_under_the_root(root: Path) -> None:
    assert _output.check_output_dir(load_config(root)) == (root / "_site").resolve()


@pytest.mark.parametrize("value", [".", "..", "../..", "sub/.."])
def test_refuses_the_root_and_its_parents(root: Path, value: str) -> None:
    with pytest.raises(FilesError, match="the collection itself or one of its parent"):
        _output.check_output_dir(with_output(root, value))


def test_refuses_a_directory_outside_the_collection(root: Path, tmp_path: Path) -> None:
    with pytest.raises(FilesError, match="outside the collection"):
        _output.check_output_dir(with_output(root, str(tmp_path / "elsewhere")))


def test_check_inside_root_leaves_the_contents_alone(root: Path) -> None:
    # deploy checks build.output-dir this way: a folder of your own passes here and is
    # refused by check_site_dir when bind runs.
    (root / "docs").mkdir()
    (root / "docs" / "guide.md").write_text("mine", encoding="utf-8")
    assert _output.check_inside_root(root / "docs", root) == (root / "docs").resolve()
    with pytest.raises(FilesError, match="outside the collection"):
        _output.check_inside_root(root / ".." / "elsewhere", root)
    with pytest.raises(FilesError, match="the collection itself"):
        _output.check_inside_root(root, root)


def test_refuses_a_folder_of_your_own(root: Path) -> None:
    # The GitHub Pages "docs/" habit: an existing folder with the user's files in it.
    (root / "docs").mkdir()
    (root / "docs" / "guide.md").write_text("mine", encoding="utf-8")
    with pytest.raises(FilesError, match="was not written by pyodidarian"):
        _output.check_output_dir(with_output(root, "docs"))
    assert (root / "docs" / "guide.md").read_text(encoding="utf-8") == "mine"


def test_refuses_a_nested_collection(root: Path) -> None:
    (root / "site").mkdir()
    (root / "site" / CONFIG_NAME).write_text("", encoding="utf-8")
    with pytest.raises(FilesError, match="it is a collection"):
        _output.check_output_dir(with_output(root, "site"))


def test_refuses_a_file(root: Path) -> None:
    (root / "_site").write_text("x", encoding="utf-8")
    with pytest.raises(FilesError, match="is not a directory"):
        _output.check_output_dir(load_config(root))


def test_accepts_empty_and_marked_directories(root: Path) -> None:
    (root / "_site").mkdir()
    assert _output.check_output_dir(load_config(root)) == (root / "_site").resolve()
    (root / "_site" / "index.html").write_text("old", encoding="utf-8")
    _output.write_marker(root / "_site")
    assert _output.check_output_dir(load_config(root)) == (root / "_site").resolve()


def test_staged_swaps_in_on_success(tmp_path: Path) -> None:
    target = tmp_path / "_site"
    target.mkdir()
    (target / "old.txt").write_text("old", encoding="utf-8")
    with _output.staged(target) as tmp:
        assert tmp.name == f"_site.tmp-{os.getpid()}"
        (tmp / "new.txt").write_text("new", encoding="utf-8")
        assert (target / "old.txt").exists()  # the live site is untouched while building
    assert sorted(p.name for p in target.iterdir()) == ["new.txt"]
    assert _output.leftover_builds(target) == []


@pytest.mark.parametrize("error", [RuntimeError("boom"), KeyboardInterrupt()])
def test_staged_keeps_the_previous_site_on_failure(tmp_path: Path, error) -> None:
    target = tmp_path / "_site"
    target.mkdir()
    (target / "index.html").write_text("previous", encoding="utf-8")
    with pytest.raises(type(error)), _output.staged(target) as tmp:
        (tmp / "index.html").write_text("half-built", encoding="utf-8")
        raise error
    assert (target / "index.html").read_text(encoding="utf-8") == "previous"
    assert _output.leftover_builds(target) == []


def busy_once(monkeypatch) -> list[str]:
    """Make the first rename fail as Windows does while a scanner holds a handle."""
    real = os.replace
    calls: list[str] = []

    def flaky(source, dest) -> None:
        calls.append(f"{Path(source).name} -> {Path(dest).name}")
        if len(calls) == 1:
            raise PermissionError(13, "The process cannot access the file", str(source))
        real(source, dest)

    monkeypatch.setattr(_output.os, "replace", flaky)
    monkeypatch.setattr(_output, "RENAME_BACKOFF", 0)
    return calls


def test_staged_retries_a_busy_rename(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(_output, "RENAME_ATTEMPTS", 5)  # the Windows setting, on every platform
    calls = busy_once(monkeypatch)
    target = tmp_path / "_site"
    target.mkdir()
    (target / "index.html").write_text("old", encoding="utf-8")
    with _output.staged(target) as tmp:
        (tmp / "index.html").write_text("new", encoding="utf-8")
    assert (target / "index.html").read_text(encoding="utf-8") == "new"
    pid = os.getpid()
    assert calls == [
        f"_site -> _site.tmp-{pid}-old",
        f"_site -> _site.tmp-{pid}-old",
        f"_site.tmp-{pid} -> _site",
    ]
    assert _output.leftover_builds(target) == []


def test_staged_gives_up_on_a_rename_that_stays_busy(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(_output, "RENAME_ATTEMPTS", 1)  # the setting everywhere but Windows
    busy_once(monkeypatch)
    target = tmp_path / "_site"
    target.mkdir()
    (target / "index.html").write_text("previous", encoding="utf-8")
    with pytest.raises(PermissionError), _output.staged(target) as tmp:
        (tmp / "index.html").write_text("new", encoding="utf-8")
    assert (target / "index.html").read_text(encoding="utf-8") == "previous"
    assert _output.leftover_builds(target) == []


# Root may rename inside a read-only directory, so the POSIX refusal below needs a plain user.
AS_ROOT = sys.platform != "win32" and os.geteuid() == 0


@pytest.fixture
def refuse_renames(monkeypatch):
    """Have the operating system itself refuse to rename a site, ``times`` times.

    The two tests above raise a ``PermissionError`` of their own. Here it comes from the real
    ``os.replace``. On Windows a file inside the site is held open, as an antivirus scanner or
    the search indexer holds one after files change, and Windows refuses to rename a directory
    with an open handle inside it (``ERROR_ACCESS_DENIED``, ``ERROR_SHARING_VIOLATION``, both
    ``EACCES`` in Python, so ``PermissionError``). Elsewhere the site's parent is made
    read-only, so the rename fails with ``EACCES``. The hold is lifted at the ``times``-th
    refusal, before the swap's cleanup runs, and again at teardown. Returns the renames tried.
    """
    releases = []

    def refuse(target: Path, *, times: int) -> list[str]:
        if sys.platform == "win32":
            handle = (target / "index.html").open(encoding="utf-8")
            release = handle.close
        else:
            mode = stat.S_IMODE(target.parent.stat().st_mode)
            target.parent.chmod(mode & ~0o222)

            def release() -> None:
                target.parent.chmod(mode)

        releases.append(release)
        real = os.replace
        renames: list[str] = []

        def watched(source, dest) -> None:
            rename = f"{Path(source).name} -> {Path(dest).name}"
            try:
                real(source, dest)
            except PermissionError:
                renames.append(f"{rename} (refused)")
                if renames.count(f"{rename} (refused)") == times:
                    release()
                raise
            renames.append(rename)

        monkeypatch.setattr(_output.os, "replace", watched)
        return renames

    yield refuse
    for release in releases:
        release()


@pytest.mark.skipif(AS_ROOT, reason="root may rename inside a read-only directory")
def test_staged_retries_a_rename_the_system_refuses(
    tmp_path: Path, monkeypatch, refuse_renames
) -> None:
    monkeypatch.setattr(_output, "RENAME_ATTEMPTS", 5)  # the Windows setting, on every platform
    target = tmp_path / "_site"
    target.mkdir()
    (target / "index.html").write_text("old", encoding="utf-8")
    with _output.staged(target) as tmp:
        (tmp / "index.html").write_text("new", encoding="utf-8")
        renames = refuse_renames(target, times=2)
    assert (target / "index.html").read_text(encoding="utf-8") == "new"
    pid = os.getpid()
    assert renames[:2] == [f"_site -> _site.tmp-{pid}-old (refused)"] * 2
    # A Windows scanner may refuse a rename of its own after the hold is lifted; the backoff
    # (real sleeps here) is there to wait it out, so only the successful renames are exact.
    assert [r for r in renames if not r.endswith("(refused)")] == [
        f"_site -> _site.tmp-{pid}-old",
        f"_site.tmp-{pid} -> _site",
    ]
    assert _output.leftover_builds(target) == []


@pytest.mark.skipif(AS_ROOT, reason="root may rename inside a read-only directory")
def test_a_rename_the_system_keeps_refusing_leaves_the_previous_site(
    tmp_path: Path, monkeypatch, refuse_renames
) -> None:
    # This platform's own setting: five attempts on Windows, one everywhere else.
    attempts = _output.RENAME_ATTEMPTS
    assert attempts == (5 if sys.platform == "win32" else 1)
    delays: list[float] = []
    monkeypatch.setattr(_output.time, "sleep", delays.append)
    target = tmp_path / "_site"
    target.mkdir()
    (target / "index.html").write_text("previous", encoding="utf-8")
    with pytest.raises(PermissionError), _output.staged(target) as tmp:
        (tmp / "index.html").write_text("new", encoding="utf-8")
        renames = refuse_renames(target, times=attempts)
    assert (target / "index.html").read_text(encoding="utf-8") == "previous"
    assert renames == [f"_site -> _site.tmp-{os.getpid()}-old (refused)"] * attempts
    assert delays == pytest.approx([0.1, 0.2, 0.4, 0.8][: attempts - 1])
    assert _output.leftover_builds(target) == []


def test_staged_creates_missing_parents(tmp_path: Path) -> None:
    target = tmp_path / "build" / "site"
    with _output.staged(target) as tmp:
        (tmp / "index.html").write_text("x", encoding="utf-8")
    assert (target / "index.html").is_file()


def test_repo_root_finds_the_nearest_git(tmp_path: Path) -> None:
    (tmp_path / "repo/.git").mkdir(parents=True)
    (tmp_path / "repo/sub/deeper").mkdir(parents=True)
    assert _output.repo_root(tmp_path / "repo/sub/deeper") == tmp_path / "repo"
    assert _output.repo_root(tmp_path / "repo") == tmp_path / "repo"
    (tmp_path / "repo/sub/.git").write_text("gitdir: ../.git/worktrees/sub\n", encoding="utf-8")
    assert _output.repo_root(tmp_path / "repo/sub/deeper") == tmp_path / "repo/sub"


def test_leftover_builds_lists_only_this_sites_temporaries(tmp_path: Path) -> None:
    (tmp_path / "_site.tmp-123").mkdir()
    (tmp_path / "_site.tmp-9-old").mkdir()
    (tmp_path / "_sitemap").mkdir()
    (tmp_path / "other.tmp-1").mkdir()
    assert [p.name for p in _output.leftover_builds(tmp_path / "_site")] == [
        "_site.tmp-123",
        "_site.tmp-9-old",
    ]
