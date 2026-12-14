import json
import re
from importlib import resources
from pathlib import Path

import jsonschema
import pytest

from pyodidarian import _output, licenses
from pyodidarian.bind import bind
from pyodidarian.errors import BuildError, LockError
from pyodidarian.resolver.pyodide_lock import parse_pyodide_lock
from tests.buildkit import make_project
from tests.sitekit import collection, page_config

SCHEMA = json.loads(
    (resources.files("pyodidarian") / "_vendor/exlibris/viewer-config.schema.json").read_text(
        encoding="utf-8"
    )
)
OFFLINE = "project:\n  name: offsite\nfiles:\n  include: ['*.py']\nbuild:\n  offline: true\n"


def test_offline_site_carries_the_runtime_and_every_wheel(tmp_path: Path, mini_runtime) -> None:
    root = collection(
        tmp_path / "offsite",
        OFFLINE + "packages:\n  requirements: [pandas]\n",
        {"app.py": "import pandas\n"},
    )
    result = bind(root)
    site = root / "_site"
    engine = site / "pyodide/314.0.8"
    for name in ("pyodide.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"):
        assert (engine / name).is_file(), name
    lock = parse_pyodide_lock((engine / "pyodide-lock.json").read_bytes())
    # micropip is for the console (test_an_offline_site_carries_micropip_for_the_console).
    assert sorted(lock.packages) == [
        "micropip",
        "numpy",
        "pandas",
        "python-dateutil",
        "pytz",
        "six",
    ]
    for e in lock.packages.values():
        assert (engine / e.file_name).is_file(), e.file_name
    config = page_config(site)
    jsonschema.Draft202012Validator(SCHEMA).validate(config)
    assert config["engine-base-url"] == "./pyodide/314.0.8/"
    assert config["packages"] == {"install": ["pandas"]}  # the rest load through depends
    assert config["offline"] is True
    assert result.offline is True
    assert result.size_by_part["engine"] > 0 and result.size_by_part["packages"] > 0
    headers = (site / "_headers").read_text(encoding="utf-8")
    assert "/pyodide/314.0.8/pyodide-lock.json\n  Cache-Control: no-cache" in headers
    assert "/pyodide/314.0.8/*.whl\n  Cache-Control: public, max-age=31536000, immutable" in headers
    py = (site / "LICENSES/pyodide.md").read_text(encoding="utf-8")
    assert "Mozilla Public License Version 2.0" in py
    packages_md = (site / "LICENSES/PACKAGES.md").read_text(encoding="utf-8")
    recipe = f"https://github.com/pyodide/pyodide-recipes/tree/{licenses.RECIPE_TAGS['314.0.8']}"
    assert f"| numpy | 2.4.6 | BSD-3-Clause | {recipe}/packages/numpy |" in packages_md


def test_an_offline_site_keeps_link_packages_on_the_site(tmp_path: Path, mini_runtime) -> None:
    # Parent spec, "Offline sites and share links": on an offline site an open link's
    # ?packages=, the Packages tab and micropip.install() can add only what the site carries;
    # anything else ends with a ✗ and a reason, never a request to another origin. The page
    # tells exlibris it is offline, names no index (not even packages.index-urls, which bind
    # used), and its lock lists only what it carries. Task 20 opens such a link in a browser.
    root = collection(
        tmp_path / "c",
        OFFLINE + "packages:\n  requirements: [pandas]\n"
        "  index-urls: ['https://pypi.example.org/simple/']\n",
        {"app.py": ""},
    )
    bind(root)
    site = root / "_site"
    config = page_config(site)
    jsonschema.Draft202012Validator(SCHEMA).validate(config)
    assert config["offline"] is True and config["share-links"] == "open"
    assert config["packages"] == {"install": ["pandas"]}  # no repos, no repo-url
    assert config["engine-base-url"] == "./pyodide/314.0.8/"
    lock = json.loads((site / "pyodide/314.0.8/pyodide-lock.json").read_text(encoding="utf-8"))
    assert sorted(lock["packages"]) == [
        "micropip",
        "numpy",
        "pandas",
        "python-dateutil",
        "pytz",
        "six",
    ]


def test_an_offline_site_carries_micropip_for_the_console(tmp_path: Path, mini_runtime) -> None:
    # Parent spec, "Offline sites and share links": on an offline site micropip.install() can
    # add only the packages the site carries. exlibris loads micropip there only when the
    # site lock lists it, and gives it no index (P1 Task 7a); without it, `import micropip`
    # fails in the console. Nothing the collection asked for needs micropip here.
    root = collection(
        tmp_path / "c", OFFLINE + "packages:\n  requirements: [pandas]\n", {"app.py": ""}
    )
    result = bind(root)
    site = root / "_site"
    lock = json.loads((site / "pyodide/314.0.8/pyodide-lock.json").read_text(encoding="utf-8"))
    assert "micropip" in lock["packages"]
    assert (site / "pyodide/314.0.8" / lock["packages"]["micropip"]["file_name"]).is_file()
    assert page_config(site)["packages"] == {"install": ["pandas"]}  # not in the install list
    assert not any(p.startswith("micropip==") for p in result.packages)  # nor in the lock
    packages_md = (site / "LICENSES/PACKAGES.md").read_text(encoding="utf-8")
    assert "| micropip | 0.11.1 | MPL-2.0 |" in packages_md


def test_the_command_line_flag_overrides_the_setting(tmp_path: Path, mini_runtime) -> None:
    root = collection(tmp_path / "c", "project:\n  name: c\n")
    assert bind(root, offline=True).offline is True
    assert (root / "_site/pyodide/314.0.8/pyodide.mjs").is_file()
    assert bind(root, offline=False).offline is False
    assert not (root / "_site/pyodide").exists()


def test_index_wheels_are_vendored_into_the_site_lock(tmp_path: Path, mini_runtime, pypi) -> None:
    mini_runtime.install()  # the pypi fixture cached the real 314.0.8 lock over the small one
    pypi.add("tabulate", "0.10.0", requires=("six",))
    root = collection(
        tmp_path / "c", OFFLINE + "packages:\n  requirements: [tabulate]\n", {"a.py": ""}
    )
    bind(root)
    engine = root / "_site/pyodide/314.0.8"
    data = json.loads((engine / "pyodide-lock.json").read_text(encoding="utf-8"))
    tab = data["packages"]["tabulate"]
    assert tab["file_name"] == "tabulate-0.10.0-py3-none-any.whl"
    assert tab["depends"] == ["six"] and tab["imports"] == ["tabulate"]
    assert (engine / tab["file_name"]).is_file()
    assert page_config(root / "_site")["packages"] == {"install": ["tabulate"]}


def extras_collection(tmp_path: Path, mini_runtime, pypi, *, offline: bool) -> Path:
    """jsonschema[format-nongpl] with packages.extras: install: the extra adds fqdn (PyPI)
    and idna (the distribution), which jsonschema's lock entry does not list."""
    mini_runtime.add("idna", "3.11")
    mini_runtime.add(
        "jsonschema",
        "4.26.0",
        depends=("six",),
        requires=("six", 'fqdn; extra == "format-nongpl"', 'idna; extra == "format-nongpl"'),
        extras=("format-nongpl",),
    )
    mini_runtime.install()  # after pypi's cached_lock, and with the two new entries
    pypi.add("fqdn", "1.5.1")
    return collection(
        tmp_path / "c",
        "project:\n  name: c\nfiles:\n  include: ['*.py']\n"
        f"build:\n  offline: {str(offline).lower()}\n"
        "packages:\n  requirements: ['jsonschema[format-nongpl]']\n  extras: install\n",
        {"a.py": ""},
    )


def test_extras_install_dependencies_load_offline(tmp_path: Path, mini_runtime, pypi) -> None:
    root = extras_collection(tmp_path, mini_runtime, pypi, offline=True)
    bind(root)
    site = root / "_site"
    data = json.loads((site / "pyodide/314.0.8/pyodide-lock.json").read_text(encoding="utf-8"))
    # loadPackage("jsonschema") follows these, so the extra's packages load with it.
    assert data["packages"]["jsonschema"]["depends"] == ["six", "fqdn", "idna"]
    assert {"fqdn", "idna"} <= data["packages"].keys()
    assert page_config(site)["packages"] == {"install": ["jsonschema"]}


def test_extras_install_dependencies_are_named_online(tmp_path: Path, mini_runtime, pypi) -> None:
    root = extras_collection(tmp_path, mini_runtime, pypi, offline=False)
    bind(root)
    # The CDN's lock does not know the extra: idna is named, fqdn is pinned from PyPI.
    assert page_config(root / "_site")["packages"] == {
        "install": ["idna", "jsonschema", "fqdn==1.5.1"]
    }


def test_plotly_js_is_vendored_for_offline_figures(tmp_path: Path, mini_runtime) -> None:
    root = collection(
        tmp_path / "c", OFFLINE + "packages:\n  requirements: [plotly]\n", {"a.py": ""}
    )
    bind(root)
    site = root / "_site"
    html = (site / "index.html").read_text(encoding="utf-8")
    name = re.search(r'"plotlyJs":"\./(plotly\.[0-9a-f]{8}\.min\.js)"', html).group(1)
    assert (site / name).read_bytes() == b"/* plotly.js stand-in */\n"
    # exlibris draws the figure in a sandboxed frame (an opaque origin): under COEP the
    # script must be embeddable, or the browser blocks it (Task 6).
    assert (
        f"/{name}\n  Cache-Control: public, max-age=31536000, immutable\n"
        "  Cross-Origin-Resource-Policy: cross-origin"
    ) in (site / "_headers").read_text(encoding="utf-8")


def test_local_packages_go_under_their_hash(tmp_path: Path, cached_lock) -> None:
    root = tmp_path / "c"
    make_project(root / "greeter", "greeter", "0.1.0", requires=())
    collection(root, "project:\n  name: c\npackages:\n  local: [./greeter]\n", {"a.py": ""})
    bind(root)
    site = root / "_site"
    install = page_config(site)["packages"]["install"]
    assert len(install) == 1 and re.fullmatch(
        r"wheels/[0-9a-f]{8}/greeter-0\.1\.0-py3-none-any\.whl", install[0]
    )
    assert (site / install[0]).is_file()
    packages_md = (site / "LICENSES/PACKAGES.md").read_text(encoding="utf-8")
    assert "built from ./greeter in this collection" in packages_md


def test_offline_local_packages_are_in_the_site_lock(tmp_path: Path, mini_runtime) -> None:
    root = tmp_path / "c"
    make_project(root / "greeter", "greeter", "0.1.0", requires=("six",))
    collection(root, OFFLINE + "packages:\n  local: [./greeter]\n", {"a.py": ""})
    bind(root)
    site = root / "_site"
    data = json.loads((site / "pyodide/314.0.8/pyodide-lock.json").read_text(encoding="utf-8"))
    entry = data["packages"]["greeter"]
    assert entry["file_name"].startswith("../../wheels/")
    assert (site / "pyodide/314.0.8" / entry["file_name"]).resolve().is_file()
    assert entry["depends"] == ["six"]
    assert page_config(site)["packages"] == {"install": ["greeter"]}


def test_locked_fails_without_a_lock_and_leaves_no_site(tmp_path: Path, cached_lock) -> None:
    root = collection(tmp_path / "c", "project:\n  name: c\npackages:\n  requirements: [numpy]\n")
    with pytest.raises(LockError, match="is missing"):
        bind(root, locked=True)
    assert not (root / "_site").exists()
    assert _output.leftover_builds(root / "_site") == []
    bind(root)
    assert bind(root, locked=True).lock_updated is False


def test_a_missing_wheel_fails_the_build(tmp_path: Path, mini_runtime) -> None:
    for path in (mini_runtime.cache / "wheels").rglob("numpy-*.whl"):
        path.unlink()
    root = collection(tmp_path / "c", OFFLINE + "packages:\n  requirements: [numpy]\n")
    with pytest.raises(BuildError, match=r"could not vendor 1 package\(s\):\n  - numpy==2.4.6"):
        bind(root)
    assert not (root / "_site").exists()
