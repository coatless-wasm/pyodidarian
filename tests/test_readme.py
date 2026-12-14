"""The README is the project's front page: what it is, install, quick start, where to read on."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
RAW = "https://raw.githubusercontent.com/coatless-wasm/pyodidarian/main/"


def test_install_and_requirements() -> None:
    assert "pip install pyodidarian" in README
    assert "uv tool install pyodidarian" in README
    assert "Python 3.11 or newer" in README
    assert "## Quick start" in README


def test_it_is_a_front_page_and_not_the_manual() -> None:
    # The commands are in docs/commands.qmd (tests/test_docs.py checks them against the CLI),
    # and the development setup is in .github/CONTRIBUTING.md.
    assert "https://coatless-wasm.github.io/pyodidarian/commands.html" in README
    assert ".github/CONTRIBUTING.md" in README
    assert "## Development" not in README
    assert len(README.splitlines()) <= 90


def test_its_links_work_on_pypi() -> None:
    # PyPI renders this file with no repository around it, so a relative link leads nowhere.
    targets = re.findall(r"\]\(([^)]+)\)|(?:src|srcset|href)=\"([^\"]+)\"", README)
    assert targets
    assert all((a or b).startswith("https://") for a, b in targets)


def test_its_pictures_exist_in_both_schemes() -> None:
    shown = re.findall(r'(?:src|srcset)="([^"]+)"', README)
    assert [url.removeprefix(RAW) for url in shown] == [
        "docs/images/pyodidarian-logo-dark-animated.svg",
        "docs/images/pyodidarian-logo-light-animated.svg",
        "docs/images/hero-dark.svg",
        "docs/images/hero-light.svg",
    ]
    assert all((ROOT / url.removeprefix(RAW)).is_file() for url in shown)
    # PyPI keeps the <img> and drops the dark <source>, so every <img> needs its own alt text.
    assert all('alt="' in tag for tag in re.findall(r"<img[^>]+>", README))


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
