"""Generate the docs' data files from the code, so the docs cannot drift from it.

* ``docs/_variables.yml``: the vendored exlibris pin (from ``PROVENANCE.json``), the Pyodide
  versions (from ``_data/pyodide-versions.json``) and the package version, read in the guides
  with ``{{< var ... >}}``. No guide names a pin by hand (M49).
* ``docs/configuration.qmd``: every ``_pyodidarian.yml`` key, its type and its default, from
  ``config.SCHEMA`` and the defaults ``parse_config`` fills in.

Usage: ``uv run python tools/gen_docs_data.py`` rewrites both files; ``--check`` exits 1 when
either is out of date (CI and ``tests/test_docs.py`` run the check).
"""

from __future__ import annotations

import json
import sys
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from pyodidarian import __version__, engine
from pyodidarian.config import SCHEMA, parse_config

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"

DESCRIPTIONS = {
    "project.name": "The page title and the name the editor shows.",
    "project.description": "The page's meta description (unless `ui.meta.description` is set).",
    "pyodide.version": "The Pyodide release. Unset: the newest tested version.",
    "packages.requirements": "PEP 508 requirements, from the Pyodide distribution or PyPI.",
    "packages.requirements-file": "A requirements.txt whose entries are added to the list.",
    "packages.local": "Directories of pure-Python projects, built into wheels at bind time.",
    "packages.github": "`owner/repo[/subdir][@ref]` projects, downloaded and built at bind time.",
    "packages.index-urls": "Extra package indexes (PEP 691 or 503), searched after PyPI.",
    "packages.extras": "`ignore` drops extras on Pyodide-distribution packages, as micropip does.",
    "files.include": "Files, directories (`data/`) and patterns (`**/*.py`) the site bundles.",
    "files.exclude": "Patterns taken back out of `files.include`.",
    "files.mount-point": "The directory the files appear under in the browser.",
    "repl.startup-script": "A bundled file run once at start-up, before anything opens.",
    "repl.auto-open": "Bundled files opened in the editor. Unset: the first `.py` file.",
    "repl.auto-run": "Bundled files run after start-up.",
    "repl.share-links": "What a share link may do: `open`, `fixed` or `off`.",
    "repl.persist-edits": (
        "Keep each visitor's edits to the open files in their own browser and restore them on "
        "their next visit; the viewer's Reset files button puts the site's files back. Any code "
        "that runs on the site's address can read the stored edits, including code a share link "
        "brings. `false` starts every visit from the site's files."
    ),
    "repl.panels.editor": "Show the editor.",
    "repl.panels.terminal": "Show the terminal.",
    "repl.panels.files": "Show the Files tab.",
    "repl.panels.plot": "Show the plot and output tabs.",
    "repl.panels.environment": "Show the Environment tab.",
    "ui.theme": (
        "The color scheme. `auto` shows a Settings gear and follows each visitor's choice, "
        "then their system. `light` or `dark` pins the site to that scheme and hides the gear."
    ),
    "ui.loading.message": "The line shown while the page starts.",
    "ui.loading.custom-html": (
        "HTML that replaces the loading screen's contents; the screen and its status line, "
        "where a load failure and the Reload button appear, stay."
    ),
    "ui.custom-css": "A stylesheet added after the theme.",
    "ui.meta.title": "The page title (default: `project.name`).",
    "ui.meta.description": "The meta description for search engines and link previews.",
    "ui.meta.og-image": "A link-preview image: a URL, or a file (needs `ui.meta.site-url`).",
    "ui.meta.og-type": "The link preview's Open Graph type.",
    "ui.meta.site-url": "The address the site is published at.",
    "ui.meta.twitter-card": "`summary` or `summary_large_image`.",
    "brand": "A brand.yml file (default `_brand.yml`) or an inline brand.yml mapping.",
    "build.output-dir": "Where the site is written, inside the collection.",
    "build.offline": (
        "Vendor the Pyodide runtime and every wheel: the site never asks another origin, even "
        "for a visitor's or a share link's packages."
    ),
    "build.clean": (
        "Replace the whole previous site. `false` keeps files you added to it (a `CNAME`, "
        "say), never an old copy of a file the build writes."
    ),
    "build.service-worker": (
        "Add a service worker that caches the site's own files, the runtime too when "
        "offline (for GitHub Pages)."
    ),
}


def _kind(leaf: Any) -> str:
    if isinstance(leaf, tuple):
        return "one of " + ", ".join(f"`{c}`" for c in leaf[1])
    return {
        "str": "text",
        "str?": "text or null",
        "bool": "`true` or `false`",
        "list": "list",
        "list?": "list or null",
        "brand": "path or mapping",
    }[leaf]


def _leaves(schema: dict[str, Any], prefix: str = "") -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    for key, value in schema.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            out += _leaves(value, path + ".")
        else:
            out.append((path, value))
    return out


def _default(path: str, defaults: dict[str, Any]) -> str:
    if path == "project.name":
        return "the directory name"
    node: Any = defaults
    for part in path.split("."):
        node = node[part]
    if node is None:
        return "null"
    if isinstance(node, bool):
        return "`true`" if node else "`false`"
    if isinstance(node, list):
        return "`[]`" if not node else f"`{json.dumps(node)}`"
    if node == "":
        return '`""`'
    return f"`{node}`"


def configuration_qmd() -> str:
    defaults = parse_config({}, root=Path("example")).to_dict()
    lines = [
        "---",
        "title: Configuration reference",
        "description: Every _pyodidarian.yml setting, its type and its default.",
        "---",
        "",
        "<!-- Generated by tools/gen_docs_data.py from pyodidarian.config.SCHEMA; do not edit. -->",
        "",
        "Keys are lowercase with hyphens. A value of the wrong type is an error that names the "
        "key; an unknown key is a warning that suggests the nearest real key (the `brand:` "
        "subtree follows brand.yml and is not checked). `pyodidarian settings-set KEY=VALUE` "
        "and `settings_set()` rewrite the file, which drops its comments.",
        "",
        "| Key | Type | Default | Meaning |",
        "|---|---|---|---|",
    ]
    for path, leaf in _leaves(SCHEMA):
        meaning = DESCRIPTIONS[path]
        lines.append(f"| `{path}` | {_kind(leaf)} | {_default(path, defaults)} | {meaning} |")
    return "\n".join(lines) + "\n"


def variables_yml() -> str:
    provenance = json.loads(
        (resources.files("pyodidarian") / "_vendor/exlibris/PROVENANCE.json").read_text("utf-8")
    )
    data = {
        "version": __version__,
        "exlibris": {
            "commit": provenance["exlibrisCommit"],
            "short": provenance["exlibrisCommit"][:7],
            "ref": provenance["exlibrisRef"],
            "version": provenance["exlibrisVersion"],
        },
        "pyodide": {
            "default": engine.default_version().version,
            "python": engine.default_version().python,
            "tested": ", ".join(v.version for v in engine.tested_versions()),
        },
    }
    header = "# Generated by tools/gen_docs_data.py; do not edit.\n"
    return header + yaml.safe_dump(data, sort_keys=False)


FILES = {DOCS / "configuration.qmd": configuration_qmd, DOCS / "_variables.yml": variables_yml}


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = []
    for path, render in FILES.items():
        text = render()
        current = path.read_text(encoding="utf-8") if path.is_file() else None
        if current == text:
            continue
        if check:
            stale.append(path.relative_to(ROOT).as_posix())
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"wrote {path.relative_to(ROOT).as_posix()}")
    if stale:
        print(
            f"out of date: {', '.join(stale)}; run `uv run python tools/gen_docs_data.py`",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
