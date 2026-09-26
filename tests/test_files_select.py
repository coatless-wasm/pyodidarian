import json
import os
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from pyodidarian import files
from pyodidarian.config import CONFIG_NAME, LOCK_NAME, load_config
from pyodidarian.errors import FilesError


@pytest.mark.parametrize(
    ("pattern", "path", "hide_dots", "expected"),
    [
        ("*.py", "app.py", True, True),
        ("*.py", "pkg/deep/mod.py", True, True),  # no slash: any depth
        ("/app.py", "sub/app.py", True, False),  # leading slash anchors
        ("data/*.csv", "data/a.csv", True, True),
        ("data/*.csv", "data/sub/a.csv", True, False),  # * stops at /
        ("data/**/*.csv", "data/sub/deep/a.csv", True, True),
        ("data/**/*.csv", "data/a.csv", True, True),  # ** matches zero directories
        ("data/", "data/sub/a.csv", True, True),  # trailing slash: contents, recursively
        ("data/", "data", True, False),  # a file named data is not the directory
        ("data", "data/a.csv", True, True),  # a directory match takes its contents
        ("*.{csv,json}", "x.json", True, True),
        ("*.{csv,json}", "x.txt", True, False),
        ("notes/{a,b}/*.md", "notes/b/x.md", True, True),
        ("file?.txt", "file1.txt", True, True),
        ("file[0-9].txt", "file7.txt", True, True),
        ("file[!0-9].txt", "file7.txt", True, False),
        ("*", ".env", True, False),  # include wildcards skip dotfiles
        ("*", "sub/.secret", True, False),
        ("*.py", ".github/x.py", True, False),
        ("data/", "data/.DS_Store", True, False),  # ...even inside an included directory
        (".streamlit/", ".streamlit/config.toml", True, True),  # an explicit dot matches
        ("*.log", ".hidden.log", False, True),  # exclude patterns do match dotfiles
        ("test_*.py", "tests/test_a.py", False, True),
    ],
)
def test_pattern_semantics(pattern: str, path: str, hide_dots: bool, expected: bool) -> None:
    assert files.PathMatcher([pattern], hide_dots=hide_dots).matches(path) is expected


def test_expand_braces() -> None:
    assert files.expand_braces("a.{x,y}") == ["a.x", "a.y"]
    assert files.expand_braces("{a,{b,c}}/z") == ["a/z", "b/z", "c/z"]
    assert files.expand_braces("{solo}") == ["{solo}"]
    assert files.expand_braces("plain") == ["plain"]


def make(root: Path, layout: dict[str, str]) -> None:
    for rel, text in layout.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def collection(tmp_path: Path, config_text: str, layout: dict[str, str]) -> Path:
    make(tmp_path, {CONFIG_NAME: config_text, **layout})
    return tmp_path


def test_select_applies_include_then_exclude(tmp_path: Path) -> None:
    root = collection(
        tmp_path,
        "files:\n  include: ['*.py', 'data/']\n  exclude: ['test_*.py', 'data/private/']\n",
        {
            "app.py": "",
            "test_app.py": "",
            "lib/util.py": "",
            "data/a.csv": "",
            "data/private/key.csv": "",
            "notes.txt": "",
        },
    )
    sel = files.select_files(load_config(root))
    assert [f.name for f in sel.files] == ["app.py", "data/a.csv", "lib/util.py"]
    assert sel.unmatched == ()


def test_always_excluded_locations(tmp_path: Path) -> None:
    root = collection(
        tmp_path,
        "files:\n  include: ['*']\n",
        {
            "app.py": "",
            ".env": "SECRET=1",
            "sub/.env": "SECRET=2",
            ".git/config": "",
            "__pycache__/app.cpython-311.pyc": "",
            ".venv/lib/x.py": "",
            "node_modules/x/index.js": "",
            "venv/pyvenv.cfg": "home = /usr",
            "venv/lib/site.py": "",
            "condaenv/conda-meta/history": "",
            "condaenv/lib/x.py": "",
            "_site/index.html": "",
            "_site.tmp-4242/index.html": "",
            # A site built before build.output-dir changed, found by its build marker.
            "old_site/.pyodidarian-build": "",
            "old_site/vfs-files/app.py": "",
            LOCK_NAME: "",
        },
    )
    sel = files.select_files(load_config(root))
    assert [f.name for f in sel.files] == ["app.py"]


def test_custom_output_dir_is_excluded(tmp_path: Path) -> None:
    root = collection(
        tmp_path,
        "files:\n  include: ['*']\nbuild:\n  output-dir: build/site\n",
        {"a.py": "", "build/site/x.js": "", "build/site.tmp-1/x.js": "", "build/notes.md": ""},
    )
    names = [f.name for f in files.select_files(load_config(root)).files]
    assert names == ["a.py", "build/notes.md"]


def test_unmatched_patterns_are_reported(tmp_path: Path) -> None:
    root = collection(tmp_path, "files:\n  include: ['*.py', 'missing/']\n", {"a.py": ""})
    assert files.select_files(load_config(root)).unmatched == ("missing/",)

    # A pattern is matched when it matches a candidate file, even one an earlier
    # pattern already includes (*.py and a.py both match a.py) or files.exclude leaves
    # out (b.txt); only "missing/", which matches no candidate at all, is unmatched.
    make(
        root,
        {
            CONFIG_NAME: "files:\n  include: ['*.py', 'a.py', 'b.txt', 'missing/']\n"
            "  exclude: ['b.txt']\n",
            "b.txt": "",
        },
    )
    sel = files.select_files(load_config(root))
    assert [f.name for f in sel.files] == ["a.py"]
    assert sel.unmatched == ("missing/",)


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_symlink_escaping_the_root_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    root = tmp_path / "proj"
    collection(root, "files:\n  include: ['*']\n", {"a.py": ""})
    os.symlink(outside, root / "link.txt")
    with pytest.raises(FilesError, match="resolve outside the collection.*link.txt"):
        files.select_files(load_config(root))


def test_notebook_names_and_collisions(tmp_path: Path) -> None:
    nb = json.dumps({"cells": [], "nbformat": 4})
    root = collection(
        tmp_path, "files:\n  include: ['*.ipynb', 'lib.py']\n", {"nb/a.ipynb": nb, "lib.py": ""}
    )
    sel = files.select_files(load_config(root))
    assert [(f.name, f.notebook) for f in sel.files] == [("lib.py", False), ("nb/a.py", True)]
    make(root, {"nb/a.py": ""})
    clash = replace(load_config(root), files=replace(load_config(root).files, include=("nb/",)))
    with pytest.raises(FilesError, match="nb/a.ipynb converts to nb/a.py"):
        files.select_files(clash)


NOTEBOOK = {
    "nbformat": 4,
    "cells": [
        {"cell_type": "markdown", "source": ["# Title\n", "\n", "Some *text*."]},
        {
            "cell_type": "code",
            "source": "%matplotlib inline\nimport numpy as np\n!pip install x\nfiles = !ls\nnp?",
            "outputs": [{"output_type": "stream", "text": "noise"}],
        },
        {"cell_type": "raw", "source": "dropped"},
        {"cell_type": "code", "source": ["%%bash\n", "echo hi\n"]},
        {"cell_type": "code", "source": ["%%time\n", "x = 1\n"]},
        {"cell_type": "code", "source": ""},
    ],
}


def test_notebook_to_py() -> None:
    out = files.notebook_to_py(json.dumps(NOTEBOOK), name="nb/a.ipynb")
    note = "  # IPython magic, commented out by pyodidarian"
    assert out == (
        "# Converted by pyodidarian from nb/a.ipynb\n\n"
        "# %% [markdown]\n# # Title\n#\n# Some *text*.\n\n"
        f"# %%\n# %matplotlib inline{note}\nimport numpy as np\n# !pip install x{note}\n"
        f"# files = !ls{note}\n# np?{note}\n\n"
        f"# %%\n# %%bash{note}\n# echo hi\n\n"
        f"# %%\n# %%time{note}\nx = 1\n\n"
        "# %%\n"
    )
    compile(out, "a.py", "exec")  # the result is valid Python


def test_notebook_cells_that_are_python_are_copied_unchanged() -> None:
    # A question in a comment, and a line starting with % inside brackets, are Python.
    cell = "x = 2\nprint(x)  # why?\nmsg = ('value: %s'\n       % x)"
    nb = {"nbformat": 4, "cells": [{"cell_type": "code", "source": cell}]}
    out = files.notebook_to_py(json.dumps(nb), name="a.ipynb")
    assert out == f"# Converted by pyodidarian from a.ipynb\n\n# %%\n{cell}\n"


def test_magics_are_found_only_where_a_statement_starts() -> None:
    cell = (
        "%matplotlib inline\n"
        "import pandas as pd  # what does it look like?\n"
        "msg = ('value: %s'\n"
        "       % 3)\n"
        "cmd = ['ls',\n"
        "       '!']\n"
        'doc = """\n'
        "?not help\n"
        "%not a magic\n"
        '"""\n'
        "total = 1 + \\\n"
        "    2\n"
        "for i in range(2):\n"
        "    !echo {i}\n"
        "%pip install \\\n"
        "    tabulate\n"
        "np.sum?  # show the docs\n"
        "??np.mean\n"
        "files = !ls"
    )
    nb = {"nbformat": 4, "cells": [{"cell_type": "code", "source": cell}]}
    out = files.notebook_to_py(json.dumps(nb), name="a.ipynb")
    note = "  # IPython magic, commented out by pyodidarian"
    assert out == (
        "# Converted by pyodidarian from a.ipynb\n\n# %%\n"
        f"# %matplotlib inline{note}\n"
        "import pandas as pd  # what does it look like?\n"
        "msg = ('value: %s'\n"
        "       % 3)\n"
        "cmd = ['ls',\n"
        "       '!']\n"
        'doc = """\n'
        "?not help\n"
        "%not a magic\n"
        '"""\n'
        "total = 1 + \\\n"
        "    2\n"
        "for i in range(2):\n"
        f"    pass  # !echo {{i}}{note}\n"
        f"# %pip install \\{note}\n"
        "#     tabulate\n"
        f"# np.sum?  # show the docs{note}\n"
        f"# ??np.mean{note}\n"
        f"# files = !ls{note}\n"
    )
    compile(out, "a.py", "exec")  # the result is valid Python


def test_not_a_notebook() -> None:
    with pytest.raises(FilesError, match="broken.ipynb is not a Jupyter notebook"):
        files.notebook_to_py("{not json", name="broken.ipynb")


def test_exclude_applies_to_files_reached_through_a_directory(tmp_path: Path) -> None:
    # Translated from the TypeScript tool's resolve-files tests.
    root = collection(
        tmp_path,
        "files:\n  include: ['app.py', 'data/']\n  exclude: ['data/*.tmp']\n",
        {"app.py": "", "data/cars.csv": "", "data/raw/notes.txt": "", "data/drop.tmp": ""},
    )
    names = [f.name for f in files.select_files(load_config(root)).files]
    assert names == ["app.py", "data/cars.csv", "data/raw/notes.txt"]


def test_no_include_patterns_is_a_bare_repl(tmp_path: Path) -> None:
    root = collection(tmp_path, "project:\n  name: bare\n", {"app.py": ""})
    selection = files.select_files(load_config(root))
    assert selection.files == ()
    assert selection.unmatched == ()
