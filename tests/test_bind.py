import json
import re
from importlib import resources
from pathlib import Path

import jsonschema
import pytest
import tomli_w

from pyodidarian import _output, headers, viewer
from pyodidarian.bind import (
    BindResult,
    bind,
    build_site,
    refresh_files,
)
from pyodidarian.config import load_config
from pyodidarian.errors import ConfigError, FilesError
from tests.buildkit import make_project
from tests.sitekit import collection, page_config

SCHEMA = json.loads(
    (resources.files("pyodidarian") / "_vendor/exlibris/viewer-config.schema.json").read_text(
        encoding="utf-8"
    )
)
BASIC = "project:\n  name: demo\nfiles:\n  include: ['*.py', data/]\n"


@pytest.fixture
def site_root(tmp_path: Path, cached_lock) -> Path:
    return collection(
        tmp_path / "demo",
        BASIC + "packages:\n  requirements: [numpy]\n",
        {
            "app.py": "import numpy\nprint(numpy.__version__)\n",
            "data/my data #1.csv": "a,b\n1,2\n",
            "notes.txt": "not included",
        },
    )


def test_online_bind_builds_a_complete_site(site_root: Path) -> None:
    result = bind(site_root)
    site = site_root / "_site"
    assert isinstance(result, BindResult) and result.output == site.resolve()
    assert result.offline is False and result.lock_updated is True
    assert result.packages == ("numpy==2.4.6",)
    assert set(result.size_by_part) == {"engine", "packages", "files", "viewer"}
    assert result.size_by_part["engine"] == 0 and result.size_by_part["files"] > 0
    assert (site_root / "pylock.pyodidarian.toml").is_file()
    config = page_config(site)
    jsonschema.Draft202012Validator(SCHEMA).validate(config)
    assert config["engine-base-url"] == "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"
    assert config["engine-version"] == "314.0.8"
    assert config["packages"] == {"install": ["numpy"]}
    assert config["share-links"] == "open" and config["offline"] is False
    assert config["auto-open"] == ["/home/pyodide/app.py"]
    assert [f["fetch-path"] for f in config["files"]] == [
        "vfs-files/app.py",
        "vfs-files/data/my%20data%20%231.csv",
    ]
    assert (site / "vfs-files/data/my data #1.csv").read_text(encoding="utf-8") == "a,b\n1,2\n"
    assert not (site / "vfs-files/notes.txt").exists()
    for name in ("_headers", "LICENSES/exlibris.md", "LICENSES/PACKAGES.md", _output.MARKER):
        assert (site / name).is_file(), name
    assert not (site / "pyodide").exists()
    # Without the worker, even a first build writes the kill switch: CI builds from scratch
    # and cannot see whether an earlier deploy registered one (parent spec, 2026-09-25).
    assert (site / "sw.js").read_text(encoding="utf-8").startswith("// pyodidarian-sw (retired)")
    assert 'register("sw.js")' not in (site / "index.html").read_text(encoding="utf-8")


def test_the_page_uses_the_hashed_bundle_and_the_project_name(site_root: Path) -> None:
    bind(site_root)
    site = site_root / "_site"
    html = (site / "index.html").read_text(encoding="utf-8")
    js = re.search(r'src="\./(exlibris-py\.[0-9a-f]{8}\.js)"', html).group(1)
    css = re.search(r'href="\./(exlibris-py\.[0-9a-f]{8}\.css)"', html).group(1)
    assert (site / js).is_file() and (site / css).is_file()
    assert not (site / "exlibris-py.js").exists()
    assert "<title>demo</title>" in html  # M65: project.name reaches the page
    assert 'rel="icon" type="image/svg+xml" href="data:' in html  # M72: no favicon 404
    assert "__VIEWER_ALLOW_URL_OVERRIDE__" not in html
    assert "Loading Python…" in html
    assert '<meta property="og:type" content="website">' in html  # ui.meta.og-type's default
    assert f"/{js}\n  Cache-Control: public, max-age=31536000, immutable" in (
        site / "_headers"
    ).read_text(encoding="utf-8")


def test_every_emitted_url_is_relative(site_root: Path) -> None:
    # A GitHub Pages project site lives under https://user.github.io/<repo>/: a URL that
    # starts with "/" would point at the user's root site instead.
    bind(site_root)
    site = site_root / "_site"
    html = (site / "index.html").read_text(encoding="utf-8")
    for url in re.findall(r'(?:src|href)="([^"]+)"', html):
        assert not url.startswith("/"), url
    config = page_config(site)
    for f in config["files"]:
        assert not f["fetch-path"].startswith("/")


def test_hostile_text_stays_inert(tmp_path: Path, cached_lock) -> None:
    root = collection(
        tmp_path / "c",
        "project:\n  name: '</script><script>alert(1)</script>'\n"
        "  description: 'He said \"hi\" & left \\u2028'\n"
        "files:\n  include: ['*.py']\n",
        {"a.py": ""},
    )
    bind(root)
    html = (root / "_site/index.html").read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html
    assert page_config(root / "_site")["project-name"] == "</script><script>alert(1)</script>"


def test_share_links_and_panels_reach_the_page(tmp_path: Path, cached_lock) -> None:
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nrepl:\n  share-links: off\n"
        "  panels: {files: false, environment: true}\n",
    )
    bind(root)
    config = page_config(root / "_site")
    assert config["share-links"] == "off"
    assert config["panels"]["files"] is False and config["panels"]["environment"] is True
    assert config["files"] == [] and "auto-open" in config and config["auto-open"] == []


def test_notebooks_are_converted(tmp_path: Path, cached_lock) -> None:
    nb = json.dumps({"cells": [{"cell_type": "code", "source": "%matplotlib inline\nx = 1"}]})
    root = collection(
        tmp_path / "c", "project:\n  name: c\nfiles:\n  include: ['*.ipynb']\n", {"n.ipynb": nb}
    )
    bind(root)
    text = (root / "_site/vfs-files/n.py").read_text(encoding="utf-8")
    assert text.startswith("# Converted by pyodidarian from n.ipynb")
    assert "# %matplotlib inline" in text
    assert page_config(root / "_site")["auto-open"] == ["/home/pyodide/n.py"]


def test_a_bad_role_fails_before_anything_is_written(site_root: Path) -> None:
    bind(site_root)
    before = (site_root / "_site/index.html").read_bytes()
    (site_root / "_pyodidarian.yml").write_text(
        BASIC + "repl:\n  auto-run: [nope.py]\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="auto-run` names nope.py"):
        bind(site_root)
    assert (site_root / "_site/index.html").read_bytes() == before
    assert _output.leftover_builds(site_root / "_site") == []


def test_a_failure_mid_build_keeps_the_previous_site(site_root: Path, monkeypatch) -> None:
    from pyodidarian import licenses

    bind(site_root)
    before = (site_root / "_site/index.html").read_bytes()

    def boom(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(licenses, "write_licenses", boom)
    with pytest.raises(KeyboardInterrupt):
        bind(site_root)
    assert (site_root / "_site/index.html").read_bytes() == before
    assert _output.leftover_builds(site_root / "_site") == []


def test_output_dir_guard_runs_first(tmp_path: Path, cached_lock) -> None:
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nbuild:\n  output-dir: docs\n",
        {"docs/index.md": "my docs"},
    )
    with pytest.raises(FilesError, match="was not written by pyodidarian"):
        bind(root)
    assert (root / "docs/index.md").read_text(encoding="utf-8") == "my docs"


def test_meta_custom_css_and_og_image(tmp_path: Path, cached_lock) -> None:
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nui:\n"
        "  loading:\n    custom-html: '<p class=\"mine\">Warming up</p>'\n"
        "  custom-css: style.css\n  meta:\n    title: Fuel\n"
        "    description: Explore it\n    og-image: card.png\n    og-type: article\n"
        "    site-url: https://user.github.io/c/\n",
        {"style.css": "body{}", "card.png": b"png"},
    )
    bind(root)
    site = root / "_site"
    html = (site / "index.html").read_text(encoding="utf-8")
    assert "<title>Fuel</title>" in html
    assert '<meta name="description" content="Explore it">' in html
    assert (
        '<meta property="og:image" content="https://user.github.io/c/assets/og-image.png">' in html
    )
    assert (site / "assets/og-image.png").read_bytes() == b"png"
    assert '<link rel="stylesheet" href="assets/custom.css">' in html
    assert html.index("exlibris-py.") < html.index("assets/custom.css")
    # The two page settings webrarian also has (parent spec, "Shared config keys").
    assert '<meta property="og:type" content="article">' in html
    assert '<p class="mine">Warming up</p><div id="pyodidarian-status"></div>' in html
    assert "Loading Python…" not in html


def test_missing_custom_css_is_an_error(tmp_path: Path, cached_lock) -> None:
    root = collection(tmp_path / "c", "project:\n  name: c\nui:\n  custom-css: nope.css\n")
    with pytest.raises(ConfigError, match="custom-css` names nope.css"):
        bind(root)


def test_every_missing_named_file_is_one_error(tmp_path: Path, cached_lock) -> None:
    # One run of bind shows every problem: a role naming a file that is not included as well
    # as each named file that is missing.
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nbrand: nope.yml\nui:\n  custom-css: gone.css\n"
        "  meta:\n    og-image: card.png\n"
        "packages:\n  requirements-file: nope.txt\n  local: [./missing]\n"
        "repl:\n  auto-run: [gone.py]\n",
    )
    with pytest.raises(ConfigError) as info:
        bind(root)
    assert info.value.problems == [
        "`repl.auto-run` names gone.py, which is not one of the included files",
        "the included files are: none; check files.include",
        "`brand` names nope.yml, which does not exist",
        "`ui.custom-css` names gone.css, which does not exist",
        "`ui.meta.og-image` names card.png, which does not exist",
        "`packages.requirements-file` names nope.txt, which does not exist",
        "`packages.local` names ./missing, which has no pyproject.toml or setup.py",
    ]
    assert not (root / "_site").exists()


def test_a_failed_refresh_keeps_the_last_good_files(tmp_path: Path, cached_lock) -> None:
    # Watch mode refreshes vfs-files/ in place (Task 14). A notebook created as an empty file,
    # or saved half-way, raises: the files and page the preview serves stay as they were
    # (design spec: "A failed rebuild prints the error and keeps serving the last good build").
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nfiles:\n  include: ['*.py', '*.ipynb']\n",
        {"main.py": "print('good')\n"},
    )
    built = build_site(load_config(root))
    site = root / "_site"
    before = (site / "index.html").read_bytes()
    (root / "draft.ipynb").write_text("", encoding="utf-8")  # draft.py is written before main.py
    with pytest.raises(FilesError, match="draft.ipynb is not a Jupyter notebook"):
        refresh_files(load_config(root), built)
    assert (site / "vfs-files/main.py").read_text(encoding="utf-8") == "print('good')\n"
    assert not (site / "vfs-files/draft.py").exists()
    assert (site / "index.html").read_bytes() == before
    assert [p.name for p in site.iterdir() if p.name.startswith(viewer.VFS_DIR)] == ["vfs-files"]


def test_a_successful_refresh_swaps_in_the_new_files(tmp_path: Path, cached_lock) -> None:
    # The success path of refresh_files (Task 14): a file removed from files.include is gone
    # from vfs-files/, and the page's embedded config -- the file list and, unset, auto-open,
    # which follows the remaining files -- is rewritten to match (progress.md's "untested in
    # Task 10: refresh_files' success path (swap, removed file gone, new page)").
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nfiles:\n  include: ['*.py']\n",
        {"a_extra.py": "print('extra')\n", "b_main.py": "print('good')\n"},
    )
    built = build_site(load_config(root))
    site = root / "_site"
    assert (site / "vfs-files/a_extra.py").is_file()
    before = page_config(site)
    assert [f["fetch-path"] for f in before["files"]] == [
        "vfs-files/a_extra.py",
        "vfs-files/b_main.py",
    ]
    assert before["auto-open"] == ["/home/pyodide/a_extra.py"]  # the first .py file, sorted
    (root / "_pyodidarian.yml").write_text(
        "project:\n  name: c\nfiles:\n  include: ['b_main.py']\n", encoding="utf-8"
    )
    refreshed = refresh_files(load_config(root), built)
    assert not (site / "vfs-files/a_extra.py").exists()
    assert (site / "vfs-files/b_main.py").read_text(encoding="utf-8") == "print('good')\n"
    config = page_config(site)
    assert [f["fetch-path"] for f in config["files"]] == ["vfs-files/b_main.py"]
    assert config["auto-open"] == ["/home/pyodide/b_main.py"]  # follows the new file list
    assert refreshed.viewer_config.auto_open == ("/home/pyodide/b_main.py",)
    assert [p.name for p in site.iterdir() if p.name.startswith(viewer.VFS_DIR)] == ["vfs-files"]


def test_the_brand_themes_the_page(tmp_path: Path, cached_lock) -> None:
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\n",
        {
            "_brand.yml": "color:\n  primary: '#B84130'\n  background: '#F8F1E0'\n"
            "  foreground: '#62291F'\nlogo: logo.svg\n",
            "logo.svg": "<svg/>",
        },
    )
    bind(root)
    html = (root / "_site/index.html").read_text(encoding="utf-8")
    # The accent applies in both color schemes; a light palette only in light mode.
    assert "<style>:root { --accent-color: #B84130; --accent-hover: #9c3729; } " in html
    assert (
        '@media (prefers-color-scheme: light) { :root:not([data-theme="dark"]) { '
        "--bg-primary: #F8F1E0;"
    ) in html
    assert 'href="assets/brand/favicon.svg"' in html and "data:image/svg+xml" not in html
    assert '<img src="assets/brand/logo.svg" alt="">' in html


def test_an_online_site_names_its_extra_indexes(tmp_path: Path, cached_lock) -> None:
    # Parent spec, "Offline sites and share links": online, a visitor's own micropip.install()
    # searches PyPI and then packages.index-urls, the indexes bind() resolved against.
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\npackages:\n  index-urls: ['https://pypi.example.org/simple/']\n",
    )
    bind(root)
    config = page_config(root / "_site")
    jsonschema.Draft202012Validator(SCHEMA).validate(config)
    assert config["offline"] is False
    # Without its trailing slash: micropip appends "/<name>/" to an index URL.
    assert config["packages"] == {"repos": ["https://pypi.example.org/simple"]}


def test_repr_is_readable(site_root: Path) -> None:
    text = repr(bind(site_root))
    assert text.startswith("BindResult(") and "1 packages; online; lock" in text


def test_the_lock_is_reused(site_root: Path) -> None:
    assert bind(site_root).lock_updated is True
    assert bind(site_root).lock_updated is False


def test_bind_locked_keeps_a_git_versioned_local_package_at_its_locked_version(
    tmp_path: Path, cached_lock
) -> None:
    # setuptools-scm and hatch-vcs build a new version on every commit, the commit that adds
    # the lock included (the `package` template's `packages.local: [.]`). bind builds a local
    # package as the version the lock recorded, so the generated workflow's `bind --locked`
    # passes (P6a decision `local-packages-keep-their-locked-version`).
    root = tmp_path / "c"
    make_project(root / "mylib", "mylib", "0.1.0", requires=(), scm=True)
    collection(root, "project:\n  name: c\npackages:\n  local: [./mylib]\n", {"a.py": ""})
    assert bind(root).lock_updated is True
    assert bind(root, locked=True).lock_updated is False
    install = page_config(root / "_site")["packages"]["install"]
    assert re.fullmatch(r"wheels/[0-9a-f]{8}/mylib-0\.1\.0\.dev1-py3-none-any\.whl", install[0])


def test_unmatched_include_patterns_warn(tmp_path: Path, cached_lock, capsys) -> None:
    root = collection(tmp_path / "c", "project:\n  name: c\nfiles:\n  include: ['*.R']\n")
    bind(root)
    assert "files.include pattern '*.R' matches no file" in capsys.readouterr().err


def test_a_previous_worker_is_retired(site_root: Path) -> None:
    text = (site_root / "_pyodidarian.yml").read_text(encoding="utf-8")
    (site_root / "_pyodidarian.yml").write_text(
        text + "build:\n  service-worker: true\n", encoding="utf-8"
    )
    bind(site_root)
    site = site_root / "_site"
    assert (site / "sw.js").read_text(encoding="utf-8").startswith("// pyodidarian-sw -")
    assert 'register("sw.js")' in (site / "index.html").read_text(encoding="utf-8")
    (site_root / "_pyodidarian.yml").write_text(text, encoding="utf-8")
    bind(site_root)
    assert (site / "sw.js").read_text(encoding="utf-8").startswith("// pyodidarian-sw (retired)")
    assert 'register("sw.js")' not in (site / "index.html").read_text(encoding="utf-8")


ISOLATION = (
    "/*\n  Cross-Origin-Opener-Policy: same-origin\n  Cross-Origin-Embedder-Policy: require-corp"
)


def test_a_generated_netlify_toml_leaves_isolation_to_headers(site_root: Path) -> None:
    # _headers is the only source of COOP/COEP (parent spec, "Headers"): Netlify reads it on a
    # drag-and-drop of _site/ too, where a netlify.toml in the collection is never uploaded.
    (site_root / "netlify.toml").write_text(
        headers.render_netlify_toml(publish="_site"), encoding="utf-8"
    )
    bind(site_root)
    assert ISOLATION in (site_root / "_site/_headers").read_text(encoding="utf-8")


def test_a_hand_written_netlify_toml_that_sets_isolation_keeps_it(site_root: Path) -> None:
    # Netlify would join the two into `same-origin, same-origin`, which is not a valid value.
    (site_root / "netlify.toml").write_text(
        tomli_w.dumps(
            {
                "build": {"publish": "_site"},
                "headers": [{"for": "/*", "values": dict(headers.ISOLATION)}],
            }
        ),
        encoding="utf-8",
    )
    bind(site_root)
    text = (site_root / "_site/_headers").read_text(encoding="utf-8")
    assert "Cross-Origin-Opener-Policy" not in text
    assert "Cross-Origin-Embedder-Policy" not in text
    assert "/index.html\n  Cache-Control: no-cache" in text  # the cache rules stay


def test_a_netlify_toml_that_sets_only_coop_keeps_coep_in_headers(site_root: Path) -> None:
    # All-or-nothing would drop COEP too, and the site would silently lose isolation.
    (site_root / "netlify.toml").write_text(
        tomli_w.dumps(
            {
                "build": {"publish": "_site"},
                "headers": [{"for": "/*", "values": {"Cross-Origin-Opener-Policy": "same-origin"}}],
            }
        ),
        encoding="utf-8",
    )
    bind(site_root)
    text = (site_root / "_site/_headers").read_text(encoding="utf-8")
    assert "Cross-Origin-Opener-Policy" not in text
    assert "/*\n  Cross-Origin-Embedder-Policy: require-corp\n" in text


def test_the_repository_roots_netlify_toml_is_read_too(tmp_path: Path, cached_lock) -> None:
    # A collection in a repository subdirectory: Netlify reads the repository root's
    # netlify.toml when the base directory is unset.
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    root = collection(repo / "course", BASIC, {"app.py": "print(1)\n"})
    (repo / "netlify.toml").write_text(
        tomli_w.dumps(
            {
                "build": {"publish": "course/_site"},
                "headers": [{"for": "/*", "values": dict(headers.ISOLATION)}],
            }
        ),
        encoding="utf-8",
    )
    bind(root)
    text = (root / "_site/_headers").read_text(encoding="utf-8")
    assert "Cross-Origin-Opener-Policy" not in text
    assert "Cross-Origin-Embedder-Policy" not in text


def cache_control_paths(text: str) -> set[str]:
    """The paths a ``_headers`` file gives a Cache-Control header."""
    paths: set[str] = set()
    current = ""
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        if not line[0].isspace():
            current = line.strip()
        elif line.strip().lower().startswith("cache-control:"):
            paths.add(current)
    return paths


def test_netlify_toml_cache_rules_stay_out_of_headers(site_root: Path) -> None:
    # A hand-written netlify.toml with cache rules of its own: Netlify joins the values of a
    # header both files set (`immutable, ..., immutable`), so those paths leave _headers.
    carried = headers.cache_rules(engine_dir=None)
    (site_root / "netlify.toml").write_text(
        tomli_w.dumps({"headers": [{"for": r.path, "values": dict(r.headers)} for r in carried]}),
        encoding="utf-8",
    )
    bind(site_root)
    text = (site_root / "_site/_headers").read_text(encoding="utf-8")
    paths = cache_control_paths(text)
    assert paths.isdisjoint(r.path for r in carried)
    assert any(p.startswith("/exlibris-py.") for p in paths)  # hashed names stay
    assert ISOLATION in text  # this netlify.toml sets no COOP, so _headers keeps it


def test_clean_false_keeps_files_the_build_does_not_write(site_root: Path) -> None:
    bind(site_root)
    site = site_root / "_site"
    (site / "CNAME").write_text("example.org\n", encoding="utf-8")
    # Stale build-owned files from an older build must not come back: an old bundle, an old
    # Pyodide version, an old plotly.js, and the copy of a file no longer included.
    for rel in (
        "exlibris-py.00000000.js",
        "pyodide/0.0.1/pyodide.mjs",
        "wheels/00000000/old-0.1-py3-none-any.whl",
        "plotly.00000000.min.js",
        "LICENSES/OLD.md",
    ):
        (site / rel).parent.mkdir(parents=True, exist_ok=True)
        (site / rel).write_text("stale", encoding="utf-8")
    (site_root / "_pyodidarian.yml").write_text(
        "project:\n  name: demo\nfiles:\n  include: ['*.py']\npackages:\n  requirements: [numpy]\n",
        encoding="utf-8",
    )  # data/ is no longer included
    assert (site / "vfs-files/data/my data #1.csv").is_file()
    bind(site_root, clean=False)
    assert (site / "CNAME").read_text(encoding="utf-8") == "example.org\n"
    assert not (site / "vfs-files/data/my data #1.csv").exists()
    for rel in (
        "exlibris-py.00000000.js",
        "pyodide/0.0.1/pyodide.mjs",
        "wheels/00000000/old-0.1-py3-none-any.whl",
        "plotly.00000000.min.js",
        "LICENSES/OLD.md",
    ):
        assert not (site / rel).exists(), rel
    bind(site_root)
    assert not (site_root / "_site/CNAME").exists()


def test_persist_edits_reaches_the_page(tmp_path: Path, cached_lock) -> None:
    kept = collection(tmp_path / "kept", "project:\n  name: kept\n")
    bind(kept)
    assert page_config(kept / "_site")["persist-edits"] is True
    fresh = collection(
        tmp_path / "fresh", "project:\n  name: fresh\nrepl:\n  persist-edits: false\n"
    )
    bind(fresh)
    assert page_config(fresh / "_site")["persist-edits"] is False


def test_ui_theme_pins_the_site(tmp_path: Path, cached_lock) -> None:
    auto = collection(tmp_path / "auto", "project:\n  name: auto\n")
    bind(auto)
    html = (auto / "_site/index.html").read_text(encoding="utf-8")
    assert '<html lang="en">' in html and "theme" not in page_config(auto / "_site")
    # A visitor's stored choice is applied before the loading screen is drawn.
    assert html.index(viewer.THEME_SCRIPT) < html.index('<div id="pyodidarian-loading"')
    pinned = collection(tmp_path / "pinned", "project:\n  name: p\nui:\n  theme: dark\n")
    bind(pinned)
    config = page_config(pinned / "_site")
    jsonschema.Draft202012Validator(SCHEMA).validate(config)
    assert config["theme"] == "dark"
    html = (pinned / "_site/index.html").read_text(encoding="utf-8")
    assert '<html lang="en" data-theme="dark">' in html


def test_a_dark_brand_pins_the_site_dark(tmp_path: Path, cached_lock, capsys) -> None:
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nui:\n  theme: light\n  loading:\n    custom-html: <p>hi</p>\n",
        {"_brand.yml": "color:\n  background: '#1a1a2e'\n  foreground: '#e0e0e0'\n"},
    )
    bind(root)
    assert "`ui.theme: light` is ignored" in capsys.readouterr().err
    assert page_config(root / "_site")["theme"] == "dark"
    html = (root / "_site/index.html").read_text(encoding="utf-8")
    assert '<html lang="en" data-theme="dark">' in html
    # One palette for both schemes: the author's loading screen is not pinned to light.
    assert 'aria-live="polite"><p>hi</p>' in html


def test_custom_loading_html_keeps_the_brands_light_colors(tmp_path: Path, cached_lock) -> None:
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nui:\n  loading:\n    custom-html: <p>hi</p>\n",
        {"_brand.yml": "color:\n  background: '#F8F1E0'\n  foreground: '#62291F'\n"},
    )
    bind(root)
    html = (root / "_site/index.html").read_text(encoding="utf-8")
    assert 'style="background: #F8F1E0; color: #62291F; color-scheme: light;"><p>hi</p>' in html


def test_a_brand_with_a_dark_logo_shows_it_in_the_dark_scheme(tmp_path: Path, cached_lock) -> None:
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\n",
        {
            "_brand.yml": "logo:\n  medium:\n    light: light.svg\n    dark: dark.svg\n",
            "light.svg": "<svg/>",
            "dark.svg": "<svg/>",
        },
    )
    bind(root)
    html = (root / "_site/index.html").read_text(encoding="utf-8")
    assert '<img class="pyodidarian-logo-dark" src="assets/brand/logo-dark.svg" alt="">' in html
    assert (root / "_site/assets/brand/logo-dark.svg").is_file()
