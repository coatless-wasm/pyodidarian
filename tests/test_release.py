"""What the release depends on that no workflow test covers."""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_wheel_carries_the_exlibris_notices() -> None:
    # M37: the vendored bundle's third-party notices and its runtime exception travel in the
    # wheel's metadata, next to pyodidarian's own licence and output exception.
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["license"] == "AGPL-3.0-only"
    assert project["license-files"] == [
        "LICENSE",
        "EXCEPTION.md",
        "src/pyodidarian/_vendor/exlibris/EXCEPTION.md",
        "src/pyodidarian/_vendor/exlibris/THIRD-PARTY-py.md",
    ]
    assert project["scripts"] == {"pyodidarian": "pyodidarian.cli:main"}
