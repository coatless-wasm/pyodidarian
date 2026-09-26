from pathlib import Path

import pytest

from pyodidarian import config as cfg
from pyodidarian.errors import ConfigError


def write(tmp_path: Path, text: str) -> Path:
    (tmp_path / cfg.CONFIG_NAME).write_text(text, encoding="utf-8")
    return tmp_path


def test_write_config_round_trips_and_quotes_off(tmp_path: Path) -> None:
    raw = {"project": {"name": "x"}, "repl": {"share-links": "off", "auto-run": ("a.py",)}}
    c = cfg.write_config(raw, tmp_path / cfg.CONFIG_NAME)
    text = (tmp_path / cfg.CONFIG_NAME).read_text(encoding="utf-8")
    assert "share-links: 'off'" in text
    assert c.repl.share_links == "off"
    assert cfg.load_config(tmp_path).repl.auto_run == ("a.py",)
    assert not list(tmp_path.glob(".*.tmp-*"))
    # The CLI's `settings-set repl.share-links=off`: YAML 1.1 parses the value as False, and
    # the rewrite must still say 'off', whether the key is dotted or nested in a mapping.
    key, value = cfg.parse_assignment("repl.share-links=off")
    raw = {"project": {"name": "x"}, "repl": {"share-links": "open"}}
    cfg.apply_update(raw, cfg.normalize_key(key), value)
    assert raw["repl"] == {"share-links": "off"}
    nested: dict = {"project": {"name": "x"}}
    cfg.apply_update(nested, ("repl",), {"share_links": False})
    assert nested["repl"] == {"share-links": "off"}
    cfg.write_config(raw, tmp_path / cfg.CONFIG_NAME)
    assert "share-links: 'off'" in (tmp_path / cfg.CONFIG_NAME).read_text(encoding="utf-8")
    assert "share-links: false" not in (tmp_path / cfg.CONFIG_NAME).read_text(encoding="utf-8")
    # A file that already says `share-links: off` unquoted reads back as False; rewriting it
    # for another key (settings_set, acquire_*, withdraw_*) must still write 'off', as
    # webrarian's read_config_file() does (P3 Task 9).
    path = tmp_path / cfg.CONFIG_NAME
    path.write_text("project:\n  name: x\nrepl:\n  share-links: off\n", encoding="utf-8")
    raw = cfg.read_raw(path)
    cfg.apply_update(raw, ("build", "offline"), True)
    cfg.write_config(raw, path)
    assert "share-links: 'off'" in path.read_text(encoding="utf-8")
    assert cfg.load_config(tmp_path).repl.share_links == "off"


def test_write_config_refuses_invalid_and_keeps_the_old_file(tmp_path: Path) -> None:
    path = write(tmp_path, "project:\n  name: keep\n") / cfg.CONFIG_NAME
    before = path.read_bytes()
    with pytest.raises(ConfigError):
        cfg.write_config({"files": {"include": "a.py"}}, path)
    assert path.read_bytes() == before
    assert not list(tmp_path.glob(".*.tmp-*"))


@pytest.mark.parametrize(
    ("key", "parts"),
    [
        ("build.output-dir", ("build", "output-dir")),
        ("build/output_dir", ("build", "output-dir")),
        ("Build.Output_Dir", ("build", "output-dir")),
        ("repl.panels.plot", ("repl", "panels", "plot")),
        ("brand/color/dark_grey", ("brand", "color", "dark_grey")),
    ],
)
def test_normalize_key(key: str, parts: tuple[str, ...]) -> None:
    assert cfg.normalize_key(key) == parts


def test_check_key() -> None:
    cfg.check_key(("build", "output-dir"))
    cfg.check_key(("brand", "anything", "goes"))
    # An error, not a warning: nothing is written, so the message drops "and is ignored".
    with pytest.raises(ConfigError, match="setting. Did you mean `build.output-dir`"):
        cfg.check_key(("build", "outptu-dir"))


def test_apply_update_sets_merges_and_deletes() -> None:
    raw = {"build": {"output-dir": "_site", "clean": True}}
    cfg.apply_update(raw, ("build", "offline"), True)
    cfg.apply_update(raw, ("repl",), {"share_links": "fixed", "panels": {"plot": False}})
    cfg.apply_update(raw, ("build", "clean"), None)
    assert raw == {
        "build": {"output-dir": "_site", "offline": True},
        "repl": {"share-links": "fixed", "panels": {"plot": False}},
    }


def test_apply_update_keeps_brand_spelling_at_every_depth() -> None:
    raw: dict = {}
    cfg.apply_update(raw, ("brand",), {"color": {"dark_grey": "#333"}})
    assert raw == {"brand": {"color": {"dark_grey": "#333"}}}


def test_apply_update_refuses_to_descend_into_a_scalar() -> None:
    raw = {"brand": "_brand.yml"}
    with pytest.raises(ConfigError, match="`brand` is a string"):
        cfg.apply_update(raw, ("brand", "color", "primary"), "#fff")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("build.offline=true", ("build.offline", True)),
        ("build.output-dir=site", ("build.output-dir", "site")),
        ("packages.requirements=[numpy, pandas]", ("packages.requirements", ["numpy", "pandas"])),
        ("repl.share-links=off", ("repl.share-links", False)),
        ("ui.custom-css=", ("ui.custom-css", None)),
    ],
)
def test_parse_assignment(text: str, expected: tuple[str, object]) -> None:
    assert cfg.parse_assignment(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("project.name=#1", ("project.name", "#1")),  # a YAML comment would delete the key
        ("ui.meta.title=Demo: part 1", ("ui.meta.title", "Demo: part 1")),  # not a mapping
        ("project.name=on", ("project.name", "on")),  # not true
        ("project.name=2024", ("project.name", "2024")),  # not a number
        ("project.description=a: b: c", ("project.description", "a: b: c")),  # not YAML
        ("brand.color.primary=#333", ("brand.color.primary", "#333")),
        ("ui.custom-css=null", ("ui.custom-css", None)),  # explicit null still resets
        ("build.offline=on", ("build.offline", True)),  # YAML still applies to non-strings
    ],
)
def test_parse_assignment_keeps_text_that_yaml_would_change(
    text: str, expected: tuple[str, object]
) -> None:
    assert cfg.parse_assignment(text) == expected


def test_parse_assignment_still_rejects_bad_yaml_for_lists() -> None:
    with pytest.raises(ConfigError, match="invalid YAML"):
        cfg.parse_assignment("packages.requirements=[numpy")


def test_parse_assignment_needs_an_equals_sign() -> None:
    with pytest.raises(ConfigError, match="is not KEY=VALUE"):
        cfg.parse_assignment("build.offline")
