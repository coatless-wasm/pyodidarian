"""Build an air-gapped Pyodide REPL whose package index holds this collection's packages.

Run it from this directory:

    python make_mirror.py

which is the same as `pyodidarian collection-mirror mirror -p numpy -p tabulate`. Preview it
with `pyodidarian reading-room mirror`; inside, `import micropip` and
`await micropip.install("tabulate")` install from the mirror, with no network.
"""

from pathlib import Path

import pyodidarian

here = Path(__file__).resolve().parent
config = pyodidarian.collection_settings(here)
pyodidarian.collection_mirror(here / "mirror", packages=list(config.packages.requirements))
