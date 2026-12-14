"""``LICENSES/``: what every generated site and mirror says about the code it holds (M37).

* ``exlibris.md``: the editor's license (AGPL-3.0-only), its runtime exception (reproduced
  verbatim: the bundle's banner calls it ``EXCEPTION.md``) and the exact source commit, from
  the vendored ``PROVENANCE.json``.
* ``THIRD-PARTY-py.md``: the notices of everything bundled into ``exlibris-py.js``, including
  the code nested inside it (exlibris's generator appends those).
* ``pyodide.md``: Pyodide (MPL-2.0) and CPython (PSF) with source links at the exact versions;
  an online site says the runtime is loaded from the CDN instead of bundled.
* ``PACKAGES.md``: one row per package, with its version, the license from its wheel's
  metadata and a source link: PyPI for PyPI packages, the index's project page for a package
  from another index, and for Pyodide distribution
  packages the pyodide-recipes directory they were built from, at the tag of that Pyodide
  release (shared libraries and ``-tests`` archives are not wheels and have no metadata; their
  recipe states the license).
* ``pyodidarian.md``: pyodidarian's output exception: the site itself is yours to license.
  (Not ``EXCEPTION.md``, the name the exlibris banner uses for exlibris's own exception.)
* ``index.html``: a page listing them, so the ``LICENSES/`` link works on any static host.

The names match webrarian's ``LICENSES/`` (``THIRD-PARTY-r.md``, ``webR.md`` and
``webrarian.md`` there).
"""

from __future__ import annotations

import email.parser
import html
import json
import shutil
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from pyodidarian.config import parse_github_spec
from pyodidarian.engine import CDN_TEMPLATE, PyodideVersion
from pyodidarian.resolver.index import PYPI, project_url
from pyodidarian.resolver.pyodide_lock import PyodideLock
from pyodidarian.resolver.resolve import ClosureEntry

LICENSES_DIR = "LICENSES"
EXLIBRIS_SOURCE = "https://github.com/coatless-wasm/exlibris/tree/{commit}"
PYODIDE_SOURCE = "https://github.com/pyodide/pyodide/tree/{version}"
CPYTHON_SOURCE = "https://github.com/python/cpython/tree/v{python}"
PYODIDE_RECIPE = "https://github.com/pyodide/pyodide-recipes/tree/{tag}/packages/{recipe}"
PYODIDE_PACKAGE_LIST = "https://pyodide.org/en/{version}/usage/packages-in-pyodide.html"
# The pyodide-recipes tag each tested Pyodide release was built from: the release's
# Makefile.envs sets PYODIDE_PREBUILT_PACKAGES_BASE to .../releases/download/<tag>.
RECIPE_TAGS = {"314.0.2": "314-20260629", "314.0.7": "314-20260911", "314.0.8": "314-20260911"}
SEE_RECIPE = "see the Pyodide recipe"
_DATA = resources.files("pyodidarian") / "_data" / "licenses"
_VENDOR = resources.files("pyodidarian") / "_vendor" / "exlibris"


@dataclass(frozen=True)
class PackageNotice:
    """One row of ``PACKAGES.md``. ``license`` is empty for a package the site does not bundle."""

    name: str
    version: str
    license: str
    source: str
    shipped: bool


def wheel_license(path: Path) -> str:
    """The license a wheel's METADATA declares: ``License-Expression``, else a short
    ``License`` field, else its ``License ::`` classifiers; ``"not stated"`` otherwise.

    A Pyodide shared library or ``-tests`` archive (``.zip``, ``.tar``) is not a wheel and has
    no metadata: :data:`SEE_RECIPE`, since its source link is the recipe."""
    if not Path(path).name.endswith(".whl"):
        return SEE_RECIPE
    try:
        with zipfile.ZipFile(path) as zf:
            name = next(
                n for n in zf.namelist() if n.count("/") == 1 and n.endswith(".dist-info/METADATA")
            )
            meta = email.parser.Parser().parsestr(zf.read(name).decode("utf-8", "replace"))
    except (OSError, zipfile.BadZipFile, StopIteration):
        return "not stated"
    expression = (meta.get("License-Expression") or "").strip()
    if expression:
        return expression
    text = (meta.get("License") or "").strip()
    if text and "\n" not in text and len(text) <= 80:
        return text
    classifiers = [
        c.split("::")[-1].strip()
        for c in meta.get_all("Classifier") or []
        if c.startswith("License ::")
    ]
    return " / ".join(classifiers) if classifiers else "not stated"


def distribution_source(name: str, pyodide_version: str) -> str:
    """The pyodide-recipes directory a Pyodide distribution package was built from, at the
    tag that release used; the release's package list when the tag is not known.

    ``name`` is the lock's own spelling (``Pillow``, ``bilby.cython``), which is how the
    recipe directory is named; a ``-tests`` archive comes from its package's recipe.
    """
    tag = RECIPE_TAGS.get(pyodide_version)
    if tag is None:
        return PYODIDE_PACKAGE_LIST.format(version=pyodide_version)
    return PYODIDE_RECIPE.format(tag=tag, recipe=name.removesuffix("-tests"))


def package_source(
    entry: ClosureEntry,
    *,
    lock: PyodideLock | None = None,
    pyodide_version: str | None = None,
) -> str:
    """Where a package's source lives. A distribution package links its Pyodide recipe when
    ``pyodide_version`` is given (``lock`` supplies the recipe's spelling of the name); PyPI
    has no page for Pyodide's own builds, shared libraries and test archives. A package from
    one of ``packages.index-urls`` links its project page on that index: PyPI may have no
    project of that name, or another project with it."""
    if entry.source == "github" and entry.origin:
        owner, repo, subdir, _ = parse_github_spec(entry.origin)
        tree = f"https://github.com/{owner}/{repo}/tree/{entry.commit or 'HEAD'}"
        return f"{tree}/{subdir}" if subdir else tree
    if entry.source == "local":
        return f"built from {entry.origin} in this collection"
    if entry.source == "distribution" and pyodide_version is not None:
        found = lock.get(entry.name) if lock is not None else None
        return distribution_source(found.display_name if found else entry.name, pyodide_version)
    if entry.index_url and entry.index_url.rstrip("/") != PYPI.rstrip("/"):
        return project_url(entry.index_url, entry.name)
    return f"https://pypi.org/project/{entry.name}/{entry.version}/"


def _table(rows: Sequence[PackageNotice], *, with_license: bool) -> list[str]:
    def cell(text: str) -> str:
        return text.replace("|", "\\|").replace("\n", " ")

    if with_license:
        out = ["| Package | Version | License | Source |", "|---|---|---|---|"]
        out += [
            f"| {cell(r.name)} | {cell(r.version)} | {cell(r.license)} | {cell(r.source)} |"
            for r in rows
        ]
    else:
        out = ["| Package | Version | Source |", "|---|---|---|"]
        out += [f"| {cell(r.name)} | {cell(r.version)} | {cell(r.source)} |" for r in rows]
    return out


def packages_md(notices: Sequence[PackageNotice]) -> str:
    shipped = [n for n in notices if n.shipped]
    runtime = [n for n in notices if not n.shipped]
    lines = ["# Python packages", ""]
    if shipped:
        lines += [
            "These wheels are part of this site. Each keeps its own license files inside the "
            "wheel (`*.dist-info/licenses/`).",
            "",
            *_table(shipped, with_license=True),
            "",
        ]
    if runtime:
        lines += [
            "These packages are installed when the page opens, from the Pyodide CDN or PyPI; "
            "they are not part of this site's files.",
            "",
            *_table(runtime, with_license=False),
            "",
        ]
    if not notices:
        lines += ["This site installs no Python packages.", ""]
    return "\n".join(lines)


def exlibris_md() -> str:
    provenance = json.loads((_VENDOR / "PROVENANCE.json").read_text(encoding="utf-8"))
    commit = provenance["exlibrisCommit"]
    exception = (_VENDOR / "EXCEPTION.md").read_text(encoding="utf-8").strip()
    license_text = (_VENDOR / "LICENSE").read_text(encoding="utf-8").strip()
    return "\n".join(
        [
            "# exlibris",
            "",
            f"This site's editor is exlibris {provenance['exlibrisVersion']} "
            f"(commit `{commit}`, {provenance['exlibrisRef']}): the `exlibris-py` script and "
            "stylesheet next to `index.html`.",
            "",
            "- License: GNU Affero General Public License v3.0 only, with the exlibris runtime "
            "exception below.",
            f"- Source code: {EXLIBRIS_SOURCE.format(commit=commit)}",
            "- Notices for the code bundled into it: [THIRD-PARTY-py.md](THIRD-PARTY-py.md)",
            "",
            "The exception the bundle's banner calls `EXCEPTION.md` is reproduced here "
            "verbatim. pyodidarian's own exception for the files it generated is in "
            "[pyodidarian.md](pyodidarian.md).",
            "",
            exception,
            "",
            "## GNU Affero General Public License v3.0",
            "",
            "```text",
            license_text,
            "```",
            "",
        ]
    )


def pyodide_md(version: PyodideVersion, *, offline: bool) -> str:
    pyodide_src = PYODIDE_SOURCE.format(version=version.version)
    cpython_src = CPYTHON_SOURCE.format(python=version.python)
    lines = [f"# Pyodide {version.version} and CPython {version.python}", ""]
    if offline:
        lines += [
            f"This site includes the Pyodide {version.version} runtime (`pyodide/"
            f"{version.version}/`: `pyodide.js`, `pyodide.mjs`, `pyodide.asm.mjs`, "
            "`pyodide.asm.wasm`, `python_stdlib.zip`).",
            "",
            f"- Pyodide is licensed under the Mozilla Public License 2.0 (text below). Source: "
            f"{pyodide_src}",
            f"- The CPython {version.python} interpreter and standard library inside it are "
            f"licensed under the Python Software Foundation License (text below). Source: "
            f"{cpython_src}",
            "",
            "## Mozilla Public License 2.0",
            "",
            "```text",
            (_DATA / "MPL-2.0.txt").read_text(encoding="utf-8").strip(),
            "```",
            "",
            f"## CPython {version.python} license",
            "",
            "```text",
            (_DATA / "CPython-LICENSE.txt").read_text(encoding="utf-8").strip(),
            "```",
            "",
        ]
    else:
        lines += [
            f"This site loads the Pyodide {version.version} runtime from "
            f"{CDN_TEMPLATE.format(version=version.version)} when the page opens; the runtime is "
            "not part of this site's files.",
            "",
            f"- Pyodide: Mozilla Public License 2.0. Source: {pyodide_src}",
            f"- CPython {version.python}: Python Software Foundation License. "
            f"Source: {cpython_src}",
            "",
        ]
    return "\n".join(lines)


_INDEX = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Licenses</title>
<style>body{{font-family:system-ui,sans-serif;max-width:40rem;margin:2rem auto;padding:0 1rem}}
</style></head>
<body>
<h1>Licenses</h1>
<p>The code this site holds, and the terms it comes under.</p>
<ul>
{items}
</ul>
</body>
</html>
"""

_DESCRIPTIONS = {
    "exlibris.md": (
        "exlibris, the editor (AGPL-3.0-only with a runtime exception, the EXCEPTION.md its "
        "banner names, reproduced here)"
    ),
    "THIRD-PARTY-py.md": "Code bundled into the editor, and the code nested inside it",
    "pyodide.md": "Pyodide and CPython",
    "PACKAGES.md": "Python packages",
    "pyodidarian.md": "pyodidarian's output exception: this site is not covered by the AGPL",
}


def write_licenses(
    site: Path,
    *,
    version: PyodideVersion,
    offline: bool,
    notices: Sequence[PackageNotice],
) -> list[Path]:
    """Write ``LICENSES/`` into ``site``; return the files written."""
    directory = Path(site) / LICENSES_DIR
    directory.mkdir(parents=True, exist_ok=True)
    texts = {
        "exlibris.md": exlibris_md(),
        "pyodide.md": pyodide_md(version, offline=offline),
        "PACKAGES.md": packages_md(notices),
        # The repository's EXCEPTION.md, under the name webrarian's webrarian.md matches.
        "pyodidarian.md": (_DATA / "EXCEPTION.md").read_text(encoding="utf-8"),
    }
    for name, text in texts.items():
        (directory / name).write_text(text, encoding="utf-8")
    with (
        (_VENDOR / "THIRD-PARTY-py.md").open("rb") as src,
        (directory / "THIRD-PARTY-py.md").open("wb") as dst,
    ):
        shutil.copyfileobj(src, dst)
    items = "\n".join(
        f'<li><a href="{html.escape(name)}">{html.escape(name)}</a>: {html.escape(text)}</li>'
        for name, text in _DESCRIPTIONS.items()
    )
    (directory / "index.html").write_text(_INDEX.format(items=items), encoding="utf-8")
    names = [*texts, "THIRD-PARTY-py.md", "index.html"]
    return [directory / name for name in sorted(names)]
