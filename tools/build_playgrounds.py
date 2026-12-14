"""Build every included example and an empty REPL into the docs site, as live pages.

    uv run python tools/build_playgrounds.py docs/_site

Run it after `quarto render docs`, which empties docs/_site. docs/gallery/index.qmd links each one.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pyodidarian

# Each example, and where the docs site serves it. The sales example is also the demo that the
# navbar, the home page and the README link.
PLAYGROUNDS = {
    "data-analysis": "demo",
    "basic": "gallery/basic",
    "branded": "gallery/branded",
    "local-package": "gallery/local-package",
    "offline": "gallery/offline",
    "mirror": "gallery/mirror",
}


def build(name: str, work: Path) -> Path:
    """Build one example in ``work`` and return the finished site."""
    root = pyodidarian.collection_example(name, work / name)
    if name == "mirror":  # the mirror that the example makes, not the collection that makes it
        subprocess.run([sys.executable, "make_mirror.py"], cwd=root, check=True)
        return root / "mirror"
    return pyodidarian.bind(root).output


def build_repl(work: Path) -> Path:
    """Build the empty page from ``repl/``, beside this file, and return the finished site."""
    root = shutil.copytree(Path(__file__).parent / "repl", work / "repl")
    return pyodidarian.bind(root).output


def main(site: Path) -> None:
    if not (site / "index.html").is_file():
        sys.exit(f"{site} has no index.html; run `quarto render docs` first")
    with tempfile.TemporaryDirectory() as work:
        built = {where: build(name, Path(work)) for name, where in PLAYGROUNDS.items()}
        built["repl"] = build_repl(Path(work))
        for where, output in built.items():
            shutil.rmtree(site / where, ignore_errors=True)  # a second run without quarto
            shutil.copytree(output, site / where)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
