import io
import json
import zipfile
from pathlib import Path

import pytest

from pyodidarian.errors import ResolutionError
from pyodidarian.resolver.pyodide_lock import (
    load_pyodide_lock_file,
    parse_pyodide_lock,
    wheel_imports,
)

FIXTURE = Path(__file__).parent / "fixtures" / "pyodide-lock-314.0.8.json"


@pytest.fixture(scope="module")
def lock():
    return load_pyodide_lock_file(FIXTURE)


def test_info(lock) -> None:
    assert lock.abi == "2026_0"
    assert lock.platform == "emscripten_5_0_3"
    assert lock.info["python"] == "3.14.2"


def test_names_are_canonical(lock) -> None:
    core = lock.get("pydantic_core")
    assert core is not None
    assert core.name == "pydantic-core"
    assert core.display_name == "pydantic_core"
    assert lock.get("Pillow").name == "pillow"
    assert "pydantic-core" in lock.get("pydantic").depends


def test_closure_follows_depends(lock) -> None:
    names = [e.name for e in lock.closure(["pandas"])]
    assert names == ["pandas", "numpy", "python-dateutil", "six", "pytz"]


def test_closure_of_a_missing_name(lock) -> None:
    with pytest.raises(ResolutionError, match="not in the Pyodide distribution"):
        lock.closure(["not-a-package"])


def test_import_map(lock) -> None:
    m = lock.import_map()
    assert m["sklearn"] == "scikit-learn"
    assert m["PIL"] == "pillow"
    assert m["yaml"] == "pyyaml"
    assert m["bs4"] == "beautifulsoup4"


def test_malformed_lock() -> None:
    with pytest.raises(ResolutionError, match="malformed"):
        parse_pyodide_lock(json.dumps({"info": {}, "packages": {}}))
    with pytest.raises(ResolutionError, match="not valid JSON"):
        parse_pyodide_lock("{not json")
    with pytest.raises(ResolutionError, match="not valid JSON"):
        parse_pyodide_lock(b"\x80")


def test_wheel_imports() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in (
            "plotly/__init__.py",
            "plotly/io/_json.py",
            "_plotly_utils/basevalidators.py",
            "six.py",
            "_speedups.cpython-314-wasm32-emscripten.so",
            "LICENSE",
            "plotly-6.0.0.dist-info/METADATA",
            "plotly-6.0.0.data/data/share/x.js",
            "numpy.libs/libopenblas.so",
            "__pycache__/six.cpython-314.pyc",
            "not-an-identifier/x.py",
        ):
            zf.writestr(name, "")
    assert wheel_imports(buf.getvalue()) == ("_plotly_utils", "_speedups", "plotly", "six")
