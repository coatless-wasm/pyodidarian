import hashlib
import json
from pathlib import Path

import pytest

from pyodidarian import engine
from pyodidarian.errors import ResolutionError
from pyodidarian.resolver.environment import target_environment
from pyodidarian.resolver.index import IndexClient
from pyodidarian.resolver.pyodide_lock import load_pyodide_lock_file, parse_pyodide_lock
from pyodidarian.resolver.resolve import LocalWheel, resolve
from tests.fakeindex import build_wheel

FIXTURE = Path(__file__).parent / "fixtures" / "pyodide-lock-314.0.7.json"


@pytest.fixture(scope="module")
def lock():
    return load_pyodide_lock_file(FIXTURE)


@pytest.fixture(scope="module")
def env(lock):
    return target_environment(engine.select_version("314.0.7"), lock)


@pytest.fixture
def run(env, lock, fake_index):
    def _run(requirements, *, the_lock=None, **kwargs):
        client = IndexClient([fake_index.url])
        return resolve(requirements, env=env, lock=the_lock or lock, index=client, **kwargs)

    return _run


def test_yanked_release_is_skipped_when_another_matches(run, fake_index) -> None:
    fake_index.add("partyanked", "1.0")
    fake_index.add("partyanked", "1.1", yanked="broken build")
    closure = run(["partyanked"])
    assert closure.get("partyanked").version == "1.0"
    assert closure.warnings == ()


def test_yanked_release_is_a_last_resort_with_a_warning(run, fake_index) -> None:
    fake_index.add("importlib-metadata", "4.7.0", yanked="see issue 344")
    closure = run(["importlib-metadata==4.7.0"])
    assert closure.get("importlib-metadata").version == "4.7.0"
    assert closure.warnings == (
        "importlib-metadata==4.7.0 is yanked (see issue 344); used because no other release "
        "matches ==4.7.0",
    )


def test_requires_python_mismatch_warns_but_installs(run, fake_index) -> None:
    fake_index.add("dataclasses", "0.8", requires_python=">=3.6, <3.7")
    closure = run(["dataclasses"])
    assert closure.get("dataclasses").version == "0.8"
    assert closure.warnings == (
        "dataclasses==0.8 declares requires-python '>=3.6, <3.7', but Pyodide 314.0.7 runs "
        "Python 3.14.2; micropip installs it anyway",
    )


def test_index_extras_pull_in_their_dependencies(run, fake_index) -> None:
    fake_index.add("tabulate", "0.10.0", extras={"widechars": ("wcwidth",)})
    closure = run(["tabulate[widechars]"])
    assert closure.names() == ("tabulate", "wcwidth")
    assert closure.get("wcwidth").source == "distribution"
    assert run(["tabulate"]).names() == ("tabulate",)


def test_unknown_extra_is_an_error_like_micropip(run, fake_index) -> None:
    fake_index.add("tabulate", "0.10.0", extras={"widechars": ("wcwidth",)})
    with pytest.raises(ResolutionError) as info:
        run(["tabulate[nope]"])
    assert str(info.value) == (
        "tabulate==0.10.0 has no extra 'nope' (it provides: widechars); requested by "
        "tabulate[nope] (requested)"
    )
    # The error names the requirement that asked for the extra, not the one that selected
    # the package: a queued requirement merged into the selection, or a late extra.
    fake_index.add("tui", "8.0", requires=("tabulate[nope]",))
    with pytest.raises(ResolutionError) as info:
        run(["tui", "tabulate"])
    assert str(info.value) == (
        "tabulate==0.10.0 has no extra 'nope' (it provides: widechars); requested by "
        "tabulate[nope] (required by tui==8.0)"
    )
    with pytest.raises(ResolutionError) as info:
        run(["tabulate", "tui"], extras_policy="install")
    assert str(info.value) == (
        "tabulate==0.10.0 has no extra 'nope' (it provides: widechars); requested by "
        "tabulate[nope] (required by tui==8.0)"
    )


def test_late_extras_on_a_selected_index_package_are_ignored_like_micropip(run, fake_index) -> None:
    # micropip 0.11.1 (conformance scenario X7): markdown-it-py is chosen for the plain
    # request, so textual's markdown-it-py[linkify] is "already satisfied" and linkify-it-py
    # is never installed.
    fake_index.add("mdlib", "4.0", extras={"linkify": ("linkify-lib",)})
    fake_index.add("linkify-lib", "2.0")
    fake_index.add("tui", "8.0", requires=("mdlib[linkify]>=2",))
    closure = run(["mdlib", "tui"])
    assert closure.names() == ("mdlib", "tui")
    assert closure.get("tui").depends == ("mdlib",)
    assert closure.warnings == (
        "extras [linkify] on mdlib==4.0, requested by mdlib[linkify]>=2 (required by "
        "tui==8.0), were ignored: mdlib was already selected for mdlib (requested), and "
        "micropip does not add extras to a package it has already chosen (list "
        "mdlib[linkify] in packages.requirements, or set packages.extras: install, to add "
        "them)",
    )
    # The first request carrying the extra is honoured, as in micropip.
    assert run(["tui"]).names() == ("linkify-lib", "mdlib", "tui")
    # The install policy adds what micropip would drop.
    installed = run(["mdlib", "tui"], extras_policy="install")
    assert installed.names() == ("linkify-lib", "mdlib", "tui")
    assert installed.warnings == ()
    # A self-referential extra (pkg[all] needs pkg[a]) is a late extra too, and the
    # package never lists itself in depends.
    fake_index.add("selfy", "1.0", extras={"a": ("linkify-lib",), "all": ("selfy[a]",)})
    plain = run(["selfy[all]"])
    assert plain.names() == ("selfy",)
    assert plain.get("selfy").depends == ()
    assert plain.warnings == (
        'extras [a] on selfy==1.0, requested by selfy[a]; extra == "all" (required by '
        "selfy==1.0), were ignored: selfy was already selected for selfy[all] (requested), "
        "and micropip does not add extras to a package it has already chosen (list "
        "selfy[a] in packages.requirements, or set packages.extras: install, to add them)",
    )
    full = run(["selfy[all]"], extras_policy="install")
    assert full.names() == ("linkify-lib", "selfy")
    assert full.get("selfy").depends == ("linkify-lib",)


def test_extras_on_distribution_packages_are_ignored_by_default(run) -> None:
    closure = run(["jsonschema[format-nongpl]"])
    assert "fqdn" not in closure.names()
    assert closure.warnings == (
        "extras [format-nongpl] on jsonschema==4.26.0 were ignored: it comes from the Pyodide "
        "distribution, where micropip installs only its lock dependencies (set "
        "packages.extras: install to add them)",
    )


def test_extras_install_policy_reads_the_distribution_wheel(run, fake_index, http_server) -> None:
    filename, data, _ = build_wheel(
        "jsonschema",
        "4.26.0",
        requires=("attrs>=22.2.0",),
        extras={"format-nongpl": ("fqdn", "idna")},
    )
    http_server.route(f"/cdn/{filename}", data)
    raw = json.loads(FIXTURE.read_bytes())
    raw["packages"]["jsonschema"]["sha256"] = hashlib.sha256(data).hexdigest()
    fake_index.add("fqdn", "1.5.1")
    closure = run(
        ["jsonschema[format-nongpl]"],
        the_lock=parse_pyodide_lock(raw),
        extras_policy="install",
        cdn_url=http_server.url + "/cdn/",
    )
    assert closure.get("fqdn").source == "pypi"
    assert closure.get("idna").source == "distribution"
    assert "attrs" in closure.names()  # the lock's depends are still followed
    assert closure.warnings == ()


def local_wheel(tmp_path: Path, **overrides) -> LocalWheel:
    filename, data, _ = build_wheel("mypkg", "0.1.0")
    path = tmp_path / filename
    path.write_bytes(data)
    fields = {
        "name": "mypkg",
        "version": "0.1.0",
        "file_name": filename,
        "path": path,
        "sha256": hashlib.sha256(data).hexdigest(),
        "requires_dist": ("tabulate>=0.9",),
        "provides_extra": (),
        "source": "local",
        "origin": "./mypkg",
    }
    fields.update(overrides)
    return LocalWheel(**fields)


def test_local_wheels_are_roots_and_their_dependencies_resolve(run, fake_index, tmp_path) -> None:
    fake_index.add("tabulate", "0.10.0")
    fake_index.add("mypkg", "9.9")  # a same-name index project must not win
    wheel = local_wheel(tmp_path)
    closure = run([], local_wheels=[wheel])
    mine = closure.get("mypkg")
    assert (mine.source, mine.version, mine.path, mine.origin) == (
        "local",
        "0.1.0",
        str(wheel.path),
        "./mypkg",
    )
    assert mine.depends == ("tabulate",)
    assert closure.get("tabulate").source == "pypi"


def test_github_wheel_keeps_its_commit(run, fake_index, tmp_path) -> None:
    fake_index.add("tabulate", "0.10.0")
    wheel = local_wheel(tmp_path, source="github", origin="me/mypkg@v1", commit="a" * 40)
    entry = run(["mypkg"], local_wheels=[wheel]).get("mypkg")
    assert (entry.source, entry.commit) == ("github", "a" * 40)


def test_requirement_the_local_wheel_does_not_meet(run, fake_index, tmp_path) -> None:
    fake_index.add("tabulate", "0.10.0")
    with pytest.raises(ResolutionError, match="the local package ./mypkg builds mypkg 0.1.0"):
        run(["mypkg>=1"], local_wheels=[local_wheel(tmp_path)])
    bad = local_wheel(tmp_path, requires_dist=("pytz (>dev)",))
    with pytest.raises(ResolutionError) as info:
        run([], local_wheels=[bad])
    assert str(info.value).startswith(
        "the local package ./mypkg declares Requires-Dist 'pytz (>dev)', which is not a "
        "valid requirement (micropip rejects it too): "
    )


def test_stale_index_warning_reaches_the_closure(env, lock, fake_index, http_server) -> None:
    fake_index.add("tabulate", "0.10.0")
    resolve(["tabulate"], env=env, lock=lock, index=IndexClient([fake_index.url]))
    http_server.routes["/simple/tabulate/"].fail_times = 99
    closure = resolve(["tabulate"], env=env, lock=lock, index=IndexClient([fake_index.url], ttl=0))
    assert any("could not be reached" in w for w in closure.warnings)
