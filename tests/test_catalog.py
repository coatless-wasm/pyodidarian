import codecs
from pathlib import Path

import pytest

from pyodidarian import collection, files, packages
from pyodidarian.config import CONFIG_NAME, load_config
from pyodidarian.errors import ConfigError, FilesError


def test_minimal_is_a_bare_repl(tmp_path: Path) -> None:
    root = collection.catalog(tmp_path / "hello")
    c = load_config(root)
    assert root == (tmp_path / "hello").resolve()
    assert c.project.name == "hello"
    assert c.packages.requirements == ()
    assert c.files.include == ()
    assert sorted(p.name for p in root.iterdir()) == [".gitignore", CONFIG_NAME]
    assert (root / ".gitignore").read_text(
        encoding="utf-8"
    ) == "# pyodidarian build output\n_site/\n"


def test_data_analysis_template(tmp_path: Path) -> None:
    root = collection.catalog(tmp_path / "study", template="data-analysis", packages=["seaborn"])
    c = load_config(root)
    assert c.packages.requirements == ("numpy", "pandas", "matplotlib", "seaborn")
    assert c.files.include == ("*.py", "data/")
    assert c.repl.startup_script == "startup.py"
    assert c.repl.auto_open == ("analysis.py",)
    assert (root / "analysis.py").is_file()
    assert (root / "startup.py").is_file()
    assert (root / "data" / "measurements.csv").is_file()
    compile((root / "analysis.py").read_text(encoding="utf-8"), "analysis.py", "exec")


def test_package_template_uses_the_project_name(tmp_path: Path) -> None:
    root = tmp_path / "my-lib"
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "Fancy-Lib"\n', encoding="utf-8")
    collection.catalog(root, template="package", detect=False)
    c = load_config(root)
    assert c.packages.local == (".",)
    assert c.files.include == ("examples/",)
    example = (root / "examples" / "example.py").read_text(encoding="utf-8")
    assert "import fancy_lib" in example


def test_package_template_with_detection_bundles_only_examples(tmp_path: Path, cached_lock) -> None:
    # A flat-layout project: detection would include *.py (setup.py, tests) and copy the
    # package's own dependencies, and the copied mylib/ would shadow the installed wheel.
    root = tmp_path / "mylib-project"
    for rel, text in {
        "setup.py": "from setuptools import setup\nsetup(name='mylib')\n",
        "pyproject.toml": '[project]\nname = "mylib"\ndependencies = ["tabulate"]\n',
        "requirements.txt": "pytest\ntabulate\nmatplotlib\n",
        "benchmarks/bench.py": "import humanize\n",
        "mylib/__init__.py": "import tabulate\n",
        "tests/test_x.py": "import hypothesis\nimport mylib\n",
        "examples/demo.py": "import humanize\nimport matplotlib\nimport mylib\n",
        "data.csv": "a,b\n",
    }.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    collection.catalog(root, template="package")
    c = load_config(root)
    assert c.packages.local == (".",)
    assert c.files.include == ("examples/",)
    assert c.packages.requirements == ("humanize", "matplotlib")
    assert c.packages.requirements_file is None
    selected = [f.name for f in files.select_files(c).files]
    assert selected == ["examples/demo.py", "examples/example.py"]


def test_templates_never_overwrite(tmp_path: Path) -> None:
    root = tmp_path / "study"
    root.mkdir()
    (root / "analysis.py").write_text("print('mine')\n", encoding="utf-8")
    collection.catalog(root, template="data-analysis", detect=False)
    assert (root / "analysis.py").read_text(encoding="utf-8") == "print('mine')\n"


def test_detection_on_an_existing_directory(tmp_path: Path, cached_lock) -> None:
    root = tmp_path / "existing"
    (root / "data").mkdir(parents=True)
    (root / "app.py").write_text("import sklearn\nimport tabulate\n", encoding="utf-8")
    (root / "prices.csv").write_text("a,b\n", encoding="utf-8")
    (root / "requirements.txt").write_text("numpy\n", encoding="utf-8")
    collection.catalog(root, packages=["humanize"])
    c = load_config(root)
    # Every detected package is listed by name; requirements-file stays opt-in.
    assert c.packages.requirements == ("humanize", "numpy", "scikit-learn", "tabulate")
    assert c.packages.requirements_file is None
    assert c.files.include == ("*.py", "data/", "/*.csv")


def test_detection_includes_data_files_at_the_root_only(
    tmp_path: Path, cached_lock, capsys
) -> None:
    # Detection looks only at the root, so its data patterns are anchored there: a nested
    # private/customers.csv is not published. JSON is never included by pattern, since a
    # JSON file is as often a key or a tool's settings as it is data.
    root = tmp_path / "existing"
    for rel in (
        "app.py",
        "lib/util.py",
        "prices.csv",
        "credentials.json",
        "package.json",
        "private/customers.csv",
        "secrets/service-account.json",
        "config/firebase.json",
    ):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x\n" if rel.endswith(".py") else "{}\n", encoding="utf-8")
    collection.catalog(root)
    c = load_config(root)
    assert c.files.include == ("*.py", "/*.csv")
    assert [f.name for f in files.select_files(c).files] == ["app.py", "lib/util.py", "prices.csv"]
    err = capsys.readouterr().err
    assert "Included files matching *.py, /*.csv" in err
    assert (
        "Not included: credentials.json, package.json (a JSON file can hold keys or a tool's "
        "settings; add the ones the site needs with `pyodidarian acquire-file`)"
    ) in err


def test_detection_drops_pins_so_the_collection_resolves(tmp_path: Path, cached_lock) -> None:
    # pip freeze output: Pyodide 314.0.8 ships numpy 2.4.6 and pandas 3.0.2, and PyPI has
    # no Pyodide wheels for these pins, so keeping them would make the collection unbuildable.
    root = tmp_path / "frozen"
    root.mkdir()
    (root / "requirements.txt").write_text("numpy==1.26.4\npandas==2.2.2\n", encoding="utf-8")
    collection.catalog(root)
    c = load_config(root)
    assert c.packages.requirements == ("numpy", "pandas")
    assert c.packages.requirements_file is None
    closure = packages.resolve_collection(c)
    assert {"numpy", "pandas"} <= set(closure.names())


def test_detection_skips_requirement_lines_it_cannot_use(tmp_path: Path, capsys) -> None:
    # uv export writes `-e .` for the project itself; catalog must still finish.
    root = tmp_path / "exported"
    root.mkdir()
    (root / "requirements.txt").write_text(
        "# generated by uv\n-e .\ntabulate==0.9.0 \\\n    --hash=sha256:aaaa\n",
        encoding="utf-8",
    )
    collection.catalog(root)
    assert load_config(root).packages.requirements == ("tabulate",)
    err = capsys.readouterr().err
    assert "requirements.txt line 2: pip option '-e' is not supported here" in err
    assert "Created _pyodidarian.yml" in err


def test_detection_reads_a_utf16_requirements_file(tmp_path: Path) -> None:
    # Windows PowerShell 5.1 writes `pip freeze > requirements.txt` as UTF-16 LE with a
    # byte-order mark. A pyproject.toml saved that way is not TOML, which is UTF-8, so
    # detection and the package template skip it instead of failing with a traceback.
    def utf16(text: str) -> bytes:
        return codecs.BOM_UTF16_LE + text.encode("utf-16-le")

    root = tmp_path / "windows"
    root.mkdir()
    (root / "requirements.txt").write_bytes(utf16("numpy==1.26.4\r\ntabulate==0.9.0\r\n"))
    (root / "pyproject.toml").write_bytes(utf16('[project]\r\nname = "x"\r\n'))
    collection.catalog(root)
    assert load_config(root).packages.requirements == ("numpy", "tabulate")
    lib = tmp_path / "my-lib"
    lib.mkdir()
    (lib / "pyproject.toml").write_bytes(utf16('[project]\r\nname = "Fancy-Lib"\r\n'))
    collection.catalog(lib, template="package", detect=False)
    assert "import my_lib" in (lib / "examples" / "example.py").read_text(encoding="utf-8")


def test_detection_without_the_lock_still_works(tmp_path: Path, capsys) -> None:
    root = tmp_path / "offline"
    root.mkdir()
    (root / "app.py").write_text("import cv2\n", encoding="utf-8")
    collection.catalog(root)
    assert load_config(root).packages.requirements == ("opencv-python",)
    assert "import names were mapped without the Pyodide lock" in capsys.readouterr().err


def test_detect_false_skips_scanning(tmp_path: Path) -> None:
    root = tmp_path / "existing"
    root.mkdir()
    (root / "app.py").write_text("import tabulate\n", encoding="utf-8")
    collection.catalog(root, detect=False)
    assert load_config(root).packages.requirements == ()


def test_refuses_an_existing_collection_and_a_file(tmp_path: Path) -> None:
    root = collection.catalog(tmp_path / "once")
    with pytest.raises(ConfigError, match="already a pyodidarian collection"):
        collection.catalog(root)
    (tmp_path / "file.txt").write_text("", encoding="utf-8")
    with pytest.raises(FilesError, match="is not a directory"):
        collection.catalog(tmp_path / "file.txt")


def test_bad_inputs(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="template must be one of"):
        collection.catalog(tmp_path / "x", template="fancy")  # type: ignore[arg-type]
    with pytest.raises(ConfigError, match="is not a valid requirement"):
        collection.catalog(tmp_path / "y", packages=["numpy>>2"])


def test_gitignore_is_appended_once(tmp_path: Path) -> None:
    root = tmp_path / "g"
    root.mkdir()
    (root / ".gitignore").write_text("*.pyc", encoding="utf-8")
    collection.catalog(root, detect=False)
    assert (root / ".gitignore").read_text(encoding="utf-8") == (
        "*.pyc\n# pyodidarian build output\n_site/\n"
    )


def test_nested_collection_warns(tmp_path: Path, capsys) -> None:
    outer = collection.catalog(tmp_path / "outer")
    collection.catalog(outer / "inner")
    assert "is inside the collection" in capsys.readouterr().err


@pytest.mark.parametrize(
    "name", ["basic", "branded", "data-analysis", "local-package", "mirror", "offline"]
)
def test_examples_copy_out_and_load(name: str, tmp_path: Path) -> None:
    root = collection.collection_example(name, tmp_path / name)
    c = load_config(root)
    assert c.warnings == ()
    assert c.project.name == name


def test_example_default_destination_is_a_temp_dir_named_after_it() -> None:
    root = collection.collection_example("basic")
    assert root.name == "basic"
    assert (root / "hello.py").is_file()
    assert "site-packages" not in str(root)


def test_example_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="no example named 'nope'; available: basic"):
        collection.collection_example("nope")
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x").write_text("", encoding="utf-8")
    with pytest.raises(FilesError, match="not an empty directory"):
        collection.collection_example("basic", tmp_path / "full")
