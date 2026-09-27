"""The resolver against real micropip (run: ``uv run pytest -m micropip``).

Needs node, npm and network. ``tests/conformance/`` pins the npm ``pyodide`` package at the
default Pyodide version; ``run_one.mjs`` installs each scenario with micropip in a fresh
interpreter and reports the closure. Our resolver must agree on success/failure and on every
(name, version, source, wheel file, sha256).
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from packaging.utils import canonicalize_name

from pyodidarian import engine
from pyodidarian.errors import ResolutionError
from pyodidarian.resolver.environment import target_environment
from pyodidarian.resolver.index import IndexClient
from pyodidarian.resolver.pyodide_lock import parse_pyodide_lock
from pyodidarian.resolver.resolve import resolve

pytestmark = pytest.mark.micropip
HARNESS = Path(__file__).parent / "conformance"

SCENARIOS = {
    "S1-dist-only": ["numpy", "pandas", "matplotlib"],
    "S2-pure-pypi": ["tabulate", "humanize"],
    "S3-pypi-on-dist": ["seaborn"],
    "S4-pypi-mixed-deep": ["plotnine"],
    "S5-markers-extras": ["httpx", "pydantic", "jsonschema[format-nongpl]"],
    "S6-unavailable": ["numba"],
    "S7-conflict": ["pandas<2"],
    "S8-pin": ["tabulate==0.9.0", "humanize<4"],
    "X1-index-extras": ["tabulate[widechars]"],
    "X2-greedy-conflict": ["mizani==0.13.0", "plotnine"],
    "X3-pin-off-the-lock": ["six==1.16.0"],
    "X4-yanked-only": ["importlib-metadata==4.7.0"],
    "X5-requires-python": ["dataclasses"],
    "X6-unknown-extra": ["tabulate[nope]"],
    # markdown-it-py is selected plain first; textual's markdown-it-py[linkify] comes later
    # and micropip drops its extras ("already satisfied"): no linkify-it-py.
    "X7-late-extra": ["markdown-it-py", "textual"],
}


@pytest.fixture(scope="session")
def harness() -> Path:
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node or not npm:
        pytest.skip("the micropip harness needs node and npm")
    if not (HARNESS / "node_modules" / "pyodide").is_dir():
        subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=HARNESS, check=True)
    return HARNESS


def pinned_version(harness: Path) -> str:
    package = json.loads((harness / "node_modules" / "pyodide" / "package.json").read_text())
    return package["version"]


def test_harness_pins_the_default_pyodide(harness: Path) -> None:
    assert pinned_version(harness) == engine.default_version().version


def micropip_truth(harness: Path, requirements: list[str]) -> dict:
    node = shutil.which("node")
    assert node is not None
    out = subprocess.run(
        [node, str(harness / "run_one.mjs"), json.dumps(requirements)],
        capture_output=True,
        text=True,
        timeout=600,
        check=True,
    ).stdout
    line = next(ln for ln in reversed(out.splitlines()) if ln.startswith("RESULT "))
    return json.loads(line.removeprefix("RESULT "))


@pytest.mark.parametrize("scenario", list(SCENARIOS))
def test_matches_micropip(harness: Path, scenario: str) -> None:
    requirements = SCENARIOS[scenario]
    truth = micropip_truth(harness, requirements)
    assert not truth["error"].startswith("HARNESS"), truth["error"]
    lock_path = harness / "node_modules" / "pyodide" / "pyodide-lock.json"
    lock = parse_pyodide_lock(lock_path.read_bytes())
    env = target_environment(engine.select_version(pinned_version(harness)), lock)
    try:
        closure = resolve(requirements, env=env, lock=lock, index=IndexClient())
        ok, ours, error = (
            True,
            {(e.name, e.version, e.source, e.file_name, e.sha256) for e in closure},
            "",
        )
    except ResolutionError as err:
        ok, ours, error = False, set(), str(err)
    assert ok == truth["ok"], f"micropip: {truth['error']!r}; pyodidarian: {error!r}"
    theirs = {
        (str(canonicalize_name(c["name"])), c["version"], c["source"], c["file"], c["sha256"])
        for c in truth["closure"]
    }
    if ok:
        assert ours == theirs
