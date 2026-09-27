"""One Pyodide version everywhere: the harness must pin the default version."""

import json
from pathlib import Path

from pyodidarian import engine

HARNESS = Path(__file__).parent / "conformance"


def test_harness_pins_the_default_pyodide_version() -> None:
    package = json.loads((HARNESS / "package.json").read_text(encoding="utf-8"))
    assert package["dependencies"]["pyodide"] == engine.default_version().version
    lock = json.loads((HARNESS / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["packages"]["node_modules/pyodide"]["version"] == engine.default_version().version
