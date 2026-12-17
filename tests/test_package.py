import hashlib
import json
import socket
import tomllib
from importlib import resources
from pathlib import Path

import pytest

import pyodidarian

ROOT = Path(__file__).resolve().parents[1]
VENDOR = resources.files("pyodidarian") / "_vendor" / "exlibris"


def test_version() -> None:
    assert pyodidarian.__version__ == "0.1.2"


def test_package_metadata_names_the_maintainer() -> None:
    # One identity in every repository (parent spec, decisions of 2026-09-25).
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["authors"] == [{"name": "James Balamuta", "email": "james.balamuta@gmail.com"}]


def test_vendored_bytes_match_provenance() -> None:
    provenance = json.loads((VENDOR / "PROVENANCE.json").read_text(encoding="utf-8"))
    assert provenance["files"], "PROVENANCE.json lists no files"
    for name, digest in provenance["files"].items():
        data = (VENDOR / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, f"{name} differs from PROVENANCE.json"


def test_hashed_bytes_keep_their_line_endings_on_checkout() -> None:
    # Windows runners check out with core.autocrlf=true; converting the vendored bundle or
    # the lock fixture to CRLF would break the sha256s recorded for them.
    rules = (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert "src/pyodidarian/_vendor/** -text" in rules
    assert "tests/fixtures/** -text" in rules


def test_host_page_is_vendored_with_the_bundle() -> None:
    host = (VENDOR / "host.html").read_text(encoding="utf-8")
    assert '<script type="module" src="./exlibris-py.js"></script>' in host


def test_output_exception_ships_with_the_license() -> None:
    text = (ROOT / "EXCEPTION.md").read_text(encoding="utf-8")
    assert "section 7 (output exception)" in text
    assert "not covered by the GNU AGPL merely because pyodidarian produced them" in text
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in license_text.splitlines()[0]


def test_the_typescript_tool_is_gone() -> None:
    for leftover in ("package.json", "build.ts", "server.js", "pyodide-offline.json", "vendor"):
        assert not (ROOT / leftover).exists(), leftover


def test_unit_tests_cannot_reach_the_network() -> None:
    with pytest.raises(socket.gaierror, match="network disabled"):
        socket.getaddrinfo("pypi.org", 443)
