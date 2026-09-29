"""The README is the user guide's front page: install, quick start, every command."""

import re
from pathlib import Path

from pyodidarian import cli

README = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")


def test_install_and_requirements() -> None:
    assert "pip install pyodidarian" in README
    assert "uv tool install pyodidarian" in README
    assert "Python 3.11 or newer" in README
    assert "## Quick start" in README


def test_every_command_is_in_the_table() -> None:
    for name in cli.cli.commands:
        assert re.search(rf"(?:`pyodidarian |/ `){re.escape(name)}\b", README), name


def test_it_points_at_the_docs_and_the_license() -> None:
    assert "https://coatless-wasm.github.io/pyodidarian/" in README
    assert "EXCEPTION.md" in README and "AGPL-3.0-only" in README


def test_readme_says_the_api_is_experimental() -> None:
    # handoffs/p5-decisions.json `api-maturity`: both tools say it; webrarian in its README
    # badge and NEWS (P5 Tasks 5 and 16). The README wraps lines, so compare on single spaces.
    text = " ".join(README.split())
    assert (
        "The API is experimental before 1.0: later releases may change it, with deprecation "
        "warnings where practical." in text
    )
