"""bind() every included example, online and offline, and check what it emits against the
vendored viewer-config schema (M72). Needs the network: run with `uv run pytest -m e2e`."""

from __future__ import annotations

import json
import runpy
from importlib import resources
from pathlib import Path

import jsonschema
import pytest

from pyodidarian import collection_example
from pyodidarian.bind import bind
from pyodidarian.collection import _examples
from tests.sitekit import page_config

pytestmark = pytest.mark.e2e
SCHEMA = json.loads(
    (resources.files("pyodidarian") / "_vendor/exlibris/viewer-config.schema.json").read_text(
        encoding="utf-8"
    )
)
EXAMPLES = sorted(_examples())


def test_every_spec_example_ships() -> None:
    assert EXAMPLES == ["basic", "branded", "data-analysis", "local-package", "mirror", "offline"]


@pytest.mark.parametrize("offline", [False, True], ids=["online", "offline"])
@pytest.mark.parametrize("name", EXAMPLES)
def test_example_builds_a_valid_site(name: str, offline: bool, tmp_path: Path) -> None:
    root = collection_example(name, tmp_path / name)
    result = bind(root, offline=offline)
    site = result.output
    config = page_config(site)
    jsonschema.Draft202012Validator(SCHEMA).validate(config)
    assert result.offline is offline and config["offline"] is offline
    assert (site / "LICENSES/pyodide.md").is_file()
    assert (site / "LICENSES/pyodidarian.md").is_file()
    if offline:
        lock = json.loads((site / "pyodide/314.0.8/pyodide-lock.json").read_text("utf-8"))
        for entry in lock["packages"].values():
            assert (site / "pyodide/314.0.8" / entry["file_name"]).resolve().is_file()
        assert config["engine-base-url"] == "./pyodide/314.0.8/"
    # A second bind reuses the lock it wrote.
    assert bind(root, offline=offline, locked=True).lock_updated is False


def test_mirror_example_builds_a_mirror(tmp_path: Path) -> None:
    """Runs the included make_mirror.py itself (not a copy of its two lines), so a regression
    in the script (a wrong attribute, a wrong path) fails this test too."""
    root = collection_example("mirror", tmp_path / "mirror")
    runpy.run_path(str(root / "make_mirror.py"), run_name="__main__")
    output = root / "mirror"
    config = page_config(output)
    jsonschema.Draft202012Validator(SCHEMA).validate(config)
    assert config["offline"] is True
    assert (output / "simple/tabulate/index.html").is_file()
    lock = json.loads((output / "pyodide/314.0.8/pyodide-lock.json").read_text("utf-8"))
    assert set(lock["packages"]) >= {"micropip", "numpy", "tabulate"}
