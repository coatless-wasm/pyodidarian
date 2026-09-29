"""Community files and commit identity (audit M63)."""

import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GITHUB = ROOT / ".github"
MAINTAINER = "James Balamuta"
MAINTAINER_EMAILS = {"james.balamuta@gmail.com", "coatless@users.noreply.github.com"}


def contact() -> str:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return project["authors"][0]["email"]


def test_the_code_of_conduct_and_security_policy_name_the_maintainer() -> None:
    conduct = (GITHUB / "CODE_OF_CONDUCT.md").read_text(encoding="utf-8")
    assert "Contributor Covenant" in conduct
    assert "version 2.1" in conduct
    assert contact() in conduct
    security = (GITHUB / "SECURITY.md").read_text(encoding="utf-8")
    assert "https://github.com/coatless-wasm/pyodidarian/security/advisories/new" in security
    assert contact() in security


def test_the_contribution_guide_names_the_checks_ci_runs() -> None:
    guide = (GITHUB / "CONTRIBUTING.md").read_text(encoding="utf-8")
    for command in (
        "uv run pytest",
        "uv run ruff check",
        "uv run ruff format --check",
        "uv run ty check src",
        "tools/vendor-exlibris.sh",
        "tools/gen_docs_data.py",
    ):
        assert command in guide, command


def test_the_maintainers_commits_have_one_name() -> None:
    # A shallow CI checkout may hold none of them; other authors are left alone.
    def git(*args: str) -> str:
        done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)
        return done.stdout.strip()

    if git("rev-parse", "--is-inside-work-tree") != "true":
        pytest.skip("not a git checkout")
    rows = [line.split("\t") for line in git("log", "--format=%aE%x09%aN").splitlines()]
    names = {name for email, name in rows if email in MAINTAINER_EMAILS}
    if git("rev-parse", "--is-shallow-repository") == "false":
        assert names
    assert names <= {MAINTAINER}
