import io
import shutil
import tarfile
import tempfile
import zipfile
from pathlib import Path

import pytest

from pyodidarian import packages
from pyodidarian.config import CONFIG_NAME, load_config
from pyodidarian.errors import BuildError, ResolutionError
from pyodidarian.resolver.index import metadata_from_wheel
from tests.buildkit import make_project, tarball_of

SHA = "0123456789abcdef0123456789abcdef01234567"


def test_build_a_pure_wheel(tmp_path: Path) -> None:
    project = make_project(tmp_path / "purepkg")
    wheel = packages.build_local_wheel(project, tmp_path / "out", origin="./purepkg")
    assert wheel.file_name == "purepkg-0.3.0-py3-none-any.whl"
    assert wheel.path == tmp_path / "out" / wheel.file_name
    assert (wheel.name, wheel.version, wheel.source, wheel.origin) == (
        "purepkg",
        "0.3.0",
        "local",
        "./purepkg",
    )
    assert wheel.requires_dist == ("tabulate>=0.9", 'ujson; extra == "fast"')
    assert wheel.provides_extra == ("fast",)
    assert len(wheel.sha256) == 64


def test_build_with_pip_when_uv_is_missing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None)
    assert packages._installer() == "pip"
    wheel = packages.build_local_wheel(make_project(tmp_path / "p"), tmp_path / "out")
    assert wheel.version == "0.3.0"


def test_neither_uv_nor_pip_is_explained(monkeypatch) -> None:
    import importlib.util

    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a, **k: None)
    with pytest.raises(BuildError, match="needs uv .* or pip"):
        packages._installer()


def test_platform_wheels_are_refused(tmp_path: Path) -> None:
    project = make_project(tmp_path / "cpkg", "cpkg", "1.0", tag="cp311-cp311-linux_x86_64")
    with pytest.raises(BuildError, match="platform-specific wheel.*Emscripten toolchain"):
        packages.build_local_wheel(project, tmp_path / "out")


def test_backend_failure_shows_its_output(tmp_path: Path) -> None:
    project = make_project(tmp_path / "bad", fail="missing header foo.h")
    with pytest.raises(BuildError) as info:
        packages.build_local_wheel(project, tmp_path / "out", origin="./bad")
    assert str(info.value).startswith("could not build ./bad")
    assert "backend exploded: missing header foo.h" in str(info.value)


def test_not_a_project(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    with pytest.raises(BuildError, match="has no pyproject.toml or setup.py"):
        packages.build_local_wheel(tmp_path / "empty", tmp_path / "out")


def serve_repo(http_server, tmp_path: Path, *, subdir: str = "") -> None:
    """GitHub's shape: the API's tarball route redirects to a pre-signed codeload URL."""
    src = tmp_path / "upstream"
    make_project(src / subdir if subdir else src, "ghpkg", "2.0", requires=())
    http_server.route("/repos/me/tool/commits/v2", SHA)
    codeload = f"/codeload/me/tool/legacy.tar.gz/{SHA}"
    http_server.route(
        f"/repos/me/tool/tarball/{SHA}",
        status=302,
        headers={"Location": http_server.url + codeload},
    )
    http_server.route(codeload, tarball_of(src, f"me-tool-{SHA[:7]}"))


def test_fetch_github_source(http_server, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "t0ken")
    serve_repo(http_server, tmp_path, subdir="python")
    project, sha = packages.fetch_github_source(
        "me/tool/python@v2", tmp_path / "dl", api_base=http_server.url
    )
    assert sha == SHA
    assert (project / "pyproject.toml").is_file()
    assert project.name == "python"
    seen = {path: headers for path, headers in http_server.requests}
    assert list(seen) == [
        "/repos/me/tool/commits/v2",
        f"/repos/me/tool/tarball/{SHA}",
        f"/codeload/me/tool/legacy.tar.gz/{SHA}",
    ]
    assert seen["/repos/me/tool/commits/v2"]["accept"] == "application/vnd.github.sha"
    # The token goes to the API only, never to the pre-signed redirect target.
    assert seen["/repos/me/tool/commits/v2"]["authorization"] == "Bearer t0ken"
    assert seen[f"/repos/me/tool/tarball/{SHA}"]["authorization"] == "Bearer t0ken"
    assert "authorization" not in seen[f"/codeload/me/tool/legacy.tar.gz/{SHA}"]


def test_fetch_github_source_at_a_locked_commit(http_server, tmp_path: Path) -> None:
    serve_repo(http_server, tmp_path)
    project, sha = packages.fetch_github_source(
        "me/tool@v2", tmp_path / "dl", api_base=http_server.url, commit=SHA
    )
    assert sha == SHA
    assert (project / "pyproject.toml").is_file()
    # The ref is not looked up: the lock's commit is built even after upstream moves on.
    assert not any("/commits/" in path for path, _ in http_server.requests)


def test_a_locked_commit_that_is_gone_says_how_to_move_on(http_server, tmp_path: Path) -> None:
    with pytest.raises(BuildError, match="the locked commit 1111111 is no longer on GitHub"):
        packages.fetch_github_source(
            "me/tool@v2", tmp_path / "dl", api_base=http_server.url, commit="1" * 40
        )


def test_github_rate_limit_asks_for_a_token(http_server, tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    http_server.route(
        "/repos/me/tool/commits/v2", "", status=403, headers={"X-RateLimit-Remaining": "0"}
    )
    with pytest.raises(BuildError, match="rate limit is used up; set GITHUB_TOKEN"):
        packages.fetch_github_source("me/tool@v2", tmp_path / "dl", api_base=http_server.url)


def test_fetch_github_unknown_repo_mentions_the_token(http_server, tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with pytest.raises(BuildError, match="GitHub has no me/secret at v1 .*needs GITHUB_TOKEN"):
        packages.fetch_github_source("me/secret@v1", tmp_path, api_base=http_server.url)


def test_fetch_github_missing_subdir(http_server, tmp_path: Path) -> None:
    serve_repo(http_server, tmp_path)
    with pytest.raises(BuildError, match="has no directory nope"):
        packages.fetch_github_source("me/tool/nope@v2", tmp_path / "dl", api_base=http_server.url)


def test_archive_with_path_traversal_is_refused(http_server, tmp_path: Path) -> None:
    # Windows reads a backslash as a separator and `C:` as a drive, so those names are
    # refused on every platform too, as git for Windows refuses them on checkout.
    http_server.route("/repos/me/tool/commits/v2", SHA)
    names = [
        "tool/../../evil.txt",
        "/evil.txt",
        "tool\\..\\..\\evil.txt",
        "\\\\srv\\share\\evil.txt",
        "C:evil.txt",
        "tool/D:evil.txt",
    ]
    for i, member in enumerate(names):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            info = tarfile.TarInfo(member)
            info.size = 4
            tar.addfile(info, io.BytesIO(b"evil"))
        http_server.route(f"/repos/me/tool/tarball/{SHA}", buf.getvalue())
        with pytest.raises(BuildError, match="refusing to extract"):
            packages.fetch_github_source(
                "me/tool@v2", tmp_path / f"dl{i}", api_base=http_server.url
            )
    assert not list(tmp_path.rglob("*evil*"))


def test_build_package_wheels_builds_local_and_github(http_server, tmp_path, monkeypatch) -> None:
    serve_repo(http_server, tmp_path)
    monkeypatch.setattr(packages, "GITHUB_API", http_server.url)
    root = tmp_path / "proj"
    make_project(root / "mypkg", "mypkg", "0.1.0")
    (root / CONFIG_NAME).write_text(
        "packages:\n  local: [./mypkg]\n  github: [me/tool@v2]\n", encoding="utf-8"
    )
    wheels = packages.build_package_wheels(load_config(root), tmp_path / "wheels")
    assert [(w.name, w.source, w.origin, w.commit) for w in wheels] == [
        ("mypkg", "local", "./mypkg", None),
        ("ghpkg", "github", "me/tool@v2", SHA),
    ]
    assert all(w.path.is_file() for w in wheels)


def test_build_package_wheels_uses_the_given_commits(http_server, tmp_path, monkeypatch) -> None:
    serve_repo(http_server, tmp_path)
    old = "2" * 40
    http_server.route(f"/repos/me/tool/tarball/{old}", tarball_of(tmp_path / "upstream", "t"))
    monkeypatch.setattr(packages, "GITHUB_API", http_server.url)
    root = tmp_path / "proj"
    root.mkdir()
    (root / CONFIG_NAME).write_text("packages:\n  github: [me/tool@v2]\n", encoding="utf-8")
    wheels = packages.build_package_wheels(
        load_config(root), tmp_path / "wheels", commits={"me/tool@v2": old}
    )
    assert [(w.origin, w.commit) for w in wheels] == [("me/tool@v2", old)]
    assert not any("/commits/" in path for path, _ in http_server.requests)


def test_build_package_wheels_uses_the_locked_versions(tmp_path: Path) -> None:
    # setuptools-scm and hatch-vcs take the version from git, so each commit (the one that
    # commits the lock included) builds a new version; bind passes the locked one back.
    root = tmp_path / "proj"
    make_project(root / "mylib", "mylib", "0.1.0", scm=True)
    make_project(root / "fixed", "fixed", "1.0")
    (root / CONFIG_NAME).write_text("packages:\n  local: [./mylib, ./fixed]\n", encoding="utf-8")
    config = load_config(root)
    first = packages.build_package_wheels(config, tmp_path / "w1")
    assert [w.version for w in first] == ["0.1.0.dev1", "1.0"]
    assert packages.build_package_wheels(config, tmp_path / "w2")[0].version == "0.1.0.dev2"
    locked = {"./mylib": "0.1.0.dev1", "./fixed": "0.9"}
    pinned = packages.build_package_wheels(config, tmp_path / "w3", versions=locked)
    # A static version ignores the locked one, so a real version bump still shows.
    assert [w.version for w in pinned] == ["0.1.0.dev1", "1.0"]
    assert pinned[0].content_sha256 == first[0].content_sha256


def test_acquire_resolves_against_the_collections_local_packages(
    tmp_path: Path, pypi, capsys
) -> None:
    # The workaround for an example that needs an extra of the package itself (decision
    # package-template-detects-examples-only): no index has mylib, so acquire resolves
    # against the wheel built from ./mylib, as bind does.
    root = tmp_path / "proj"
    make_project(root / "mylib", "mylib", "0.1.0")  # extra fast -> ujson
    (root / CONFIG_NAME).write_text("packages:\n  local: [./mylib]\n", encoding="utf-8")
    pypi.add("tabulate", "0.10.0")
    packages.acquire_package("mylib[fast]", path=root)
    config = packages.acquire_package("tabulate", path=root)
    assert config.packages.requirements == ("mylib[fast]", "tabulate")
    assert "✓ Added mylib[fast] (0.1.0 from ./mylib)" in capsys.readouterr().err
    # A package that no longer builds fails the acquire like any resolution failure.
    make_project(root / "mylib", "mylib", "0.1.0", fail="missing header foo.h")
    before = (root / CONFIG_NAME).read_bytes()
    with pytest.raises(ResolutionError, match=r"(?s)could not build ./mylib.*was not changed"):
        packages.acquire_package("humanize", path=root)
    assert (root / CONFIG_NAME).read_bytes() == before


def test_two_packages_building_the_same_name(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    make_project(root / "a", "same", "1.0")
    make_project(root / "b", "same", "2.0")
    (root / CONFIG_NAME).write_text("packages:\n  local: [./a, ./b]\n", encoding="utf-8")
    with pytest.raises(BuildError, match="./a and ./b both build same"):
        packages.build_package_wheels(load_config(root), tmp_path / "wheels")


def test_builds_are_pinned_to_a_fixed_timestamp(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    wheel = packages.build_local_wheel(make_project(tmp_path / "p"), tmp_path / "out")
    metadata = metadata_from_wheel(wheel.path.read_bytes())
    assert b"Summary: built with SOURCE_DATE_EPOCH=315532800" in metadata


def test_rebuilds_keep_the_content_digest(tmp_path: Path) -> None:
    project = make_project(tmp_path / "purepkg")
    first = packages.build_local_wheel(project, tmp_path / "a")
    second = packages.build_local_wheel(project, tmp_path / "b")
    assert first.content_sha256 == second.content_sha256


def test_a_source_edit_keeps_the_metadata_digest(tmp_path: Path) -> None:
    # The lock refresh patches a local wheel's hashes in without resolving when only this
    # digest (the METADATA fields the resolver reads) is unchanged.
    project = make_project(tmp_path / "purepkg")
    first = packages.build_local_wheel(project, tmp_path / "a")
    make_project(tmp_path / "purepkg", module="VALUE = 2\n")
    edited = packages.build_local_wheel(project, tmp_path / "b")
    make_project(tmp_path / "purepkg", requires=("tabulate>=0.10",))
    new_deps = packages.build_local_wheel(project, tmp_path / "c")
    assert len(first.metadata_sha256) == 64
    assert edited.content_sha256 != first.content_sha256
    assert edited.metadata_sha256 == first.metadata_sha256
    assert new_deps.metadata_sha256 != first.metadata_sha256
    assert packages.metadata_digest(metadata_from_wheel(first.path.read_bytes())) == (
        first.metadata_sha256
    )


def test_content_digest_ignores_zip_timestamps() -> None:
    def zipped(date: tuple[int, int, int, int, int, int]) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(zipfile.ZipInfo("pkg/__init__.py", date_time=date), "x = 1\n")
        return buf.getvalue()

    early, late = zipped((1980, 1, 1, 0, 0, 0)), zipped((2026, 9, 23, 12, 0, 0))
    assert early != late
    assert packages.wheel_content_digest(early) == packages.wheel_content_digest(late)


def wheel_bytes(
    *,
    generator: str = "hatchling 1.26.3",
    metadata: str = "Metadata-Version: 2.3\nName: mypkg\nVersion: 0.1.0\n",
    requires: tuple[str, ...] = ("tabulate>=0.9", "rich; python_version >= '3.8'"),
    body: str = "x = 1\n",
    dist_info: str = "mypkg-0.1.0.dist-info",
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mypkg/__init__.py", body)
        lines = "".join(f"Requires-Dist: {r}\n" for r in requires)
        zf.writestr(f"{dist_info}/METADATA", metadata + lines)
        zf.writestr(
            f"{dist_info}/WHEEL",
            f"Wheel-Version: 1.0\nGenerator: {generator}\nRoot-Is-Purelib: true\n"
            "Tag: py3-none-any\n",
        )
        zf.writestr(f"{dist_info}/RECORD", f"mypkg/__init__.py,sha256={generator},{len(body)}\n")
    return buf.getvalue()


def test_content_digest_ignores_backend_metadata() -> None:
    # The same sources built by hatchling 1.26.3 and by 1.27.0 (which the isolated build
    # installs once it is released): a new Generator line, Metadata-Version 2.4 with license
    # fields, reordered and requoted Requires-Dist, a different RECORD.
    old = wheel_bytes()
    new = wheel_bytes(
        generator="hatchling 1.27.0",
        metadata=(
            "Metadata-Version: 2.4\nName: MyPkg\nVersion: 0.1.0\n"
            "License-Expression: MIT\nLicense-File: LICENSE\n"
        ),
        requires=('rich; python_version >= "3.8"', "tabulate >=0.9"),
        dist_info="MyPkg-0.1.0.dist-info",
    )
    assert old != new
    assert packages.wheel_content_digest(old) == packages.wheel_content_digest(new)
    # What the site runs, or what the resolver reads, still counts.
    assert packages.wheel_content_digest(wheel_bytes(body="x = 2\n")) != (
        packages.wheel_content_digest(old)
    )
    assert packages.wheel_content_digest(wheel_bytes(requires=("tabulate>=0.10",))) != (
        packages.wheel_content_digest(old)
    )
    newer = "Metadata-Version: 2.3\nName: mypkg\nVersion: 0.1.1\n"
    assert packages.wheel_content_digest(wheel_bytes(metadata=newer)) != (
        packages.wheel_content_digest(old)
    )


def test_content_digest_ignores_line_endings() -> None:
    # Git for Windows checks out with core.autocrlf=true, so a lock written there must stay
    # fresh for `bind --locked` on an ubuntu runner, which builds the same sources with LF.
    def wheel(source: bytes, *, license_text: bytes = b"MIT\n", icon: bytes = b"PNG\0\n") -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("greeter/__init__.py", source)
            zf.writestr("greeter/icon.png", icon)
            zf.writestr(
                "greeter-0.1.0.dist-info/METADATA",
                "Metadata-Version: 2.4\nName: greeter\nVersion: 0.1.0\n",
            )
            zf.writestr("greeter-0.1.0.dist-info/licenses/LICENSE", license_text)
        return buf.getvalue()

    lf = packages.wheel_content_digest(wheel(b"def greet():\n    return 'hi'\n"))
    crlf = wheel(b"def greet():\r\n    return 'hi'\r\n", license_text=b"MIT\r\n")
    assert packages.wheel_content_digest(crlf) == lf
    assert packages.wheel_content_digest(wheel(b"def greet():\n    return 'bye'\n")) != lf
    # A member with a NUL byte is binary, so its bytes count exactly as they are.
    binary = wheel(b"def greet():\n    return 'hi'\n", icon=b"PNG\0\r\n")
    assert packages.wheel_content_digest(binary) != lf


def test_failed_github_build_leaves_no_temp_files(http_server, tmp_path, monkeypatch) -> None:
    scratch = tmp_path / "tmp"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(packages, "GITHUB_API", http_server.url)
    http_server.route("/repos/me/tool/commits/v2", SHA)  # but no tarball: download fails
    root = tmp_path / "proj"
    root.mkdir()
    (root / CONFIG_NAME).write_text("packages:\n  github: [me/tool@v2]\n", encoding="utf-8")
    with pytest.raises(BuildError, match="could not download me/tool@v2"):
        packages.build_package_wheels(load_config(root), tmp_path / "wheels")
    assert list(scratch.iterdir()) == []
