from pathlib import Path

import pytest
from packaging.markers import Marker

from pyodidarian import engine
from pyodidarian.resolver.environment import target_environment
from pyodidarian.resolver.pyodide_lock import load_pyodide_lock_file

FIXTURE = Path(__file__).parent / "fixtures" / "pyodide-lock-314.0.8.json"


@pytest.fixture(scope="module")
def env():
    return target_environment(engine.select_version("314.0.8"), load_pyodide_lock_file(FIXTURE))


def test_markers_come_from_the_version_table_and_lock(env) -> None:
    m = env.markers
    assert m["python_full_version"] == "3.14.2"
    assert m["python_version"] == "3.14"
    assert m["sys_platform"] == "emscripten"
    assert m["platform_system"] == "Emscripten"
    assert m["platform_machine"] == "wasm32"
    assert m["platform_release"] == "5.0.3"
    assert m["os_name"] == "posix"
    assert m["implementation_name"] == "cpython"


@pytest.mark.parametrize(
    ("marker", "expected"),
    [
        ('sys_platform == "emscripten"', True),
        ('sys_platform == "linux"', False),
        ('python_version < "3.14"', False),
        ('python_full_version >= "3.14.1"', True),
        ('platform_machine == "wasm32" and os_name == "posix"', True),
    ],
)
def test_marker_evaluation(env, marker: str, expected: bool) -> None:
    assert env.marker_ok(Marker(marker)) is expected


def test_extras_in_markers(env) -> None:
    m = Marker('extra == "socks"')
    assert not env.marker_ok(m)
    assert env.marker_ok(m, frozenset({"socks"}))
    assert env.marker_ok(None)


@pytest.mark.parametrize(
    ("filename", "compatible"),
    [
        ("tabulate-0.10.0-py3-none-any.whl", True),
        ("six-1.17.0-py2.py3-none-any.whl", True),
        ("numpy-2.4.6-cp314-cp314-pyemscripten_2026_0_wasm32.whl", True),
        ("x-1.0-cp314-cp314-pyodide_2026_0_wasm32.whl", True),
        ("x-1.0-cp312-abi3-pyemscripten_2026_0_wasm32.whl", True),
        ("x-1.0-cp314-cp314-pyemscripten_2025_0_wasm32.whl", False),
        ("x-1.0-cp313-cp313-pyemscripten_2026_0_wasm32.whl", False),
        ("numba-0.67.0-cp314-cp314-manylinux_2_28_x86_64.whl", False),
        ("x-1.0-py2-none-any.whl", False),
        ("not-a-wheel.tar.gz", False),
    ],
)
def test_wheel_compatibility(env, filename: str, compatible: bool) -> None:
    assert (env.wheel_priority(filename) is not None) is compatible


def test_platform_wheels_rank_above_pure_ones(env) -> None:
    compiled = env.wheel_priority("x-1.0-cp314-cp314-pyemscripten_2026_0_wasm32.whl")
    pure = env.wheel_priority("x-1.0-py3-none-any.whl")
    assert compiled is not None and pure is not None and compiled < pure
    assert env.best_platform_tag == "cp314-pyemscripten_2026_0_wasm32"
