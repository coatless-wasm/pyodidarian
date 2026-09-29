from pathlib import Path

import pytest

from pyodidarian import collection
from pyodidarian.config import CONFIG_NAME, load_config
from pyodidarian.errors import ConfigError


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "sub" / "deeper").mkdir(parents=True)
    (root / CONFIG_NAME).write_text(
        "# a comment that programmatic edits drop\n"
        "project:\n  name: proj\nbuild:\n  output-dir: _site\n",
        encoding="utf-8",
    )
    return root


def test_is_collection_only_checks_the_directory_itself(project: Path) -> None:
    assert collection.is_collection(project)
    assert not collection.is_collection(project / "sub")


def test_collection_root_searches_upward(project: Path) -> None:
    assert collection.collection_root(project / "sub" / "deeper") == project.resolve()
    assert collection.collection_root(project / CONFIG_NAME) == project.resolve()
    assert collection.collection_root(project.parent) is None


def test_collection_settings_from_a_subdirectory(project: Path) -> None:
    assert collection.collection_settings(project / "sub").project.name == "proj"


def test_not_a_collection_says_how_to_start(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="run `pyodidarian catalog` to start one"):
        collection.collection_settings(tmp_path)


def test_settings_get_by_dotted_or_slashed_key(project: Path) -> None:
    c = collection.collection_settings(project)
    assert collection.settings_get(c, "build.output-dir") == "_site"
    assert collection.settings_get(c, "build/output_dir") == "_site"
    assert collection.settings_get(c, "repl.panels.plot") is True
    assert collection.settings_get(c, "ui.custom-css", default="none") == "none"
    assert collection.settings_get(c, "nope.nothing", default=3) == 3
    assert collection.settings_get({"a": {"b": 1}}, "a.b") == 1


@pytest.mark.parametrize("key", ["build.output-dir", "build/output-dir", "build.output_dir"])
def test_settings_set_accepts_every_spelling_without_duplicating(project: Path, key: str) -> None:
    c = collection.settings_set(project, {key: "site"})
    assert c.build.output_dir == "site"
    text = (project / CONFIG_NAME).read_text(encoding="utf-8")
    assert text.count("output-dir") == 1
    assert "output_dir" not in text


def test_settings_set_keyword_mapping_merges(project: Path) -> None:
    collection.settings_set(project, repl={"share_links": "fixed", "panels": {"plot": False}})
    c = load_config(project)
    assert c.repl.share_links == "fixed"
    assert c.repl.panels.plot is False
    assert c.repl.panels.editor is True
    assert c.build.output_dir == "_site"


def test_settings_set_none_restores_the_default(project: Path) -> None:
    collection.settings_set(project, {"build.output-dir": None})
    assert "output-dir" not in (project / CONFIG_NAME).read_text(encoding="utf-8")
    assert load_config(project).build.output_dir == "_site"


def test_settings_set_rejects_unknown_keys_and_leaves_the_file(project: Path) -> None:
    before = (project / CONFIG_NAME).read_bytes()
    with pytest.raises(ConfigError, match="Did you mean `build.output-dir`"):
        collection.settings_set(project, {"build.outptu-dir": "x"})
    with pytest.raises(ConfigError, match="Did you mean `repl.share-links`"):
        collection.settings_set(project, repl={"share-link": "off"})
    assert (project / CONFIG_NAME).read_bytes() == before


def test_settings_set_rejects_wrong_types_and_leaves_the_file(project: Path) -> None:
    before = (project / CONFIG_NAME).read_bytes()
    with pytest.raises(ConfigError, match="must be true or false"):
        collection.settings_set(project, {"build.offline": "yes please"})
    assert (project / CONFIG_NAME).read_bytes() == before


def test_settings_set_needs_something_to_change(project: Path) -> None:
    with pytest.raises(ConfigError, match="needs at least one setting"):
        collection.settings_set(project)


def test_settings_set_drops_comments_as_documented(project: Path) -> None:
    collection.settings_set(project, {"build.offline": True})
    assert "# a comment" not in (project / CONFIG_NAME).read_text(encoding="utf-8")


def test_settings_set_brand_keys_keep_their_spelling(project: Path) -> None:
    collection.settings_set(project, {"brand.color.palette.dark_gray": "#333"})
    assert load_config(project).brand == {"color": {"palette": {"dark_gray": "#333"}}}


def test_settings_set_reports_what_changed(project: Path, capsys) -> None:
    collection.settings_set(project, {"build.offline": True})
    assert capsys.readouterr().err == "✓ Updated build.offline in _pyodidarian.yml\n"
