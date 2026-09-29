import hashlib
import io
import json
import zipfile
from importlib import resources
from pathlib import Path

import pytest

from pyodidarian import _http, engine, licenses
from pyodidarian.resolver.pyodide_lock import parse_pyodide_lock
from pyodidarian.resolver.resolve import ClosureEntry

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).parent / "fixtures" / "pyodide-lock-314.0.7.json"
DATA = resources.files("pyodidarian") / "_data" / "licenses"
VERSION = engine.select_version("314.0.7")


def test_license_texts_are_the_upstream_files() -> None:
    # Downloaded from the tagged upstream sources; see the task that added them.
    expected = {
        "MPL-2.0.txt": "1f256ecad192880510e84ad60474eab7589218784b9a50bc7ceee34c2b91f1d5",
        "CPython-LICENSE.txt": "b0e25a78cffb43f4d92de8b61ccfa1f1f98ecbc22330b54b5251e7b6ba010231",
    }
    for name, digest in expected.items():
        assert hashlib.sha256((DATA / name).read_bytes()).hexdigest() == digest, name


def test_packaged_exception_matches_the_repo() -> None:
    assert (DATA / "EXCEPTION.md").read_text(encoding="utf-8") == (ROOT / "EXCEPTION.md").read_text(
        encoding="utf-8"
    )


def wheel(tmp_path: Path, meta: str) -> Path:
    path = tmp_path / "x-1.0-py3-none-any.whl"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("x/__init__.py", "")
        zf.writestr("x-1.0.dist-info/METADATA", "Metadata-Version: 2.4\nName: x\n" + meta)
    path.write_bytes(buf.getvalue())
    return path


@pytest.mark.parametrize(
    ("meta", "found"),
    [
        ("License-Expression: MIT OR Apache-2.0\n", "MIT OR Apache-2.0"),
        ("License: BSD-3-Clause\n", "BSD-3-Clause"),
        (
            "License: " + "long text " * 20 + "\n"
            "Classifier: License :: OSI Approved :: MIT License\n",
            "MIT License",
        ),
        ("Classifier: Programming Language :: Python\n", "not stated"),
    ],
)
def test_wheel_license(tmp_path: Path, meta: str, found: str) -> None:
    assert licenses.wheel_license(wheel(tmp_path, meta)) == found


def test_wheel_license_of_a_broken_file(tmp_path: Path) -> None:
    (tmp_path / "bad.whl").write_bytes(b"not a zip")
    assert licenses.wheel_license(tmp_path / "bad.whl") == "not stated"


def entry(**kw) -> ClosureEntry:
    base = {
        "name": "tabulate",
        "version": "0.10.0",
        "source": "pypi",
        "file_name": "tabulate-0.10.0-py3-none-any.whl",
        "url": "https://files/x.whl",
        "path": None,
        "sha256": "0" * 64,
        "depends": (),
    }
    return ClosureEntry(**{**base, **kw})


def test_package_sources() -> None:
    assert licenses.package_source(entry()) == "https://pypi.org/project/tabulate/0.10.0/"
    gh = entry(source="github", origin="user/mono/pkgs/a@main", commit="a" * 40, url=None)
    assert licenses.package_source(gh) == f"https://github.com/user/mono/tree/{'a' * 40}/pkgs/a"
    local = entry(source="local", origin="./greeter", url=None)
    assert licenses.package_source(local) == "built from ./greeter in this collection"
    # A package from one of packages.index-urls links that index, not a PyPI page that may
    # not exist or may belong to another project of the same name.
    corp = entry(index_url="https://corp.example/simple/")
    assert licenses.package_source(corp) == "https://corp.example/simple/tabulate/"
    pypi = entry(index_url="https://pypi.org/simple")  # PyPI, without the trailing slash
    assert licenses.package_source(pypi) == "https://pypi.org/project/tabulate/0.10.0/"


def test_distribution_packages_link_their_pyodide_recipe(tmp_path: Path) -> None:
    # PyPI has no page for Pyodide's own builds: a shared library such as libgeos ships as
    # a .zip with no metadata, and a -tests archive comes from its package's recipe.
    lock = parse_pyodide_lock(FIXTURE.read_bytes())
    tag = licenses.RECIPE_TAGS["314.0.7"]
    recipes = f"https://github.com/pyodide/pyodide-recipes/tree/{tag}/packages"

    def dist(name: str) -> ClosureEntry:
        found = lock.get(name)
        assert found is not None, name
        return entry(
            name=found.name,
            version=found.version,
            source="distribution",
            file_name=found.file_name,
        )

    def source(name: str, version: str = "314.0.7") -> str:
        return licenses.package_source(dist(name), lock=lock, pyodide_version=version)

    assert source("pillow") == f"{recipes}/Pillow"
    assert source("cartopy-tests") == f"{recipes}/Cartopy"
    assert source("numpy", "314.0.9") == (
        "https://pyodide.org/en/314.0.9/usage/packages-in-pyodide.html"
    )
    libgeos = dist("libgeos")
    archive = tmp_path / libgeos.file_name
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("lib/libgeos.so", b"\0")
    notice = licenses.PackageNotice(
        libgeos.name, libgeos.version, licenses.wheel_license(archive), source("libgeos"), True
    )
    row = f"| libgeos | {libgeos.version} | see the Pyodide recipe | {recipes}/libgeos |"
    assert row in licenses.packages_md([notice])


def test_every_tested_pyodide_has_a_recipe_tag() -> None:
    tested = {v.version for v in engine.tested_versions()}
    assert tested <= set(licenses.RECIPE_TAGS), tested - set(licenses.RECIPE_TAGS)


@pytest.mark.network
@pytest.mark.parametrize("version", sorted(licenses.RECIPE_TAGS))
def test_recipe_tags_match_each_release(version: str) -> None:
    # Run with `uv run pytest -m network tests/test_licenses.py` when adding a version.
    url = f"https://raw.githubusercontent.com/pyodide/pyodide/{version}/Makefile.envs"
    text = _http.get(url).body.decode("utf-8")
    tag = licenses.RECIPE_TAGS[version]
    assert f"pyodide-recipes/releases/download/{tag}\n" in text


def test_packages_md_separates_shipped_from_runtime() -> None:
    text = licenses.packages_md(
        [
            licenses.PackageNotice("numpy", "2.4.6", "BSD-3-Clause", "https://pypi.org/p", True),
            licenses.PackageNotice("tab|ulate", "0.10.0", "", "https://pypi.org/q", False),
        ]
    )
    assert "| numpy | 2.4.6 | BSD-3-Clause | https://pypi.org/p |" in text
    assert "| tab\\|ulate | 0.10.0 | https://pypi.org/q |" in text
    assert text.index("part of this site") < text.index("installed when the page opens")
    assert "installs no Python packages" in licenses.packages_md([])


def test_write_licenses_offline(tmp_path: Path) -> None:
    (tmp_path / "LICENSES").mkdir()
    (tmp_path / "LICENSES" / "OLD.md").write_text("x", encoding="utf-8")
    written = licenses.write_licenses(tmp_path, version=VERSION, offline=True, notices=[])
    names = [p.name for p in written]
    # The same names as webrarian's LICENSES/ (parent spec, 2026-09-25); no EXCEPTION.md.
    assert names == [
        "PACKAGES.md",
        "THIRD-PARTY-py.md",
        "exlibris.md",
        "index.html",
        "pyodidarian.md",
        "pyodide.md",
    ]
    d = tmp_path / "LICENSES"
    vendor = resources.files("pyodidarian") / "_vendor/exlibris"
    provenance = json.loads((vendor / "PROVENANCE.json").read_text("utf-8"))
    ex = (d / "exlibris.md").read_text(encoding="utf-8")
    assert f"https://github.com/coatless-wasm/exlibris/tree/{provenance['exlibrisCommit']}" in ex
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in ex
    # The runtime exception the bundle's banner cites as EXCEPTION.md, verbatim.
    assert (vendor / "EXCEPTION.md").read_text(encoding="utf-8").strip() in ex
    assert "calls `EXCEPTION.md`" in ex
    py = (d / "pyodide.md").read_text(encoding="utf-8")
    assert "https://github.com/pyodide/pyodide/tree/314.0.7" in py
    assert "https://github.com/python/cpython/tree/v3.14.2" in py
    assert "Mozilla Public License Version 2.0" in py and "PYTHON SOFTWARE FOUNDATION" in py
    assert "not covered by the GNU AGPL" in (d / "pyodidarian.md").read_text(encoding="utf-8")
    assert (d / "THIRD-PARTY-py.md").read_bytes() == (vendor / "THIRD-PARTY-py.md").read_bytes()
    index = (d / "index.html").read_text(encoding="utf-8")
    assert '<a href="PACKAGES.md">PACKAGES.md</a>' in index
    assert '<a href="pyodidarian.md">pyodidarian.md</a>' in index and "EXCEPTION.md" in index


def test_online_pyodide_notice_points_at_the_cdn(tmp_path: Path) -> None:
    licenses.write_licenses(tmp_path, version=VERSION, offline=False, notices=[])
    py = (tmp_path / "LICENSES" / "pyodide.md").read_text(encoding="utf-8")
    assert "https://cdn.jsdelivr.net/pyodide/v314.0.7/full/" in py
    assert "not part of this site's files" in py
    assert "Mozilla Public License Version 2.0" not in py
