import codecs
import json
from pathlib import Path

import pytest

from pyodidarian import detect
from pyodidarian.errors import ConfigError
from pyodidarian.resolver.pyodide_lock import load_pyodide_lock_file

FIXTURE = Path(__file__).parent / "fixtures" / "pyodide-lock-314.0.7.json"


@pytest.fixture(scope="module")
def lock():
    return load_pyodide_lock_file(FIXTURE)


def write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return root


def test_requirements_file_forms(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "requirements.txt": (
                "# comment\n\nnumpy>=2  # inline comment\n"
                "tabulate==0.9.0 \\\n    --hash=sha256:aaaa \\\n    --hash=sha256:bbbb\n"
                'pywin32; sys_platform == "win32"\n-r more.txt\n'
            ),
            "more.txt": "﻿humanize\n",
        },
    )
    assert detect.parse_requirements_file(tmp_path / "requirements.txt") == [
        "numpy>=2",
        "tabulate==0.9.0",
        'pywin32; sys_platform == "win32"',
        "humanize",
    ]


FROZEN = "numpy==1.26.4\r\ntabulate==0.9.0\r\n"
PINS = ["numpy==1.26.4", "tabulate==0.9.0"]


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        # Windows PowerShell 5.1 writes `pip freeze > requirements.txt` as UTF-16 LE with a
        # byte-order mark and CRLF line endings; pip reads it, and so must we.
        pytest.param(codecs.BOM_UTF16_LE + FROZEN.encode("utf-16-le"), PINS, id="utf-16"),
        pytest.param(FROZEN.replace("\r\n", "\n").encode("utf-8-sig"), PINS, id="utf-8-sig"),
        pytest.param("# café\nnumpy\n".encode("cp1252"), None, id="cp1252"),
    ],
)
def test_requirements_file_encodings(
    tmp_path: Path, capsys, data: bytes, expected: list[str] | None
) -> None:
    path = tmp_path / "requirements.txt"
    path.write_bytes(data)
    if expected is not None:
        assert detect.parse_requirements_file(path) == expected
        return
    # Neither UTF-8 nor marked (cp1252's é is byte 5): an error naming the file, and during
    # detection a warning.
    message = "requirements.txt is not UTF-8 or UTF-16 text (byte 5); save it as UTF-8"
    with pytest.raises(ConfigError) as info:
        detect.parse_requirements_file(path)
    assert message in str(info.value)
    assert detect.parse_requirements_file(path, strict=False) == []
    assert f"{message}; skipped" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("line", "hint"),
    [
        ("--index-url https://x/simple", "packages.index-urls"),
        ("-e ./mypkg", "packages.local or packages.github"),
    ],
)
def test_requirements_file_options_point_at_settings(tmp_path: Path, line: str, hint: str) -> None:
    write(tmp_path, {"requirements.txt": f"numpy\n{line}\n"})
    with pytest.raises(ConfigError, match=f"line 2: pip option .* use {hint}"):
        detect.parse_requirements_file(tmp_path / "requirements.txt")


def test_requirements_file_errors(tmp_path: Path) -> None:
    write(tmp_path, {"bad.txt": "numpy>>2\n", "url.txt": "x @ https://e.org/x.whl\n"})
    with pytest.raises(ConfigError, match="bad.txt line 1: 'numpy>>2' is not a valid"):
        detect.parse_requirements_file(tmp_path / "bad.txt")
    with pytest.raises(ConfigError, match="direct URL requirements are not supported"):
        detect.parse_requirements_file(tmp_path / "url.txt")
    with pytest.raises(ConfigError, match="does not exist"):
        detect.parse_requirements_file(tmp_path / "missing.txt")


def test_requirements_file_include_cycles_stop(tmp_path: Path) -> None:
    write(tmp_path, {"a.txt": "numpy\n-r b.txt\n", "b.txt": "pandas\n-r a.txt\n"})
    assert detect.parse_requirements_file(tmp_path / "a.txt") == ["numpy", "pandas"]


def test_pyproject_dependencies(tmp_path: Path) -> None:
    write(tmp_path, {"pyproject.toml": '[project]\nname = "x"\ndependencies = ["attrs>=23"]\n'})
    assert detect.pyproject_dependencies(tmp_path / "pyproject.toml") == ["attrs>=23"]
    write(tmp_path, {"broken.toml": "[project\n"})
    assert detect.pyproject_dependencies(tmp_path / "broken.toml") == []


def test_scan_imports_skips_guarded_and_relative_imports() -> None:
    source = (
        "import os, numpy.linalg\nfrom pandas import DataFrame\nfrom . import sibling\n"
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n    import mypy_extensions\nelse:\n    import attrs\n"
        "try:\n    import ujson as json\nexcept ImportError:\n    import json\n"
        "def f():\n    import scipy\n"
    )
    assert detect.scan_imports(source) == [
        "os",
        "numpy",
        "pandas",
        "typing",
        "attrs",
        "json",
        "scipy",
    ]


def test_scan_imports_survives_a_syntax_error(capsys) -> None:
    assert detect.scan_imports("print 'python 2'\n", name="old.py") == []
    assert "could not parse old.py (line 1)" in capsys.readouterr().err


def test_package_for_import(lock) -> None:
    assert detect.package_for_import("sklearn", lock) == "scikit-learn"
    assert detect.package_for_import("PIL", lock) == "pillow"
    assert detect.package_for_import("tabulate", lock) == "tabulate"
    assert detect.package_for_import("cv2", None) == "opencv-python"
    assert detect.package_for_import("Some_Thing", None) == "some-thing"


def test_detect_requirements_end_to_end(tmp_path: Path, lock) -> None:
    notebook = {
        "nbformat": 4,
        "cells": [{"cell_type": "code", "source": "%matplotlib inline\nimport seaborn as sns"}],
    }
    write(
        tmp_path,
        {
            "requirements.txt": "tabulate==0.9.0\n",
            "pyproject.toml": (
                '[project]\nname = "demo"\ndependencies = ["attrs>=23", "tabulate"]\n'
            ),
            "app.py": (
                "import sys, json, js, pyodide, micropip, annotationlib\n"
                "import sklearn, PIL.Image, yaml\nimport helpers\nfrom tabulate import tabulate\n"
                "import _speedups\n"
            ),
            "helpers.py": "﻿import numpy\n",
            "analysis.ipynb": json.dumps(notebook),
            ".venv/lib/site.py": "import should_not_be_seen\n",
            "venv/pyvenv.cfg": "home = /usr\n",
            "venv/lib/x.py": "import nor_this\n",
            "tests/test_app.py": "import pytest\n",
        },
    )
    found = detect.detect_requirements(tmp_path, lock)
    # requirements.txt, then pyproject.toml, then files in walk order (analysis.ipynb,
    # app.py, helpers.py); the first source wins for a name. Names only: no pins.
    assert found.requirements == (
        "tabulate",
        "attrs",
        "seaborn",
        "scikit-learn",
        "pillow",
        "pyyaml",
        "numpy",
    )
    assert found.sources["tabulate"] == "requirements.txt"
    assert found.sources["attrs"] == "pyproject.toml"
    assert found.sources["seaborn"] == "analysis.ipynb"


def test_detection_keeps_extras_and_markers_but_not_pins(tmp_path: Path) -> None:
    # pip freeze, pip-compile and uv export pin desktop builds that Pyodide does not have.
    write(
        tmp_path,
        {
            "requirements.txt": (
                'Requests[socks]>=2.31; python_version >= "3.10"\nnumpy==1.26.4\n'
            ),
            "pyproject.toml": '[project]\nname = "x"\ndependencies = ["pandas<3"]\n',
        },
    )
    assert detect.detect_requirements(tmp_path).requirements == (
        'requests[socks]; python_version >= "3.10"',
        "numpy",
        "pandas",
    )


def test_lenient_parsing_skips_lines_it_cannot_use(tmp_path: Path, capsys) -> None:
    # What catalog() detection does with a uv export file: warn per line and keep going.
    write(
        tmp_path,
        {"requirements.txt": "-e .\nnumpy>>2\nx @ https://e.org/x.whl\n-r missing.txt\npandas\n"},
    )
    path = tmp_path / "requirements.txt"
    assert detect.parse_requirements_file(path, strict=False) == ["pandas"]
    err = capsys.readouterr().err
    assert (
        "requirements.txt line 1: pip option '-e' is not supported here; use packages.local "
        "or packages.github; skipped"
    ) in err
    assert "requirements.txt line 2: 'numpy>>2' is not a valid requirement" in err
    assert "requirements.txt line 3: direct URL requirements are not supported" in err
    assert "missing.txt does not exist; skipped" in err
    with pytest.raises(ConfigError, match="line 1: pip option '-e'"):
        detect.parse_requirements_file(path)  # strict by default


def test_notebook_imports_next_to_a_magic_are_found(tmp_path: Path) -> None:
    cell = "%matplotlib inline\nimport humanize  # what is this?\n"
    notebook = {"nbformat": 4, "cells": [{"cell_type": "code", "source": cell}]}
    write(tmp_path, {"humanize.ipynb": json.dumps(notebook)})
    assert detect.detect_requirements(tmp_path).requirements == ("humanize",)
