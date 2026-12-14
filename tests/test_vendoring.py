import json
from pathlib import Path

import pytest
from packaging.utils import canonicalize_name

from pyodidarian import _vendoring, engine
from pyodidarian.errors import BuildError
from pyodidarian.resolver.pyodide_lock import parse_pyodide_lock
from pyodidarian.resolver.resolve import ClosureEntry
from tests.sitekit import make_wheel

VERSION = engine.select_version("314.0.8")
FIXTURE = Path(__file__).parent / "fixtures" / "pyodide-lock-314.0.8.json"


def dist_entry(mini, name: str, extra: tuple[str, ...] = ()) -> ClosureEntry:
    """The closure entry P6a's resolver makes: canonical ``depends``, plus ``extra`` (the
    dependencies of a requested extra)."""
    data = mini.packages[name]
    return ClosureEntry(
        name=name,
        version=data["version"],
        source="distribution",
        file_name=data["file_name"],
        url=VERSION.cdn_url + data["file_name"],
        path=None,
        sha256=data["sha256"],
        depends=tuple(str(canonicalize_name(d)) for d in data["depends"]) + extra,
    )


def test_runtime_core_files_are_copied_without_the_lock(mini_runtime, tmp_path: Path) -> None:
    copied = _vendoring.vendor_runtime(VERSION, tmp_path)
    assert sorted(p.name for p in copied) == [
        "pyodide.asm.mjs",
        "pyodide.asm.wasm",
        "pyodide.js",
        "pyodide.mjs",
        "python_stdlib.zip",
    ]
    assert not (tmp_path / "pyodide/314.0.8/pyodide-lock.json").exists()


def test_wheels_come_from_the_cache_verified(mini_runtime, tmp_path: Path) -> None:
    entries = [dist_entry(mini_runtime, n) for n in ("numpy", "six")]
    wheels = _vendoring.vendor_wheels(entries, tmp_path, VERSION)
    numpy = wheels["numpy"]
    assert numpy.rel == f"pyodide/314.0.8/{mini_runtime.packages['numpy']['file_name']}"
    assert (
        numpy.path.read_bytes() == mini_runtime.wheels[mini_runtime.packages["numpy"]["file_name"]]
    )


def test_a_corrupt_cache_entry_is_fetched_again(mini_runtime, tmp_path: Path, http_server) -> None:
    entry = dist_entry(mini_runtime, "six")
    good = mini_runtime.wheels[entry.file_name]
    cached = mini_runtime.cache / "wheels" / entry.sha256 / entry.file_name
    cached.write_bytes(b"corrupted")
    http_server.route(f"/{entry.file_name}", good)
    moved = ClosureEntry(**{**entry.__dict__, "url": f"{http_server.url}/{entry.file_name}"})
    wheels = _vendoring.vendor_wheels([moved], tmp_path, VERSION)
    assert wheels["six"].path.read_bytes() == good


def test_a_corrupt_cache_entry_that_fails_to_refetch_leaves_no_partial_file(
    mini_runtime, tmp_path: Path, http_server
) -> None:
    """The retry after a corrupt cache hit can itself fail outright (not just mismatch); the
    first, corrupt copy must not be left sitting at the destination."""
    entry = dist_entry(mini_runtime, "six")
    cached = mini_runtime.cache / "wheels" / entry.sha256 / entry.file_name
    cached.write_bytes(b"corrupted")
    # no route registered for entry.file_name: the retry's download fails outright (404)
    moved = ClosureEntry(**{**entry.__dict__, "url": f"{http_server.url}/{entry.file_name}"})
    with pytest.raises(BuildError, match=r"could not vendor 1 package\(s\)"):
        _vendoring.vendor_wheels([moved], tmp_path, VERSION)
    dest = tmp_path / _vendoring.engine_dir(VERSION) / entry.file_name
    assert not dest.exists()


def test_every_failure_is_listed(tmp_path: Path, http_server) -> None:
    missing = [
        ClosureEntry(
            name=n,
            version="1.0",
            source="pypi",
            file_name=f"{n}-1.0-py3-none-any.whl",
            url=f"{http_server.url}/{n}.whl",
            path=None,
            sha256="0" * 64,
            depends=(),
        )
        for n in ("aaa", "bbb")
    ]
    with pytest.raises(
        BuildError, match=r"could not vendor 2 package\(s\):\n  - aaa==1.0: .*\n  - bbb==1.0"
    ):
        _vendoring.vendor_wheels(missing, tmp_path, VERSION)


def test_built_wheels_go_under_their_hash(tmp_path: Path) -> None:
    filename, data = make_wheel("greeter", "0.1.0")
    built = tmp_path / "build" / filename
    built.parent.mkdir()
    built.write_bytes(data)
    import hashlib

    sha = hashlib.sha256(data).hexdigest()
    entry = ClosureEntry(
        name="greeter",
        version="0.1.0",
        source="local",
        file_name=filename,
        url=None,
        path=str(built),
        sha256=sha,
        depends=(),
        origin="./greeter",
    )
    wheels = _vendoring.copy_built_wheels([entry], tmp_path / "site")
    assert wheels["greeter"].rel == f"wheels/{sha[:8]}/{filename}"
    assert (tmp_path / "site" / wheels["greeter"].rel).read_bytes() == data


def test_a_built_wheel_that_changed_leaves_no_mismatched_copy(tmp_path: Path) -> None:
    """``copy_built_wheels`` must not leave a mismatched copy at its destination when the
    built file's hash does not match what the lock recorded."""
    filename, data = make_wheel("greeter", "0.1.0")
    built = tmp_path / "build" / filename
    built.parent.mkdir()
    built.write_bytes(data)
    entry = ClosureEntry(
        name="greeter",
        version="0.1.0",
        source="local",
        file_name=filename,
        url=None,
        path=str(built),
        sha256="0" * 64,  # wrong: forces the mismatch path
        depends=(),
        origin="./greeter",
    )
    with pytest.raises(BuildError, match="changed while the site was being built"):
        _vendoring.copy_built_wheels([entry], tmp_path / "site")
    dest = tmp_path / "site" / _vendoring.wheel_rel(entry, entry.sha256)
    assert not dest.exists()


def test_site_lock_lists_what_the_site_carries(mini_runtime, tmp_path: Path) -> None:
    lock = parse_pyodide_lock((mini_runtime.runtime / "pyodide-lock.json").read_bytes())
    wheels = _vendoring.vendor_wheels(
        [
            dist_entry(mini_runtime, n)
            for n in ("pandas", "numpy", "python-dateutil", "pytz", "six")
        ],
        tmp_path,
        VERSION,
    )
    filename, data = make_wheel("tabulate", "0.10.0")
    (tmp_path / "pyodide/314.0.8" / filename).write_bytes(data)
    import hashlib

    tab = ClosureEntry(
        name="tabulate",
        version="0.10.0",
        source="pypi",
        file_name=filename,
        url="https://files/x",
        path=None,
        sha256=hashlib.sha256(data).hexdigest(),
        depends=("six",),
    )
    wheels["tabulate"] = _vendoring.VendoredWheel(
        tab, tmp_path / "pyodide/314.0.8" / filename, f"pyodide/314.0.8/{filename}", tab.sha256
    )
    gname, gdata = make_wheel("greeter", "0.1.0")
    (tmp_path / "wheels/abcd1234").mkdir(parents=True)
    (tmp_path / "wheels/abcd1234" / gname).write_bytes(gdata)
    gre = ClosureEntry(
        name="greeter",
        version="0.1.0",
        source="local",
        file_name=gname,
        url=None,
        path=None,
        sha256=hashlib.sha256(gdata).hexdigest(),
        depends=(),
        origin="./greeter",
    )
    wheels["greeter"] = _vendoring.VendoredWheel(
        gre, tmp_path / "wheels/abcd1234" / gname, f"wheels/abcd1234/{gname}", gre.sha256
    )
    data_out = _vendoring.site_lock(lock, wheels, VERSION)
    assert data_out["info"]["abi_version"] == "2026_0"
    assert sorted(data_out["packages"]) == [
        "greeter",
        "numpy",
        "pandas",
        "python-dateutil",
        "pytz",
        "six",
        "tabulate",
    ]
    assert data_out["packages"]["pandas"]["depends"] == ["numpy", "python-dateutil", "pytz"]
    assert data_out["packages"]["tabulate"]["file_name"] == filename
    assert data_out["packages"]["tabulate"]["imports"] == ["tabulate"]
    assert data_out["packages"]["greeter"]["file_name"] == f"../../wheels/abcd1234/{gname}"
    path = _vendoring.write_site_lock(tmp_path, VERSION, data_out)
    assert parse_pyodide_lock(path.read_bytes()).get("greeter").sha256 == gre.sha256
    assert json.loads(path.read_text())["packages"]["numpy"]["file_name"].endswith(".whl")


def test_site_lock_refuses_a_missing_dependency(mini_runtime, tmp_path: Path) -> None:
    lock = parse_pyodide_lock((mini_runtime.runtime / "pyodide-lock.json").read_bytes())
    wheels = _vendoring.vendor_wheels([dist_entry(mini_runtime, "pandas")], tmp_path, VERSION)
    with pytest.raises(BuildError, match="pandas depends on numpy"):
        _vendoring.site_lock(lock, wheels, VERSION)


def test_site_lock_accepts_the_locks_own_spelling_of_a_dependency(
    mini_runtime, tmp_path: Path
) -> None:
    # The real lock says pydantic depends on "pydantic_core"; its key is "pydantic-core".
    lock = parse_pyodide_lock((mini_runtime.runtime / "pyodide-lock.json").read_bytes())
    wheels = _vendoring.vendor_wheels(
        [dist_entry(mini_runtime, n) for n in ("pydantic", "pydantic-core")], tmp_path, VERSION
    )
    data = _vendoring.site_lock(lock, wheels, VERSION)
    assert data["packages"]["pydantic"]["depends"] == ["pydantic_core"]  # kept as the lock has it
    assert sorted(data["packages"]) == ["pydantic", "pydantic-core"]


def test_site_lock_takes_every_entry_of_the_real_lock(tmp_path: Path) -> None:
    # 12 depends in the real 314.0.8 lock are not canonical (jsonschema_specifications,
    # prompt_toolkit, lazy_loader, ruamel.yaml, Cartopy, ...). No file is copied here.
    lock = parse_pyodide_lock(FIXTURE.read_bytes())
    wheels = {
        e.name: _vendoring.VendoredWheel(
            ClosureEntry(
                name=e.name,
                version=e.version,
                source="distribution",
                file_name=e.file_name,
                url=VERSION.cdn_url + e.file_name,
                path=None,
                sha256=e.sha256,
                depends=e.depends,
            ),
            tmp_path / e.file_name,
            f"pyodide/314.0.8/{e.file_name}",
            e.sha256,
        )
        for e in lock.packages.values()
    }
    data = _vendoring.site_lock(lock, wheels, VERSION)
    assert data["packages"].keys() == lock.raw["packages"].keys()
    for name, entry in data["packages"].items():
        assert entry["depends"] == lock.raw["packages"][name]["depends"], name


def test_site_lock_adds_the_dependencies_of_an_extra(mini_runtime, tmp_path: Path) -> None:
    # jsonschema[format-nongpl] with packages.extras: install: the resolver adds the extra's
    # dependencies to the entry's depends; the lock entry does not have them.
    lock = parse_pyodide_lock((mini_runtime.runtime / "pyodide-lock.json").read_bytes())
    wheels = _vendoring.vendor_wheels(
        [dist_entry(mini_runtime, "python-dateutil", extra=("pytz",))]
        + [dist_entry(mini_runtime, n) for n in ("pytz", "six")],
        tmp_path,
        VERSION,
    )
    data = _vendoring.site_lock(lock, wheels, VERSION)
    assert data["packages"]["python-dateutil"]["depends"] == ["six", "pytz"]


def test_plotly_js_is_extracted(mini_runtime, tmp_path: Path) -> None:
    wheels = _vendoring.vendor_wheels([dist_entry(mini_runtime, "plotly")], tmp_path, VERSION)
    assert _vendoring.extract_plotly_js(wheels["plotly"].path) == b"/* plotly.js stand-in */\n"
    assert _vendoring.extract_plotly_js(tmp_path / "missing.whl") is None
