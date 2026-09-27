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
