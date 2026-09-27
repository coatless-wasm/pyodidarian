"""The vendored exlibris bundle was built against a Pyodide version bind() offers.

``tools/vendor-exlibris.sh`` records exlibris's npm ``pyodide`` version as
``pyodideVersion`` and refuses one that ``_data/pyodide-versions.json`` does not list; this
checks the bytes actually committed, on every platform.
"""

import json
from importlib import resources

from pyodidarian import engine

VENDOR = resources.files("pyodidarian") / "_vendor" / "exlibris"
# Vendored by the TypeScript-era script, before PROVENANCE.json recorded the Pyodide version.
# exlibris 37e1595's package.json pins the npm package "pyodide": "314.0.2".
LEGACY = {"37e15950ceb2aafde9037c26369ad7315359e350": "314.0.2"}


def test_vendored_exlibris_targets_a_tested_pyodide() -> None:
    provenance = json.loads((VENDOR / "PROVENANCE.json").read_text(encoding="utf-8"))
    recorded = provenance.get("pyodideVersion") or LEGACY.get(provenance["exlibrisCommit"])
    assert recorded, "PROVENANCE.json has no pyodideVersion; re-run tools/vendor-exlibris.sh"
    assert recorded in {v.version for v in engine.tested_versions()}
