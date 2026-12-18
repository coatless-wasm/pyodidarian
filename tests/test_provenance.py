"""The vendored exlibris bundle is the one the pin names, built against a Pyodide version
bind() offers, and new enough for the viewer config pyodidarian writes.

``tools/vendor-exlibris.sh`` records exlibris's npm ``pyodide`` version as
``pyodideVersion`` and refuses one that ``_data/pyodide-versions.json`` does not list; this
checks the bytes actually committed, on every platform.
"""

import json
import re
from importlib import resources
from pathlib import Path

from pyodidarian import engine

ROOT = Path(__file__).resolve().parents[1]
VENDOR = resources.files("pyodidarian") / "_vendor" / "exlibris"
PROVENANCE = json.loads((VENDOR / "PROVENANCE.json").read_text(encoding="utf-8"))


def test_vendored_exlibris_targets_a_tested_pyodide() -> None:
    recorded = PROVENANCE.get("pyodideVersion")
    assert recorded, "PROVENANCE.json has no pyodideVersion; re-run tools/vendor-exlibris.sh"
    assert recorded in {v.version for v in engine.tested_versions()}


def test_the_script_pins_what_is_vendored() -> None:
    # Re-running tools/vendor-exlibris.sh with no --ref must reproduce these bytes.
    script = (ROOT / "tools" / "vendor-exlibris.sh").read_text(encoding="utf-8")
    pin = re.search(r'^DEFAULT_REF="([^"]+)"$', script, re.MULTILINE)
    assert pin, "tools/vendor-exlibris.sh has no DEFAULT_REF"
    assert pin.group(1) in (PROVENANCE["exlibrisCommit"], PROVENANCE["exlibrisRef"])
    assert PROVENANCE["exlibrisDirty"] is False


def test_provenance_has_the_shared_core_schema() -> None:
    # The keys webrarian's PROVENANCE.json has too (parent spec, "Vendoring scripts"), with
    # pyodideVersion as the one engine-client key (webrarian's is webrClientVersion).
    assert set(PROVENANCE) == {
        "exlibrisCommit",
        "exlibrisRef",
        "exlibrisVersion",
        "exlibrisDirty",
        "pyodideVersion",
        "vendoredAt",
        "files",
        "sources",
    }
    assert set(PROVENANCE["sources"]) == {"THIRD-PARTY-py.md", "EXCEPTION.md"}


def test_every_file_the_release_needs_is_vendored() -> None:
    assert set(PROVENANCE["files"]) == {
        "exlibris-py.js",
        "exlibris-py.css",
        "THIRD-PARTY-py.md",
        "viewer-config.schema.json",
        "LICENSE",
        "EXCEPTION.md",
    }


def test_the_bundle_speaks_the_share_links_contract() -> None:
    schema = json.loads((VENDOR / "viewer-config.schema.json").read_text(encoding="utf-8"))
    assert schema["properties"]["share-links"] == {"enum": ["open", "fixed", "off"]}
    # Strict offline sites (parent spec, "Offline sites and share links"): both drivers
    # honor this key, so bind() and collection_mirror() may write it.
    assert schema["properties"]["offline"] == {"type": "boolean"}
    assert "__VIEWER_ALLOW_URL_OVERRIDE__" not in (VENDOR / "exlibris-py.js").read_text(
        encoding="utf-8"
    )


def test_the_third_party_notices_cover_nested_code() -> None:
    # jszip.min.js carries lie, immediate, setimmediate and pako 1.x inside it, and the
    # terminal carries Fabrice Bellard's notice; exlibris's generator appends their notices
    # under this heading (P1 Task 15's NESTED_HEADING, recorded in P1 Task 19's handoff as
    # interfaces.nestedNotices.heading), and every site's LICENSES/THIRD-PARTY-py.md is this
    # file. pako 2.x is a direct dependency, so pako is looked for after the heading only.
    heading = "\n## Code nested inside bundled packages\n"
    notices = (VENDOR / "THIRD-PARTY-py.md").read_text(encoding="utf-8")
    assert heading in notices
    nested = notices.split(heading, 1)[1]
    for name in ("pako", "setimmediate", "Bellard"):
        assert name in nested, name


def test_the_vendored_exlibris_is_the_0_1_8_release() -> None:
    # The release vendors the exlibris tag, not a branch commit (parent spec, P7).
    assert PROVENANCE["exlibrisRef"] == "v0.1.8"
    assert PROVENANCE["exlibrisVersion"] == "0.1.8"
    assert re.fullmatch(r"[0-9a-f]{40}", PROVENANCE["exlibrisCommit"])
    banner = (VENDOR / "exlibris-py.js").read_text(encoding="utf-8")[:200]
    assert "exlibris 0.1.8" in banner
    schema = json.loads((VENDOR / "viewer-config.schema.json").read_text(encoding="utf-8"))
    assert schema["properties"]["persist-edits"]["type"] == "boolean"
    assert schema["properties"]["offline"]["type"] == "boolean"
    assert schema["properties"]["theme"]["enum"] == ["auto", "light", "dark"]
    # exlibris's generator appends the notices of the code nested inside jszip.min.js,
    # Bellard's xterm notice (parent spec, decisions of 2026-09-25) and the Visual Studio Code
    # scrollbar inside xterm.js 6, which the metafile misses.
    notices = (VENDOR / "THIRD-PARTY-py.md").read_text(encoding="utf-8")
    for name in (
        "lie",
        "immediate",
        "setimmediate",
        "pako",
        "Bellard",
        "Visual Studio Code",
        "Microsoft Corporation",
    ):
        assert re.search(rf"\b{name}\b", notices), name
