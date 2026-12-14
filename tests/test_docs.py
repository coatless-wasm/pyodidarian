"""The docs are checked against the code: every YAML block loads, generated pages are
current, the reference covers the whole API, and no guide hand-writes the exlibris pin."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from xml.etree import ElementTree

import pytest
import yaml

import pyodidarian
from pyodidarian import brand, cli
from pyodidarian.config import load_yaml, parse_config

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
GALLERY = DOCS / "gallery" / "index.qmd"
PAGES = [*sorted(DOCS.glob("*.qmd")), GALLERY, ROOT / "README.md"]
BLOCK = re.compile(r"^```\{?\.?yaml([^}\n]*)\}?\n(.*?)^```", re.MULTILINE | re.DOTALL)


def blocks() -> list[tuple[str, str, str]]:
    out = []
    for page in PAGES:
        text = page.read_text(encoding="utf-8")
        for attrs, body in BLOCK.findall(text):
            name = re.search(r'filename="([^"]+)"', attrs)
            out.append((page.name, name.group(1) if name else "", body))
    return out


BLOCKS = blocks()


def test_the_guides_have_yaml_to_check() -> None:
    assert len(BLOCKS) >= 10


@pytest.mark.parametrize(("page", "filename", "body"), BLOCKS, ids=lambda v: str(v)[:40])
def test_every_yaml_block_loads(page: str, filename: str, body: str, tmp_path: Path) -> None:
    data = load_yaml(body, source=f"{page} ({filename or 'yaml'})")
    if filename in ("", "_pyodidarian.yml"):
        config = parse_config(data or {}, root=tmp_path, source=page)
        assert config.warnings == (), f"{page}: {config.warnings}"
    elif filename == "_brand.yml":
        assert isinstance(brand.normalize_brand(data), dict)
    else:
        assert data is not None, f"{page}: empty {filename}"


def _tool(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"tools/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _generator():
    return _tool("gen_docs_data")


def test_generated_pages_are_current() -> None:
    gen = _generator()
    assert (DOCS / "configuration.qmd").read_text(encoding="utf-8") == gen.configuration_qmd(), (
        "run `uv run python tools/gen_docs_data.py`"
    )
    assert (DOCS / "_variables.yml").read_text(encoding="utf-8") == gen.variables_yml()


def test_every_navbar_page_exists() -> None:
    site = yaml.safe_load((DOCS / "_quarto.yml").read_text(encoding="utf-8"))
    left = site["website"]["navbar"]["left"]
    pages = [i["href"] for i in left if "href" in i] + [p for i in left for p in i.get("menu", [])]
    for page in pages:
        if not page.startswith(("reference/", "https://")):
            assert (DOCS / page).is_file(), page
    guides = {
        "getting-started.qmd",
        "files.qmd",
        "packages.qmd",
        "customization.qmd",
        "deployment.qmd",
        "mirror.qmd",
        "troubleshooting.qmd",
        "ecosystem.qmd",
    }
    assert guides <= set(pages)


def reference_entries() -> list[str]:
    """The object paths the quartodoc sections list (a string, or a mapping's ``name``)."""
    site = yaml.safe_load((DOCS / "_quarto.yml").read_text(encoding="utf-8"))
    return [
        entry["name"] if isinstance(entry, dict) else entry
        for section in site["quartodoc"]["sections"]
        for entry in section["contents"]
    ]


def test_the_reference_covers_the_public_api() -> None:
    listed = [entry.rsplit(".", 1)[-1] for entry in reference_entries()]
    assert sorted(listed) == sorted(n for n in pyodidarian.__all__ if n != "__version__")


def test_no_reference_page_documents_a_module() -> None:
    # `pyodidarian.bind` is the function at run time, but griffe resolves `bind` to the
    # submodule, whose page would list every helper in it; `bind.bind` names the function.
    griffe = pytest.importorskip("griffe", reason="needs the docs group: uv sync --group docs")
    package = griffe.load("pyodidarian")
    for entry in reference_entries():
        assert not package[entry].is_module, f"{entry} documents a module"


def test_no_guide_names_the_exlibris_pin_by_hand() -> None:
    # M49: the pin comes from PROVENANCE.json through docs/_variables.yml.
    for page in PAGES:
        text = page.read_text(encoding="utf-8")
        assert not re.search(r"\b[0-9a-f]{40}\b", text), page.name
        assert "vendored-20" not in text, page.name


def test_guides_use_headings_and_not_bold_lines() -> None:
    # A heading is in the page's table of contents and has a link of its own; bold text is not.
    for page in PAGES:
        text = re.sub(r"^```.*?^```", "", page.read_text(encoding="utf-8"), flags=re.M | re.S)
        assert not re.search(r"(?:\A|\n\n)\*\*", text), page.name


def test_the_guides_describe_python_in_a_worker() -> None:
    # exlibris 0.1.0 runs Pyodide in a Worker (P2): a busy loop no longer freezes the page,
    # Restart Python stops it everywhere, and input() cannot ask the visitor.
    for page in PAGES:
        assert "main thread" not in page.read_text(encoding="utf-8"), page.name
    troubleshooting = (DOCS / "troubleshooting.qmd").read_text(encoding="utf-8")
    assert "Restart Python" in troubleshooting
    assert "EOFError" in troubleshooting
    assert "Restart Python" in (DOCS / "deployment.qmd").read_text(encoding="utf-8")


def test_the_demo_is_linked_from_the_navbar_the_home_page_and_the_readme() -> None:
    demo = "https://coatless-wasm.github.io/pyodidarian/demo/"
    navbar = yaml.safe_load((DOCS / "_quarto.yml").read_text(encoding="utf-8"))["website"]["navbar"]
    # Absolute: quarto leaves a link to a folder it does not render as written, so a relative
    # one would break on the pages under reference/.
    assert {"text": "Demo", "href": demo} in navbar["left"]
    assert demo in (DOCS / "index.qmd").read_text(encoding="utf-8")
    assert demo in (DOCS.parent / "README.md").read_text(encoding="utf-8")


def test_the_commands_page_covers_the_command_line() -> None:
    # Every command and every option of `pyodidarian --help`, and the Python name beside it.
    page = (DOCS / "commands.qmd").read_text(encoding="utf-8")
    for name, command in cli.cli.commands.items():
        assert re.search(rf"`pyodidarian {re.escape(name)}\b", page), name
        assert f"`{name.replace('-', '_')}()`" in page, name
        for param in command.params:
            for opt in (*param.opts, *param.secondary_opts):
                if opt.startswith("--") and opt != "--help":
                    assert f"`{opt}" in page or f" {opt}" in page, f"{name} {opt}"
    listed = set(re.findall(r"`pyodidarian ([a-z][a-z-]+)", page))
    assert listed <= set(cli.cli.commands), "the page names a command that does not exist"
    navbar = (DOCS / "_quarto.yml").read_text(encoding="utf-8")
    assert "commands.qmd" in navbar


SITE = "https://coatless-wasm.github.io/pyodidarian/"
IMAGES = DOCS / "images"
LOGOS = [f"pyodidarian-logo-{s}-{k}.svg" for s in ("light", "dark") for k in ("static", "animated")]


def test_the_gallery_opens_every_example() -> None:
    playgrounds = _tool("build_playgrounds").PLAYGROUNDS
    examples = {path.name for path in (ROOT / "src/pyodidarian/examples").iterdir()}
    assert set(playgrounds) == examples
    gallery = GALLERY.read_text(encoding="utf-8")
    for name, where in playgrounds.items():
        assert f"]({SITE}{where}/)" in gallery, name
    shown = re.findall(r"\((images/[^)]+)\)", gallery)
    assert {f"images/{n}-{s}.webp" for n in examples for s in ("light", "dark")} <= set(shown)
    assert all((GALLERY.parent / image).is_file() for image in shown)
    navbar = yaml.safe_load((DOCS / "_quarto.yml").read_text(encoding="utf-8"))["website"]["navbar"]
    assert {"text": "Gallery", "href": "gallery/index.qmd"} in navbar["left"]


def test_the_docs_site_links_an_empty_repl() -> None:
    # No file of ours may sit beside the code a share link brings.
    assert not pyodidarian.collection_files(ROOT / "tools/repl").files
    repl = f"{SITE}repl/"
    navbar = yaml.safe_load((DOCS / "_quarto.yml").read_text(encoding="utf-8"))["website"]["navbar"]
    assert {"text": "REPL", "href": repl} in navbar["left"]
    for page in (DOCS / "index.qmd", GALLERY, DOCS / "customization.qmd", ROOT / "README.md"):
        assert f"]({repl})" in page.read_text(encoding="utf-8"), page.name


def test_example_scripts_name_the_button_that_runs_a_whole_file() -> None:
    # Run sends the statement at the cursor, and at the top of a file that is its docstring.
    source = ROOT / "src/pyodidarian"
    for path in [*source.glob("examples/**/*.py"), *source.glob("_templates/**/*.py")]:
        assert not re.search(r"press run(?! all)", path.read_text(encoding="utf-8"), re.I), path


def test_the_site_shows_the_logo() -> None:
    website = yaml.safe_load((DOCS / "_quarto.yml").read_text(encoding="utf-8"))["website"]
    assert (DOCS / website["favicon"]).is_file()
    assert (DOCS / website["navbar"]["logo"]).is_file()
    home = (DOCS / "index.qmd").read_text(encoding="utf-8")
    for name in ("pyodidarian-logo-light-animated.svg", "pyodidarian-logo-dark-animated.svg"):
        assert f"images/{name}" in home


@pytest.mark.parametrize(
    "name", [*LOGOS, "hero-light.svg", "hero-dark.svg", "open-in-pyodidarian.svg"]
)
def test_logo_and_hero_stand_alone(name: str) -> None:
    # GitHub and PyPI show them as images, where an SVG can load nothing and run no script.
    svg = (IMAGES / name).read_text(encoding="utf-8")
    root = ElementTree.fromstring(svg)
    tags = {element.tag.rpartition("}")[2] for element in root.iter()}
    assert {"title", "desc"} <= tags
    assert not tags & {"script", "image", "foreignObject"}
    assert re.findall(r"https?://[^\"' )]+", svg) == ["http://www.w3.org/2000/svg"]
    assert ("@keyframes" in svg) == name.endswith("-animated.svg")
    if "@keyframes" in svg:
        assert "prefers-reduced-motion:reduce" in svg


def test_no_docs_figure_wears_webrarians_brick() -> None:
    # The two packages share figures, not colors. ecosystem.svg draws webrarian, in brick.
    brick = {
        path.name for path in IMAGES.glob("*.svg") if "#B84130" in path.read_text(encoding="utf-8")
    }
    assert brick == {"ecosystem.svg"}
    for theme in ("theme.scss", "theme-dark.scss"):
        assert "#B84130" not in (DOCS / theme).read_text(encoding="utf-8")
