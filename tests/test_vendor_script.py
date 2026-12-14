import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "vendor-exlibris.sh"
pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or not shutil.which("bash") or not shutil.which("git"),
    reason="the vendoring script is a maintainer tool that needs bash and git",
)

PACKAGE_JSON = (
    '{{\n  "name": "@coatless-wasm/exlibris",\n  "version": "0.1.0",\n'
    '  "devDependencies": {{\n    "pyodide": "{pyodide}",\n    "tsx": "^4.8.2"\n  }}\n}}\n'
)
# A built exlibris >= P1: its build puts the bundles, the notices, LICENSE and EXCEPTION.md
# into dist/.
FILES = {
    "dist/exlibris-py.js": "console.log('py');\n",
    "dist/exlibris-py.css": ":root{}\n",
    "dist/THIRD-PARTY-py.md": "# Third-party notices\n",
    "dist/LICENSE": "GNU AFFERO GENERAL PUBLIC LICENSE\n",
    "dist/EXCEPTION.md": "Additional permission under GNU AGPL version 3 section 7\n",
    "src/core/viewer-config.schema.json": '{"$id": "viewer-config"}\n',
    "package.json": PACKAGE_JSON.format(pyodide="314.0.8"),
    "package-lock.json": '{\n  "name": "@coatless-wasm/exlibris",\n  "lockfileVersion": 3\n}\n',
    ".gitignore": "node_modules/\n",
}
# Stands in for npm in the default mode: `npm ci` installs the pyodide package and
# `npm run build` writes dist/, in the temp tree the script builds in.
FAKE_NPM = """#!/usr/bin/env bash
set -euo pipefail
case "$*" in
  ci)
    mkdir -p node_modules/pyodide
    cat > node_modules/pyodide/package.json <<'JSON'
{
  "name": "pyodide",
  "version": "314.0.2"
}
JSON
    ;;
  "run build")
    for name in exlibris-py.js exlibris-py.css THIRD-PARTY-py.md LICENSE EXCEPTION.md; do
      echo "$name, built by npm run build" > "dist/$name"
    done
    ;;
  *) echo "unexpected: npm $*" >&2; exit 1 ;;
esac
"""


def git(cwd: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.org",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.org",
    }
    return subprocess.run(
        ["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True
    ).stdout.strip()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def exlibris(tmp_path: Path) -> Path:
    repo = tmp_path / "exlibris"
    for rel, text in FILES.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    git(repo, "tag", "v0.1.0")
    return repo


def run(
    exlibris: Path,
    dest: Path,
    *args: str,
    ref: str | None = None,
    from_dist: bool = True,
    bin_dir: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    # A VENDOR_EXLIBRIS_REF exported in the developer's shell must not leak into the tests.
    env = {k: v for k, v in os.environ.items() if k != "VENDOR_EXLIBRIS_REF"}
    env["PYODIDARIAN_VENDOR_DIR"] = str(dest)
    if ref is not None:
        env["VENDOR_EXLIBRIS_REF"] = ref
    if bin_dir is not None:  # commands found there first (a fake npm)
        env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    mode = ["--from-dist"] if from_dist else []
    return subprocess.run(
        ["bash", str(SCRIPT), *mode, *args, str(exlibris)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_vendors_every_file_and_records_provenance(exlibris: Path, tmp_path: Path) -> None:
    dest = tmp_path / "vendor"
    result = run(exlibris, dest)
    assert result.returncode == 0, result.stderr
    names = [
        "exlibris-py.js",
        "exlibris-py.css",
        "THIRD-PARTY-py.md",
        "viewer-config.schema.json",
        "LICENSE",
        "EXCEPTION.md",
    ]
    provenance = json.loads((dest / "PROVENANCE.json").read_text(encoding="utf-8"))
    # The core schema webrarian's PROVENANCE.json shares, with pyodideVersion as the one
    # engine-client field.
    assert list(provenance) == [
        "exlibrisCommit",
        "exlibrisRef",
        "exlibrisVersion",
        "exlibrisDirty",
        "pyodideVersion",
        "vendoredAt",
        "files",
        "sources",
    ]
    assert provenance["exlibrisCommit"] == git(exlibris, "rev-parse", "HEAD")
    assert provenance["exlibrisRef"] == "v0.1.0"
    assert provenance["exlibrisVersion"] == "0.1.0"
    assert provenance["exlibrisDirty"] is False
    assert provenance["pyodideVersion"] == "314.0.8"
    assert list(provenance["files"]) == names
    for name in names:
        assert provenance["files"][name] == sha256(dest / name)
    assert provenance["sources"] == {
        "THIRD-PARTY-py.md": sha256(exlibris / "dist" / "THIRD-PARTY-py.md"),
        "EXCEPTION.md": sha256(exlibris / "dist" / "EXCEPTION.md"),
    }


def test_the_recorded_ref_can_be_named(exlibris: Path, tmp_path: Path) -> None:
    # Pinned at a commit, the script would record the checkout's tag or branch; the caller
    # names the ref it pinned instead (P1's release-wave), as with webrarian's script.
    dest = tmp_path / "vendor"
    result = run(exlibris, dest, ref="release-wave")
    assert result.returncode == 0, result.stderr
    provenance = json.loads((dest / "PROVENANCE.json").read_text(encoding="utf-8"))
    assert provenance["exlibrisRef"] == "release-wave"
    assert provenance["exlibrisCommit"] == git(exlibris, "rev-parse", "HEAD")


def test_default_mode_builds_the_ref_in_a_clean_tree(exlibris: Path, tmp_path: Path) -> None:
    # What P6b Task 1 and P7 run: `git archive` of the ref into a temp tree, `npm ci` and
    # `npm run build` there, so neither later commits nor the checkout's working tree count.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "npm").write_text(FAKE_NPM, encoding="utf-8")
    (bin_dir / "npm").chmod(0o755)
    tagged = git(exlibris, "rev-parse", "v0.1.0^{commit}")
    git(exlibris, "commit", "-q", "--allow-empty", "-m", "after the tag")
    schema = exlibris / "src" / "core" / "viewer-config.schema.json"
    schema.write_text('{"$id": "uncommitted"}\n', encoding="utf-8")
    dest = tmp_path / "vendor"
    result = run(exlibris, dest, "--ref", "v0.1.0", from_dist=False, bin_dir=bin_dir)
    assert result.returncode == 0, result.stderr
    provenance = json.loads((dest / "PROVENANCE.json").read_text(encoding="utf-8"))
    assert provenance["exlibrisCommit"] == tagged
    assert provenance["exlibrisRef"] == "v0.1.0"
    assert provenance["exlibrisDirty"] is False
    assert provenance["pyodideVersion"] == "314.0.2"  # what `npm ci` installed, not the pin
    built = (dest / "exlibris-py.js").read_text(encoding="utf-8")
    assert built == "exlibris-py.js, built by npm run build\n"
    assert (dest / "viewer-config.schema.json").read_text(encoding="utf-8") == (
        FILES["src/core/viewer-config.schema.json"]
    )


def test_ref_and_from_dist_cannot_be_combined(exlibris: Path, tmp_path: Path) -> None:
    # --from-dist copies the build of the checked-out commit, so a --ref would be ignored and
    # that commit recorded under the ref's name; in webrarian's script --ref always builds.
    result = run(exlibris, tmp_path / "v", "--ref", "v0.1.0")
    assert result.returncode == 2
    assert "--ref and --from-dist cannot be combined" in result.stderr
    assert not (tmp_path / "v").exists()


def test_refuses_a_dirty_tree_unless_allowed(exlibris: Path, tmp_path: Path) -> None:
    (exlibris / "dist" / "exlibris-py.js").write_text("changed\n", encoding="utf-8")
    refused = run(exlibris, tmp_path / "v1")
    assert refused.returncode == 1
    assert "uncommitted changes" in refused.stderr
    allowed = run(exlibris, tmp_path / "v2", "--allow-dirty")
    assert allowed.returncode == 0
    assert json.loads((tmp_path / "v2" / "PROVENANCE.json").read_text())["exlibrisDirty"] is True
    # The default mode builds a clean `git archive` of the ref, so the flag would do nothing
    # there (webrarian's bare mode copies the checkout's dist/): it is refused, not ignored.
    ignored = run(exlibris, tmp_path / "v3", "--allow-dirty", from_dist=False)
    assert ignored.returncode == 2
    assert "--allow-dirty applies only with --from-dist" in ignored.stderr
    assert not (tmp_path / "v3").exists()


def test_refuses_a_tree_without_the_notices(exlibris: Path, tmp_path: Path) -> None:
    (exlibris / "dist" / "THIRD-PARTY-py.md").unlink()
    git(exlibris, "commit", "-qam", "drop notices")
    result = run(exlibris, tmp_path / "v")
    assert result.returncode == 1
    assert "THIRD-PARTY-py.md not found" in result.stderr


def test_refuses_a_pyodide_the_version_table_does_not_list(exlibris: Path, tmp_path: Path) -> None:
    (exlibris / "package.json").write_text(PACKAGE_JSON.format(pyodide="399.0.0"), encoding="utf-8")
    git(exlibris, "commit", "-qam", "bump pyodide")
    result = run(exlibris, tmp_path / "v")
    assert result.returncode == 1
    assert "built against Pyodide 399.0.0" in result.stderr
    assert "pyodide-versions.json does not list" in result.stderr
    assert not (tmp_path / "v" / "PROVENANCE.json").exists()


def test_the_installed_pyodide_package_wins(exlibris: Path, tmp_path: Path) -> None:
    installed = exlibris / "node_modules" / "pyodide" / "package.json"
    installed.parent.mkdir(parents=True)
    installed.write_text('{\n  "name": "pyodide",\n  "version": "314.0.2"\n}\n', encoding="utf-8")
    result = run(exlibris, tmp_path / "v")
    assert result.returncode == 0, result.stderr
    provenance = json.loads((tmp_path / "v" / "PROVENANCE.json").read_text(encoding="utf-8"))
    assert provenance["pyodideVersion"] == "314.0.2"
