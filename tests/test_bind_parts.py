import hashlib
import json
from pathlib import Path

import pytest

from pyodidarian import packages, viewer
from pyodidarian.bind import (
    Roles,
    browser_index_warning,
    copy_bundle,
    dependency_order,
    distribution_depends,
    install_list,
    requested_names,
    resolve_roles,
    site_sizes,
    write_files,
)
from pyodidarian.config import load_config
from pyodidarian.errors import ConfigError
from pyodidarian.files import select_files
from pyodidarian.resolver.resolve import Closure, ClosureEntry
from tests.sitekit import collection

BASIC = "project:\n  name: demo\nfiles:\n  include: ['*.py', data/]\n"


def roles_for(root: Path) -> Roles:
    config = load_config(root)
    return resolve_roles(config, select_files(config))


def test_default_auto_open_is_the_first_py_file_but_not_the_startup_script(tmp_path: Path) -> None:
    root = collection(
        tmp_path / "c",
        BASIC + "repl:\n  startup-script: a_setup.py\n",
        {"a_setup.py": "", "b.py": "", "c.py": ""},
    )
    assert roles_for(root) == Roles(("b.py",), (), "a_setup.py")


def test_roles_accept_a_notebook_by_either_name(tmp_path: Path) -> None:
    nb = json.dumps({"cells": [{"cell_type": "code", "source": "x = 1"}]})
    root = collection(
        tmp_path / "c",
        "project:\n  name: d\nfiles:\n  include: [nb/]\n"
        "repl:\n  auto-open: [nb/a.ipynb]\n  auto-run: [./nb/a.py]\n",
        {"nb/a.ipynb": nb},
    )
    assert roles_for(root) == Roles(("nb/a.py",), ("nb/a.py",), None)


def test_roles_that_name_no_included_file_are_one_error(tmp_path: Path) -> None:
    root = collection(
        tmp_path / "c",
        BASIC + "repl:\n  auto-open: [app.py]\n  auto-run: [missing.py]\n"
        "  startup-script: setup.py\n",
        {"app.py": "", "notes.txt": "x"},
    )
    with pytest.raises(ConfigError) as info:
        roles_for(root)
    problems = info.value.problems
    assert (
        "`repl.startup-script` names setup.py, which is not one of the included files" in problems
    )
    assert "`repl.auto-run` names missing.py, which is not one of the included files" in problems
    assert problems[-1] == "the included files are: app.py; check files.include"


def test_roles_accept_a_bare_name_one_included_file_has(tmp_path: Path) -> None:
    # webrarian's rule (P3 Task 7): a bare name finds the one included file whose last path
    # segment it is (a notebook's .ipynb name too); a name several files have is an error.
    nb = json.dumps({"cells": [{"cell_type": "code", "source": "x = 1"}]})
    tree = {"scripts/setup.py": "", "a/util.py": "", "b/util.py": "", "nb/intro.ipynb": nb}
    head = "project:\n  name: d\nfiles:\n  include: [scripts/, a/, b/, nb/]\n"
    root = collection(
        tmp_path / "one",
        head + "repl:\n  startup-script: setup.py\n  auto-open: [intro.ipynb, a/util.py]\n",
        tree,
    )
    assert roles_for(root) == Roles(("nb/intro.py", "a/util.py"), (), "scripts/setup.py")
    root = collection(tmp_path / "two", head + "repl:\n  auto-run: [util.py]\n", tree)
    with pytest.raises(ConfigError) as info:
        roles_for(root)
    assert info.value.problems == [
        "`repl.auto-run` names util.py, which matches 2 included files: a/util.py, b/util.py; "
        "write the path relative to the collection"
    ]


def entry(
    name: str, source: str = "distribution", depends: tuple[str, ...] = (), **kw
) -> ClosureEntry:
    fields = {
        "name": name,
        "version": kw.pop("version", "1.0"),
        "source": source,
        "file_name": f"{name}-1.0-py3-none-any.whl",
        "url": kw.pop("url", f"https://cdn/{name}.whl"),
        "path": None,
        "sha256": "0" * 64,
        "depends": depends,
    }
    return ClosureEntry(**{**fields, **kw})


CLOSURE = Closure(
    (
        entry("greeter", "local", ("tabulate",), origin="./greeter", url=None),
        entry("numpy"),
        entry("pandas", depends=("numpy", "python-dateutil")),
        entry(
            "private", "pypi", index_url="https://corp.example/simple/", url="https://corp/p.whl"
        ),
        entry("python-dateutil", depends=("six",)),
        entry(
            "rich",
            "pypi",
            ("markdown-it-py", "pygments"),
            index_url=packages.PYPI,
            version="14.0.0",
        ),
        entry("markdown-it-py", "pypi", ("mdurl",), index_url=packages.PYPI, version="3.0.0"),
        entry("mdurl", "pypi", index_url=packages.PYPI, version="0.1.2"),
        entry("pygments"),
        entry("six"),
        entry("tabulate", "pypi", index_url=packages.PYPI, version="0.10.0"),
    ),
    (),
    "314.0.8",
    "2026_0",
)


def test_dependency_order_puts_dependencies_first() -> None:
    names = [e.name for e in dependency_order(CLOSURE)]
    for later, earlier in [("pandas", "numpy"), ("rich", "mdurl"), ("greeter", "tabulate")]:
        assert names.index(earlier) < names.index(later)


def test_online_install_list() -> None:
    urls = {"greeter": "wheels/ab12cd34/greeter-1.0-py3-none-any.whl"}
    # numpy and six load with pandas and python-dateutil through the lock's depends.
    assert install_list(CLOSURE, offline=False, wheel_urls=urls, pypi=packages.PYPI) == [
        "pandas",
        "pygments",
        "tabulate==0.10.0",
        "wheels/ab12cd34/greeter-1.0-py3-none-any.whl",
        "mdurl==0.1.2",
        "markdown-it-py==3.0.0",
        "https://corp/p.whl",
        "rich==14.0.0",
    ]
    # A PyPI release the resolver took over the distribution's 4.15.0 (a specifier excluded
    # it), which a distribution package depends on through the lock, is installed first:
    # loadPackage("pydantic") then skips it instead of loading the distribution's copy.
    override = Closure(
        (
            entry("annotated-types"),
            entry("pydantic", depends=("annotated-types", "typing-extensions")),
            entry("typing-extensions", "pypi", index_url=packages.PYPI, version="4.16.0"),
        ),
        (),
        "314.0.8",
        "2026_0",
    )
    assert install_list(
        override,
        offline=False,
        wheel_urls={},
        pypi=packages.PYPI,
        roots={"pydantic"},
        lock_depends={"annotated-types": (), "pydantic": ("annotated-types", "typing-extensions")},
    ) == ["typing-extensions==4.16.0", "pydantic"]


def test_offline_install_list_names_only_the_roots() -> None:
    assert install_list(CLOSURE, offline=True, wheel_urls={}, pypi=packages.PYPI) == [
        "greeter",
        "pandas",
        "private",
        "rich",
    ]


CYCLE = Closure(
    (entry("alpha", depends=("beta",)), entry("beta", depends=("alpha",))),
    (),
    "314.0.8",
    "2026_0",
)


def test_offline_install_list_survives_a_dependency_cycle() -> None:
    # alpha -> beta -> alpha (it happens on PyPI): every entry is depended on, so the
    # requested names are the roots, or alpha would never be loaded.
    assert install_list(
        CYCLE, offline=True, wheel_urls={}, pypi=packages.PYPI, roots={"alpha"}
    ) == ["alpha"]
    assert install_list(
        CLOSURE, offline=True, wheel_urls={}, pypi=packages.PYPI, roots={"greeter", "rich"}
    ) == ["greeter", "rich"]


def test_online_install_list_survives_a_dependency_cycle() -> None:
    assert install_list(
        CYCLE, offline=False, wheel_urls={}, pypi=packages.PYPI, roots={"alpha"}
    ) == ["alpha"]


EXTRAS = Closure(
    (
        entry("attrs"),
        entry("fqdn", "pypi", index_url=packages.PYPI, version="1.5.1"),
        entry("idna"),
        # jsonschema[format-nongpl]: the resolver adds the extra's fqdn and idna.
        entry("jsonschema", depends=("attrs", "fqdn", "idna")),
    ),
    (),
    "314.0.8",
    "2026_0",
)


def test_online_install_list_lists_distribution_packages_reached_only_by_extras() -> None:
    # loadPackage("jsonschema") follows the CDN lock, which knows nothing of the extra.
    lock_depends = {"attrs": (), "idna": (), "jsonschema": ("attrs",)}
    assert install_list(
        EXTRAS,
        offline=False,
        wheel_urls={},
        pypi=packages.PYPI,
        roots={"jsonschema"},
        lock_depends=lock_depends,
    ) == ["idna", "jsonschema", "fqdn==1.5.1"]
    # A cycle nothing asked for is still reached: one of it is named.
    assert install_list(
        CYCLE,
        offline=False,
        wheel_urls={},
        pypi=packages.PYPI,
        roots=set(),
        lock_depends={"alpha": ("beta",), "beta": ("alpha",)},
    ) == ["beta"]


def test_distribution_depends_come_from_the_pyodide_lock() -> None:
    from pyodidarian.resolver.pyodide_lock import parse_pyodide_lock

    lock = parse_pyodide_lock(
        {
            "info": {"abi_version": "2026_0", "platform": "emscripten_5_0_3", "python": "3.14.2"},
            "packages": {
                name: {
                    "name": name,
                    "version": "1",
                    "file_name": f"{name}.whl",
                    "sha256": "0",
                    "depends": deps,
                }
                for name, deps in {
                    "attrs": [],
                    "idna": [],
                    "jsonschema": ["attrs"],
                }.items()
            },
        }
    )
    assert distribution_depends(EXTRAS, lock) == {
        "attrs": (),
        "idna": (),
        "jsonschema": ("attrs",),
    }


def test_requested_names_are_the_requirements_and_built_packages(tmp_path: Path) -> None:
    root = collection(
        tmp_path / "c",
        "project:\n  name: d\npackages:\n"
        "  requirements: ['Pandas>=2', 'rich[jupyter]; python_version >= \"3\"', absent]\n",
    )
    assert requested_names(load_config(root), CLOSURE) == {"greeter", "pandas", "rich"}


def test_an_online_build_warns_about_wheels_from_another_index() -> None:
    # The page is cross-origin isolated: visitors' browsers fetch this wheel themselves.
    message = browser_index_warning(CLOSURE, pypi=packages.PYPI)
    assert message is not None
    assert "private (https://corp.example/simple/)" in message
    assert "CORS" in message and "build.offline: true" in message
    pypi_only = Closure(tuple(e for e in CLOSURE if e.name != "private"), (), "314.0.8", "2026_0")
    assert browser_index_warning(pypi_only, pypi=packages.PYPI) is None


def test_write_files_copies_converts_and_describes(tmp_path: Path) -> None:
    nb = json.dumps({"cells": [{"cell_type": "code", "source": "x = 1"}]})
    root = collection(
        tmp_path / "c",
        "project:\n  name: demo\nfiles:\n  include: ['*.py', data/, '*.ipynb']\n"
        "  mount-point: /home/pyodide/work\nrepl:\n  auto-open: [app.py]\n",
        {"app.py": "print(1)\n", "data/my data #1.csv": "a\n", "nb.ipynb": nb},
    )
    config = load_config(root)
    selection = select_files(config)
    site = tmp_path / "site"
    files = write_files(config, selection, site, resolve_roles(config, selection))
    # `name` is the display name: the path relative to the mount point, never the basename.
    assert [f.to_wire() for f in files] == [
        {
            "name": "app.py",
            "vfs-path": "/home/pyodide/work/app.py",
            "fetch-path": "vfs-files/app.py",
            "is-entry": True,
        },
        {
            "name": "data/my data #1.csv",
            "vfs-path": "/home/pyodide/work/data/my data #1.csv",
            "fetch-path": "vfs-files/data/my%20data%20%231.csv",
        },
        {"name": "nb.py", "vfs-path": "/home/pyodide/work/nb.py", "fetch-path": "vfs-files/nb.py"},
    ]
    assert (site / "vfs-files/data/my data #1.csv").read_text(encoding="utf-8") == "a\n"
    assert (site / "vfs-files/nb.py").read_text(encoding="utf-8").startswith("# Converted")


def test_copy_bundle_names_files_by_their_hash(tmp_path: Path) -> None:
    js, css = copy_bundle(tmp_path)
    for name, ext in ((js, "js"), (css, "css")):
        data = (viewer.VENDOR / f"exlibris-py.{ext}").read_bytes()
        assert name == f"exlibris-py.{hashlib.sha256(data).hexdigest()[:8]}.{ext}"
        assert (tmp_path / name).read_bytes() == data


def test_site_sizes_by_part(tmp_path: Path) -> None:
    for rel, size in {
        "pyodide/314.0.8/pyodide.asm.wasm": 100,
        "pyodide/314.0.8/pyodide-lock.json": 7,
        "pyodide/314.0.8/numpy-2.4.6-cp314-cp314-pyemscripten_2026_0_wasm32.whl": 50,
        "wheels/ab12cd34/greeter-0.1.0-py3-none-any.whl": 5,
        "plotly.0123abcd.min.js": 3,
        "vfs-files/app.py": 2,
        "index.html": 11,
    }.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(b"x" * size)
    assert site_sizes(tmp_path, engine_dir="pyodide/314.0.8") == {
        "engine": 100,
        "packages": 65,
        "files": 2,
        "viewer": 11,
    }
