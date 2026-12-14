from pathlib import Path

import pytest

from pyodidarian import engine
from pyodidarian.errors import HttpError, ResolutionError
from pyodidarian.resolver.environment import target_environment
from pyodidarian.resolver.index import IndexClient, index_label
from pyodidarian.resolver.pyodide_lock import load_pyodide_lock_file
from pyodidarian.resolver.resolve import resolve

FIXTURE = Path(__file__).parent / "fixtures" / "pyodide-lock-314.0.8.json"
CDN = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"
WHEEL_TAG = "cp314-pyemscripten_2026_0_wasm32"


@pytest.fixture(scope="module")
def lock():
    return load_pyodide_lock_file(FIXTURE)


@pytest.fixture(scope="module")
def env(lock):
    return target_environment(engine.select_version("314.0.8"), lock)


@pytest.fixture
def run(env, lock, fake_index):
    def _run(requirements, *, index_urls=None, **kwargs):
        client = IndexClient(index_urls or [fake_index.url])
        return resolve(requirements, env=env, lock=lock, index=client, **kwargs)

    return _run


def test_distribution_only_needs_no_index(run, lock, http_server) -> None:
    closure = run(["numpy", "pandas", "matplotlib"])
    assert http_server.requests == []
    assert set(closure.names()) == {e.name for e in lock.closure(["numpy", "pandas", "matplotlib"])}
    assert {e.source for e in closure} == {"distribution"}
    pandas = closure.get("pandas")
    assert pandas.url == CDN + pandas.file_name
    assert pandas.sha256 == lock.get("pandas").sha256
    assert pandas.depends == ("numpy", "python-dateutil", "pytz")
    assert closure.warnings == ()


def test_pure_index_packages_take_the_newest_release(run, fake_index) -> None:
    fake_index.add("tabulate", "0.9.0")
    newest = fake_index.add("tabulate", "0.10.0")
    fake_index.add("humanize", "4.16.0")
    closure = run(["tabulate", "humanize"])
    tab = closure.get("tabulate")
    assert (tab.version, tab.source, tab.file_name) == ("0.10.0", "pypi", newest)
    assert tab.sha256 == fake_index.sha256(newest)
    assert tab.index_url == fake_index.url
    assert closure.names() == ("humanize", "tabulate")


def test_preferred_versions_are_kept_while_they_still_qualify(run, fake_index) -> None:
    # A lock refresh passes the locked versions: each is kept while the specifier allows it
    # and it has a usable, non-yanked wheel; otherwise the newest match is taken as usual.
    fake_index.add("tabulate", "0.9.0")
    fake_index.add("tabulate", "0.10.0")
    fake_index.add("tabulate", "0.11.0")
    fake_index.add("humanize", "4.15.0", yanked="broken")
    fake_index.add("humanize", "4.16.0")
    fake_index.add("fastthing", "2.0", tag="cp314-cp314-pyemscripten_2025_0_wasm32")
    fake_index.add("fastthing", "3.0")
    prefer = {"tabulate": "0.10.0", "humanize": "4.15.0", "fastthing": "2.0", "x": "not one"}
    closure = run(["tabulate", "humanize", "fastthing"], prefer=prefer)
    assert closure.get("tabulate").version == "0.10.0"
    assert closure.get("humanize").version == "4.16.0"  # the preferred one was yanked
    assert closure.get("fastthing").version == "3.0"  # no wheel for this Pyodide's ABI
    assert run(["tabulate>=0.11"], prefer=prefer).get("tabulate").version == "0.11.0"
    assert run(["tabulate"]).get("tabulate").version == "0.11.0"


def test_index_package_on_top_of_the_distribution(run, fake_index) -> None:
    fake_index.add(
        "seaborn",
        "0.13.2",
        requires=("numpy!=1.24.0,>=1.20", "pandas>=1.2", "matplotlib!=3.6.1,>=3.4"),
    )
    closure = run(["seaborn"])
    assert closure.get("seaborn").source == "pypi"
    assert closure.get("seaborn").depends == ("numpy", "pandas", "matplotlib")
    assert {e.source for e in closure if e.name != "seaborn"} == {"distribution"}
    assert "pytz" in closure.names()  # through pandas's lock depends, not its metadata


def test_distribution_depends_are_used_not_wheel_metadata(run, fake_index) -> None:
    # httpx's lock entry has depends=[]; its real metadata would pull in anyio etc.
    closure = run(["httpx"])
    assert closure.names() == ("httpx",)


def test_markers_use_the_pyodide_environment(run, fake_index) -> None:
    fake_index.add(
        "markerdep",
        "1.0",
        requires=(
            'winonly; sys_platform == "win32"',
            'oldonly; python_version < "3.14"',
            'webonly; sys_platform == "emscripten"',
        ),
    )
    fake_index.add("webonly", "1.0")
    closure = run(["markerdep"])
    assert closure.names() == ("markerdep", "webonly")


def test_platform_wheel_beats_pure_wheel_and_wrong_abi_is_ignored(run, fake_index) -> None:
    fake_index.add("fastthing", "2.0")
    compiled = fake_index.add("fastthing", "2.0", tag="cp314-cp314-pyemscripten_2026_0_wasm32")
    fake_index.add("fastthing", "3.0", tag="cp314-cp314-pyemscripten_2025_0_wasm32")
    closure = run(["fastthing"])
    assert closure.get("fastthing").file_name == compiled


def test_prereleases_only_when_nothing_else_matches(run, fake_index) -> None:
    fake_index.add("prepkg", "1.0")
    fake_index.add("prepkg", "2.0rc1")
    fake_index.add("onlypre", "1.0b2")
    closure = run(["prepkg", "onlypre"])
    assert closure.get("prepkg").version == "1.0"
    assert closure.get("onlypre").version == "1.0b2"


def test_queued_specifiers_are_merged_before_picking(run, fake_index) -> None:
    fake_index.add("plotter", "1.0", requires=("mizani~=0.14.0",))
    fake_index.add("mizani", "0.13.0")
    fake_index.add("mizani", "0.14.6")
    fake_index.add("mizani", "0.15.0")
    # plotter's mizani~=0.14.0 is queued behind the bare "mizani" and merged into it.
    assert run(["plotter", "mizani"]).get("mizani").version == "0.14.6"
    # Two requested specifiers are merged too; greedily taking 0.15.0 would conflict.
    assert run(["mizani", "mizani<0.14"]).get("mizani").version == "0.13.0"


def test_greedy_without_backtracking(run, fake_index) -> None:
    fake_index.add("plotter", "1.0", requires=("mizani~=0.14.0",))
    fake_index.add("mizani", "0.14.6")
    fake_index.add("mizani", "0.15.0")
    # "mizani" is picked (0.15.0) before plotter's requirement is even seen: micropip fails
    # the same way, so the build does too.
    with pytest.raises(ResolutionError, match="conflict: mizani~=0.14.0"):
        run(["mizani", "plotter"])


def test_conflict_names_both_requirement_chains(run, fake_index) -> None:
    fake_index.add("plotter", "1.0", requires=("mizani~=0.14.0",))
    fake_index.add("mizani", "0.13.0")
    fake_index.add("mizani", "0.14.6")
    with pytest.raises(ResolutionError) as info:
        run(["mizani==0.13.0", "plotter"])
    assert str(info.value) == (
        "conflict: mizani~=0.14.0 (required by plotter==1.0) is not satisfied by "
        f"mizani==0.13.0 from {index_label(fake_index.url)}, which was selected for "
        "mizani==0.13.0 (requested)"
    )


def test_error_explains_distribution_and_index(run, fake_index) -> None:
    fake_index.add("pandas", "1.5.3", tag="cp311-cp311-manylinux_2_17_x86_64")
    fake_index.add("pandas", "3.0.2", tag="cp314-cp314-manylinux_2_17_x86_64")
    with pytest.raises(ResolutionError) as info:
        run(["pandas<2"])
    assert str(info.value) == (
        "cannot satisfy pandas<2 (requested): the Pyodide distribution has pandas 3.0.2, which "
        f"does not satisfy <2; {index_label(fake_index.url)} has 1 matching release but none "
        f"with a pure-Python or {WHEEL_TAG} wheel (newest match 1.5.3)"
    )


def test_error_for_a_platform_only_package(run, fake_index) -> None:
    for v in ("0.66.0", "0.67.0"):
        fake_index.add("numba", v, tag="cp314-cp314-manylinux_2_28_x86_64")
    fake_index.add_sdist("numba", "0.67.0")
    with pytest.raises(
        ResolutionError,
        match=(
            r"cannot satisfy numba \(requested\): .* has 2 matching releases but none with a "
            r"pure-Python or cp314-pyemscripten_2026_0_wasm32 wheel \(newest match 0.67.0\)"
        ),
    ):
        run(["numba"])


def test_error_for_no_matching_release(run, fake_index) -> None:
    fake_index.add("tabulate", "0.10.0")
    with pytest.raises(ResolutionError, match=r"has no release matching >=99 \(newest 0.10.0\)"):
        run(["tabulate>=99"])


def test_unknown_names_get_hints(run, fake_index) -> None:
    with pytest.raises(ResolutionError) as info:
        run(["sklearn"])
    assert "no index has a project named sklearn" in str(info.value)
    assert "(the import name sklearn belongs to the package scikit-learn)" in str(info.value)
    with pytest.raises(ResolutionError, match=r"\(did you mean numpy\?\)"):
        run(["numpyy"])


def test_nested_error_shows_the_chain(run, fake_index) -> None:
    fake_index.add("outer", "1.0", requires=("inner",))
    fake_index.add("inner", "1.0", requires=("ghost",))
    with pytest.raises(
        ResolutionError,
        match=r"cannot satisfy ghost \(required by inner==1.0 <- "
        r"outer==1.0\)",
    ):
        run(["outer"])


def test_version_off_the_lock_comes_from_the_index_with_a_warning(run, fake_index) -> None:
    fake_index.add("six", "1.16.0", tag="py2.py3-none-any")
    closure = run(["six==1.16.0"])
    assert (closure.get("six").version, closure.get("six").source) == ("1.16.0", "pypi")
    assert closure.warnings == (
        f"six: using {index_label(fake_index.url)} 1.16.0 instead of the Pyodide "
        "distribution's 1.17.0 (==1.16.0 excludes it)",
    )


def test_first_index_with_the_project_wins(run, http_server, fake_index) -> None:
    from tests.fakeindex import FakeIndex

    second = FakeIndex(http_server, prefix="/extra")
    second.add("private-lib", "2.0")
    closure = run(["private-lib"], index_urls=[fake_index.url, second.url])
    assert closure.get("private-lib").index_url == second.url


def test_html_indexes_work(run, http_server) -> None:
    from tests.fakeindex import FakeIndex

    html_index = FakeIndex(http_server, prefix="/html", html=True)
    html_index.add("tabulate", "0.10.0")
    closure = run(["tabulate"], index_urls=[html_index.url])
    assert closure.get("tabulate").version == "0.10.0"


def test_direct_urls_are_rejected(run) -> None:
    with pytest.raises(ResolutionError, match="direct URL requirements are not supported"):
        run(["x @ https://example.org/x-1.0-py3-none-any.whl"])


def test_invalid_requirement_text(run, fake_index) -> None:
    with pytest.raises(ResolutionError, match="'numpy>>2' is not a valid requirement"):
        run(["numpy>>2"])
    # An invalid Requires-Dist line fails the build, as it fails micropip, rather than
    # dropping that dependency from the closure.
    fake_index.add("oldpkg", "0.3", requires=("pytz (>dev)",))
    fake_index.add("tui", "8.0", requires=("oldpkg",))
    with pytest.raises(ResolutionError) as info:
        run(["tui"])
    assert str(info.value).startswith(
        "oldpkg (required by tui==8.0): oldpkg 0.3 declares Requires-Dist 'pytz (>dev)', "
        "which is not a valid requirement (micropip rejects it too): "
    )


def test_unreachable_index_raises_http_error(run, http_server) -> None:
    http_server.route("/down/tabulate/", "", fail_times=99)
    with pytest.raises(HttpError):
        run(["tabulate"], index_urls=[http_server.url + "/down/"])


def test_resolution_is_deterministic(run, fake_index) -> None:
    fake_index.add("seaborn", "0.13.2", requires=("numpy", "pandas", "matplotlib"))
    fake_index.add("tabulate", "0.10.0")
    first = run(["seaborn", "tabulate"])
    second = run(["seaborn", "tabulate"])
    assert first == second
