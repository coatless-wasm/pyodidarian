from pathlib import Path

import pytest

from pyodidarian import config as cfg
from pyodidarian.errors import ConfigError

FULL = """\
project:
  name: fuel-economy
  description: ""
pyodide:
  version: 314.0.8
packages:
  requirements: [seaborn, "tabulate==0.9.0"]
  requirements-file: requirements.txt
  local: [./mypkg]
  github: ["user/repo@v1.2", "user/mono/subdir@main"]
  index-urls: []
  extras: ignore
files:
  include: ["*.py", "data/", "notebooks/*.ipynb"]
  exclude: ["test_*.py"]
  mount-point: /home/pyodide
repl:
  startup-script: setup.py
  auto-open: [app.py]
  auto-run: []
  share-links: open
  persist-edits: true
  panels: {editor: true, terminal: true, files: true, plot: true, environment: true}
ui:
  loading: {message: "Loading Python…", custom-html: null}
  custom-css: null
  meta:
    title: null
    description: null
    og-image: null
    og-type: website
    site-url: null
    twitter-card: summary
brand: _brand.yml
build:
  output-dir: _site
  offline: false
  clean: true
  service-worker: false
"""


def write(tmp_path: Path, text: str) -> Path:
    (tmp_path / cfg.CONFIG_NAME).write_text(text, encoding="utf-8")
    return tmp_path


def problems(tmp_path: Path, text: str) -> list[str]:
    with pytest.raises(ConfigError) as info:
        cfg.load_config(write(tmp_path, text))
    return info.value.problems


def test_the_spec_example_loads(tmp_path: Path) -> None:
    c = cfg.load_config(write(tmp_path, FULL))
    assert c.project.name == "fuel-economy"
    assert c.pyodide.version == "314.0.8"
    assert c.packages.requirements == ("seaborn", "tabulate==0.9.0")
    assert c.packages.github == ("user/repo@v1.2", "user/mono/subdir@main")
    assert c.files.include == ("*.py", "data/", "notebooks/*.ipynb")
    assert c.repl.auto_open == ("app.py",)
    assert c.repl.share_links == "open"
    assert c.repl.persist_edits is True
    assert c.ui.loading.message == "Loading Python…"
    assert c.ui.meta.og_type == "website"
    assert c.brand == "_brand.yml"
    assert c.build.output_dir == "_site"
    assert c.warnings == ()
    assert c.path == tmp_path / cfg.CONFIG_NAME


def test_empty_file_means_defaults_and_directory_name(tmp_path: Path) -> None:
    project = tmp_path / "my-analysis"
    project.mkdir()
    c = cfg.load_config(write(project, ""))
    assert c.project.name == "my-analysis"
    assert c.pyodide.version is None
    assert c.packages.extras == "ignore"
    assert c.files.mount_point == "/home/pyodide"
    assert c.repl.auto_open is None
    assert c.repl.share_links == "open"
    assert c.repl.persist_edits is True
    assert c.repl.panels.environment is True
    assert c.ui.loading.custom_html is None
    assert c.ui.meta.og_type == "website"
    assert c.build == cfg.BuildConfig()
    assert c.build.offline is False


def test_missing_file_says_how_to_start(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="run `pyodidarian catalog` first"):
        cfg.load_config(tmp_path)


def test_wrong_type_names_key_and_type(tmp_path: Path) -> None:
    got = problems(tmp_path, "files:\n  include: a.py\n")
    assert got == [
        "`files.include` must be a list of strings, not a string ('a.py'); write `[a.py]`"
    ]


def test_non_string_list_item(tmp_path: Path) -> None:
    got = problems(tmp_path, "packages:\n  requirements: [numpy, 1.0]\n")
    assert got == ["`packages.requirements[1]` must be a string, not a number (1.0); quote it"]


def test_bool_and_string_mismatches(tmp_path: Path) -> None:
    got = problems(tmp_path, "build:\n  offline: 'sometimes'\nproject:\n  name: 2024\n")
    assert "`build.offline` must be true or false, not a string ('sometimes')" in got
    assert "`project.name` must be a string, not a number (2024); quote it in the YAML" in got


def test_underscored_key_is_an_error_with_the_hyphenated_spelling(tmp_path: Path) -> None:
    got = problems(tmp_path, "repl:\n  auto_run: [a.py]\n")
    assert got == [
        "`repl.auto_run` uses an underscore; write `auto-run` (keys are lowercase with hyphens)"
    ]


def test_unknown_keys_warn_with_the_nearest_key(tmp_path: Path) -> None:
    c = cfg.load_config(
        write(
            tmp_path,
            "repl:\n  autorun: []\n  mount-point: /x\nwebr:\n  version: 0.5.8\n"
            "build:\n  bundle-engine: false\n",
        )
    )
    # Top-level keys are checked first, then each section in schema order. The wording is
    # webrarian's (P3 Task 9), and the suggestion is always the full dotted key.
    assert c.warnings == (
        "`webr` is not a pyodidarian setting and is ignored. Did you mean `pyodide`?",
        "`repl.autorun` is not a pyodidarian setting and is ignored. Did you mean `repl.auto-run`?",
        "`repl.mount-point` is not a pyodidarian setting and is ignored. "
        "Did you mean `files.mount-point`?",
        "`build.bundle-engine` is not a pyodidarian setting and is ignored.",
    )


def test_webrarian_package_keys_get_their_python_names(tmp_path: Path) -> None:
    c = cfg.load_config(write(tmp_path, "packages:\n  prebuilt: [numpy]\n"))
    assert c.warnings == (
        "`packages.prebuilt` is not a pyodidarian setting and is ignored. "
        "Did you mean `packages.requirements`?",
    )


def test_persist_edits_is_a_flag_that_defaults_to_true(tmp_path: Path) -> None:
    kept = cfg.load_config(write(tmp_path, ""))
    assert kept.repl.persist_edits is True
    assert kept.to_dict()["repl"]["persist-edits"] is True
    fresh = cfg.load_config(write(tmp_path, "repl:\n  persist-edits: false\n"))
    assert fresh.repl.persist_edits is False
    assert fresh.warnings == ()
    assert problems(tmp_path, "repl:\n  persist-edits: sometimes\n") == [
        "`repl.persist-edits` must be true or false, not a string ('sometimes')"
    ]


def test_loading_html_and_og_type_are_settings_as_in_webrarian(tmp_path: Path) -> None:
    c = cfg.load_config(
        write(
            tmp_path,
            "ui:\n  loading:\n    custom-html: '<p>Warming up</p>'\n"
            "  meta:\n    og-type: article\n",
        )
    )
    assert c.warnings == ()
    assert c.ui.loading.custom_html == "<p>Warming up</p>"
    assert c.ui.loading.message == "Loading Python…"
    assert c.ui.meta.og_type == "article"
    ui = c.to_dict()["ui"]
    assert ui["loading"] == {"message": "Loading Python…", "custom-html": "<p>Warming up</p>"}
    assert ui["meta"]["og-type"] == "article"
    assert problems(tmp_path, "ui:\n  meta:\n    og-type: [a]\n") == [
        "`ui.meta.og-type` must be a string, not a list; quote it in the YAML"
    ]


def test_brand_subtree_is_exempt(tmp_path: Path) -> None:
    c = cfg.load_config(
        write(
            tmp_path, "brand:\n  color:\n    palette: {dark_gray: '#333'}\n    primary: dark_gray\n"
        )
    )
    assert c.warnings == ()
    assert c.brand == {"color": {"palette": {"dark_gray": "#333"}, "primary": "dark_gray"}}


def test_duplicate_keys_are_an_error(tmp_path: Path) -> None:
    got = problems(tmp_path, "packages:\n  requirements: [a]\nfiles: {}\npackages:\n  local: [.]\n")
    assert len(got) == 1
    assert "duplicate key 'packages' (first defined at line 1)" in got[0]
    assert got[0].startswith("invalid YAML at line 4")


def test_anchors_and_merge_keys_work(tmp_path: Path) -> None:
    text = (
        "repl:\n"
        "  auto-run: &scripts [setup.py]\n"
        "  auto-open: *scripts\n"
        "brand:\n"
        "  defaults: &base {primary: '#123456', secondary: '#654321'}\n"
        "  color:\n"
        "    <<: *base\n"
        "    primary: '#abcdef'\n"
    )
    c = cfg.load_config(write(tmp_path, text))
    assert c.repl.auto_open == ("setup.py",)
    assert c.brand["color"] == {"primary": "#abcdef", "secondary": "#654321"}
    got = problems(tmp_path, "brand:\n  a: &x {k: 1}\n  b:\n    <<: *x\n    j: 2\n    j: 3\n")
    assert "duplicate key 'j' (first defined at line 5)" in got[0]


def test_yaml_syntax_error_has_a_position(tmp_path: Path) -> None:
    got = problems(tmp_path, "files:\n  include: [a.py\n")
    assert got[0].startswith("invalid YAML at line")


def test_top_level_must_be_a_mapping(tmp_path: Path) -> None:
    got = problems(tmp_path, "- a\n- b\n")
    assert got == ["the file must be a mapping of sections, not a list"]


def test_bare_off_means_off(tmp_path: Path) -> None:
    c = cfg.load_config(write(tmp_path, "repl:\n  share-links: off\n"))
    assert c.repl.share_links == "off"


def test_share_links_rejects_other_values(tmp_path: Path) -> None:
    got = problems(tmp_path, "repl:\n  share-links: on\n")
    assert got == ["`repl.share-links` must be one of open, fixed, off, not a boolean (true)"]


def test_allow_url_override_names_its_replacement(tmp_path: Path) -> None:
    got = problems(tmp_path, "repl:\n  allow-url-override: true\n")
    assert got == [
        "`repl.allow-url-override` was replaced by `repl.share-links` (open, fixed or off)"
    ]


def test_requirement_syntax_and_direct_urls(tmp_path: Path) -> None:
    got = problems(tmp_path, "packages:\n  requirements: ['numpy>>2', 'x @ https://e.org/x.whl']\n")
    assert got[0].startswith("`packages.requirements[0]` is not a valid requirement ('numpy>>2')")
    assert "direct URL requirement, which is not supported" in got[1]


def test_github_specs(tmp_path: Path) -> None:
    assert cfg.parse_github_spec("user/repo") == ("user", "repo", "", None)
    assert cfg.parse_github_spec("user/mono/sub/dir@v1.2") == ("user", "mono", "sub/dir", "v1.2")
    for bad in ("repo", "user/", "user/repo@", "user/repo/../x", "https://github.com/u/r"):
        with pytest.raises(ValueError, match="GitHub package spec|may not contain"):
            cfg.parse_github_spec(bad)
    got = problems(tmp_path, "packages:\n  github: [nonsense]\n")
    assert got[0].startswith("`packages.github[0]`: 'nonsense' is not a GitHub package spec")


def test_index_urls_must_be_http(tmp_path: Path) -> None:
    got = problems(tmp_path, "packages:\n  index-urls: ['file:///srv/simple']\n")
    assert got == ["`packages.index-urls[0]` ('file:///srv/simple') must be an http(s) URL"]


def test_patterns_and_mount_point(tmp_path: Path) -> None:
    got = problems(
        tmp_path,
        "files:\n  include: ['!secret.py', 'data\\\\x.csv', '']\n  mount-point: home/me\n",
    )
    assert any("negated patterns are not supported" in p for p in got)
    assert any("use forward slashes" in p for p in got)
    assert "`files.include[2]` is empty" in got
    assert "`files.mount-point` ('home/me') must be an absolute path" in got


def test_every_problem_is_reported_at_once(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as info:
        cfg.load_config(write(tmp_path, "files:\n  include: a.py\nrepl:\n  auto_run: []\n"))
    assert len(info.value.problems) == 2
    assert str(info.value).startswith("_pyodidarian.yml has 2 problems:\n  - ")


def test_utf8_bom_is_accepted(tmp_path: Path) -> None:
    (tmp_path / cfg.CONFIG_NAME).write_bytes("\ufeffproject:\n  name: café\n".encode())
    assert cfg.load_config(tmp_path).project.name == "café"


def test_to_dict_is_kebab_case(tmp_path: Path) -> None:
    d = cfg.load_config(write(tmp_path, FULL)).to_dict()
    assert d["build"]["output-dir"] == "_site"
    assert d["packages"]["requirements"] == ["seaborn", "tabulate==0.9.0"]
    assert d["repl"]["panels"]["environment"] is True


def test_emit_warnings_prints_each_once(tmp_path: Path, capsys) -> None:
    c = cfg.load_config(write(tmp_path, "repl:\n  autorun: []\n"))
    cfg.emit_warnings(c)
    assert capsys.readouterr().err == (
        "! `repl.autorun` is not a pyodidarian setting and is ignored. "
        "Did you mean `repl.auto-run`?\n"
    )


def test_ui_theme_is_auto_light_or_dark(tmp_path: Path) -> None:
    # As webrarian's ui.theme: auto leaves the scheme to each visitor; light or dark pins it.
    assert cfg.load_config(write(tmp_path, "")).ui.theme == "auto"
    pinned = cfg.load_config(write(tmp_path, "ui:\n  theme: dark\n"))
    assert pinned.ui.theme == "dark"
    assert pinned.to_dict()["ui"]["theme"] == "dark"
    assert pinned.warnings == ()
    [problem] = problems(tmp_path, "ui:\n  theme: sepia\n")
    assert problem.startswith("`ui.theme` must be one of")
