import json
from pathlib import Path

from pyodidarian import inventory, packages
from pyodidarian.bind import bind
from tests.sitekit import collection as make_collection


def test_diagnose_a_healthy_collection(tmp_path: Path, cached_lock) -> None:
    root = make_collection(
        tmp_path / "c", "project:\n  name: c\nfiles:\n  include: ['*.py']\n", {"a.py": ""}
    )
    bind(root)
    diagnosis = inventory.diagnose_collection(root)
    assert diagnosis.ok
    # Only the network is missing in the unit tests.
    assert {p.area for p in diagnosis.problems} == {"network"}
    assert len(diagnosis.problems) == 2


def test_diagnose_collects_every_problem(tmp_path: Path, cached_lock, capsys) -> None:
    root = make_collection(
        tmp_path / "c",
        "project:\n  name: c\npyodide:\n  version: 314.0.9\nfiles:\n  include: ['*.R']\n"
        "repl:\n  autorun: [x.py]\n  auto-run: [missing.py]\nbuild:\n  output-dir: docs\n",
        {"docs/mine.md": "x"},
    )
    diagnosis = inventory.diagnose_collection(root)
    assert not diagnosis.ok
    messages = [f"{p.severity} {p.area}: {p.message}" for p in diagnosis.problems]
    text = "\n".join(messages)
    assert "warning config: `repl.autorun` is not a pyodidarian setting" in text
    assert "warning files: files.include pattern '*.R' matches no file" in text
    assert "error files: `repl.auto-run` names missing.py" in text
    assert "error output: " in text and "was not written by pyodidarian" in text
    assert "warning engine: Pyodide 314.0.9 is not in the tested list" in text
    assert "warning lock: there is no pylock.pyodidarian.toml yet" in text
    assert "The Pyodide CDN could not be reached" in text
    assert "PyPI could not be reached" in text
    assert "error(s)" in capsys.readouterr().err
    assert repr(diagnosis).startswith("Diagnosis(ok=False,")


def test_diagnose_reports_missing_named_files(tmp_path: Path, cached_lock) -> None:
    # bind stops on each of these; with no lock yet, diagnose must still name them all.
    root = make_collection(
        tmp_path / "c",
        "project:\n  name: c\nbrand: nope.yml\nui:\n  custom-css: gone.css\n"
        "packages:\n  requirements-file: nope.txt\n  local: [./missing]\n",
    )
    diagnosis = inventory.diagnose_collection(root)
    assert not diagnosis.ok
    errors = [p.message for p in diagnosis.problems if p.severity == "error"]
    assert errors == [
        "`brand` names nope.yml, which does not exist",
        "`ui.custom-css` names gone.css, which does not exist",
        "`packages.requirements-file` names nope.txt, which does not exist",
        "`packages.local` names ./missing, which has no pyproject.toml or setup.py",
    ]
    assert all(p.area == "files" for p in diagnosis.problems if p.severity == "error")


def test_diagnose_a_stale_lock(tmp_path: Path, cached_lock) -> None:
    root = make_collection(tmp_path / "c", "project:\n  name: c\n")
    bind(root)
    (root / "_pyodidarian.yml").write_text(
        "project:\n  name: c\npackages:\n  requirements: [numpy]\n", encoding="utf-8"
    )
    lock = [p for p in inventory.diagnose_collection(root).problems if p.area == "lock"]
    assert len(lock) == 1 and "is out of date: the requirements" in lock[0].message


def test_diagnose_warns_when_a_locked_github_package_cannot_be_built(
    tmp_path: Path, cached_lock, http_server, monkeypatch
) -> None:
    # A GitHub package added after bind is not in the lock yet, so building it to check the
    # lock hits the (unrouted, here) GitHub API and fails; that is a warning, not a crash.
    monkeypatch.setattr(packages, "GITHUB_API", http_server.url)
    root = make_collection(tmp_path / "c", "project:\n  name: c\n")
    bind(root)
    (root / "_pyodidarian.yml").write_text(
        "project:\n  name: c\npackages:\n  github: [me/tool@v2]\n", encoding="utf-8"
    )
    lock = [p for p in inventory.diagnose_collection(root).problems if p.area == "lock"]
    assert len(lock) == 1
    assert lock[0].severity == "warning"
    assert "cannot check the lock without building the local and GitHub packages" in lock[0].message


def test_diagnose_an_invalid_config_still_checks_the_rest(tmp_path: Path, capsys) -> None:
    root = make_collection(tmp_path / "c", "project:\n  name: [not, a, string]\n")
    diagnosis = inventory.diagnose_collection(root)
    areas = [p.area for p in diagnosis.problems]
    assert areas[0] == "config" and "network" in areas


def test_diagnose_outside_a_collection(tmp_path: Path) -> None:
    diagnosis = inventory.diagnose_collection(tmp_path)
    assert not diagnosis.ok
    assert "is not inside a collection" in diagnosis.problems[0].message


def test_diagnose_notices_edited_vendor_files(monkeypatch, tmp_path: Path) -> None:
    vendor = tmp_path / "vendor"
    vendor.mkdir()
    (vendor / "exlibris-py.js").write_text("edited", encoding="utf-8")
    (vendor / "PROVENANCE.json").write_text(
        json.dumps({"files": {"exlibris-py.js": "0" * 64, "gone.css": "0" * 64}}), encoding="utf-8"
    )
    monkeypatch.setattr(inventory, "VENDOR", vendor)
    messages = [p.message for p in inventory.vendor_problems()]
    assert any("exlibris-py.js differs from PROVENANCE.json" in m for m in messages)
    assert any("gone.css is missing" in m for m in messages)
    monkeypatch.undo()
    assert inventory.vendor_problems() == []
