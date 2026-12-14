"""The CI workflows keep the guarantees the release relies on (timeouts, the full matrix)."""

import re
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def steps(job: dict) -> list[str]:
    return [s.get("run", s.get("uses", "")) for s in job["steps"]]


# A full release tag or a commit sha. setup-uv publishes no floating major tags after v8, so
# `astral-sh/setup-uv@v10` fails every job at "Set up job" ("unable to find version v10").
PINNED_REF = re.compile(r"^v\d+\.\d+\.\d+$|^[0-9a-f]{40}$")


def uses(name: str, action: str) -> list[str]:
    """Every ``uses:`` ref of ``action`` in workflow ``name``, as ``job:ref``."""
    found = []
    for job_id, job in load(name)["jobs"].items():
        for step in job["steps"]:
            owner, _, ref = step.get("uses", "").partition("@")
            if owner == action:
                found.append(f"{job_id}:{ref}")
    return found


def test_every_job_has_a_timeout() -> None:
    for name in sorted(p.name for p in WORKFLOWS.glob("*.yml")):
        for job_id, job in load(name)["jobs"].items():
            assert 0 < job["timeout-minutes"] <= 30, f"{name}:{job_id}"


def test_ci_matrix_and_gates() -> None:
    jobs = load("ci.yml")["jobs"]
    matrix = jobs["test"]["strategy"]["matrix"]
    assert matrix["os"] == ["ubuntu-latest", "macos-latest", "windows-latest"]
    assert matrix["python"] == ["3.11", "3.12", "3.13", "3.14"]
    assert steps(jobs["lint"])[2:] == [
        "uv sync --locked",
        "uv run ruff check",
        "uv run ruff format --check",
        "uv run ty check src",
    ]
    assert "uv run coverage report" in steps(jobs["test"])
    assert load("ci.yml")["permissions"] == {"contents": "read"}


def test_setup_uv_is_pinned_to_a_release() -> None:
    refs = [
        f"{name}:{ref}"
        for name in sorted(p.name for p in WORKFLOWS.glob("*.yml"))
        for ref in uses(name, "astral-sh/setup-uv")
    ]
    assert refs, "no workflow sets up uv"
    for ref in refs:
        assert PINNED_REF.match(ref.rsplit(":", 1)[1]), f"{ref} is not vX.Y.Z or a commit sha"


def test_conformance_runs_weekly_and_on_resolver_changes() -> None:
    wf = load("conformance.yml")
    triggers = wf[True]  # PyYAML reads the bare key `on` as True
    assert triggers["schedule"][0]["cron"] == "17 6 * * 1"
    assert "src/pyodidarian/resolver/**" in triggers["pull_request"]["paths"]
    assert "uv run pytest -m micropip -v" in steps(wf["jobs"]["micropip"])


def test_ci_runs_every_release_check() -> None:
    jobs = load("ci.yml")["jobs"]
    assert {"lint", "test", "vendor", "build", "e2e", "browser"} <= set(jobs)
    assert "uv run pytest tests/test_package.py tests/test_provenance.py -q" in steps(
        jobs["vendor"]
    )
    build = steps(jobs["build"])
    assert "uv build" in build
    assert any(s.startswith("uvx twine@") and s.endswith("check --strict dist/*") for s in build)
    assert "uv run pytest -m e2e" in steps(jobs["e2e"])
    browser = jobs["browser"]
    assert browser["strategy"]["matrix"]["browser"] == ["chromium", "firefox", "webkit"]
    assert "uv run playwright install --with-deps ${{ matrix.browser }}" in steps(browser)
    assert "uv run pytest -m browser --browser ${{ matrix.browser }}" in steps(browser)


def test_release_uses_trusted_publishing_on_tags() -> None:
    wf = load("release.yml")
    assert wf[True] == {"push": {"tags": ["v*"]}}  # PyYAML reads `on:` as True
    assert wf["permissions"] == {"contents": "read"}
    build, publish = wf["jobs"]["build"], wf["jobs"]["publish"]
    assert "permissions" not in build
    assert any("GITHUB_REF_NAME" in s for s in steps(build))
    assert "uv run pytest -q" in steps(build)
    assert publish["needs"] == "build"
    assert publish["permissions"] == {"id-token": "write"}
    assert publish["environment"]["name"] == "pypi"
    assert uses("release.yml", "pypa/gh-action-pypi-publish") == ["publish:v1.14.2"]
    for step in publish["steps"]:
        assert "password" not in step.get("with", {})  # no API token: Trusted Publishing


def test_ci_builds_the_docs_site() -> None:
    docs = steps(load("ci.yml")["jobs"]["docs"])
    assert "uv sync --locked --group docs" in docs
    assert "uv run python tools/gen_docs_data.py --check" in docs
    # griffe comes with the docs group, so the reference check runs here instead of skipping.
    assert "uv run pytest tests/test_docs.py" in docs
    assert "uv run quartodoc build" in docs
    assert "quarto render docs" in docs


def test_pages_publishes_the_docs_from_main_only() -> None:
    wf = load("pages.yml")
    assert wf[True] == {"push": {"branches": ["main"]}, "workflow_dispatch": None}
    assert wf["permissions"] == {"contents": "read"}
    build, deploy = wf["jobs"]["build"], wf["jobs"]["deploy"]
    assert "permissions" not in build
    assert "uv sync --locked --group docs" in steps(build)
    assert "uv run python tools/gen_docs_data.py --check" in steps(build)
    assert "quarto render docs" in steps(build)
    upload = next(s for s in build["steps"] if "upload-pages-artifact" in s.get("uses", ""))
    assert upload["with"]["path"] == "docs/_site"
    assert deploy["needs"] == "build"
    assert deploy["permissions"] == {"pages": "write", "id-token": "write"}
    assert deploy["environment"]["name"] == "github-pages"
    assert uses("pages.yml", "actions/deploy-pages") == ["deploy:v5"]


def test_the_docs_site_carries_a_demo_built_by_this_checkout() -> None:
    # As webrarian's pkgdown workflow does: the data-analysis example, bound and published at
    # demo/. ci.yml builds it too, so a broken demo fails a pull request and not the deploy.
    for name, job_id in (("pages.yml", "build"), ("ci.yml", "docs")):
        runs = steps(load(name)["jobs"][job_id])
        demo = next(
            (i for i, run in enumerate(runs) if "collection-example data-analysis" in run), None
        )
        assert demo is not None, name
        assert "pyodidarian bind" in runs[demo], name
        assert "docs/_site/demo" in runs[demo], name
        assert demo > runs.index("quarto render docs"), name  # quarto empties docs/_site
