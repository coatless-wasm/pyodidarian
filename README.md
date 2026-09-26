# pyodidarian

pyodidarian bundles Python files and packages into a static site that runs in the browser on
[Pyodide](https://pyodide.org), using the same four-panel editor as its R sibling,
[webrarian](https://github.com/coatless-wasm/webrarian). The editor itself is
[exlibris](https://github.com/coatless-wasm/exlibris), whose compiled bundle is vendored under
`src/pyodidarian/_vendor/exlibris/` (see `PROVENANCE.json` there for the exact commit).

**Status:** being rewritten from a Node/TypeScript tool into a pure-Python package for PyPI.
The user guide arrives with the build and preview commands; until then this README covers
development only.

## Development

pyodidarian uses [uv](https://docs.astral.sh/uv/). Python 3.11 or newer.

```sh
uv sync                      # create .venv with the runtime and dev dependencies
uv run pytest                # unit tests; no network needed
uv run pytest -m network     # tests that talk to PyPI and the Pyodide CDN
uv run pytest -m micropip    # resolver vs real micropip (needs node and npm)
uv run ruff check            # lint
uv run ruff format           # format
uv run ty check src          # types
uv run coverage run -m pytest && uv run coverage report   # coverage (floor: 85%)
```

`tools/vendor-exlibris.sh` re-vendors the exlibris bundle; never edit the vendored files by hand.

## Licence

AGPL-3.0-only (`LICENSE`), with an additional permission for the files pyodidarian generates
(`EXCEPTION.md`): your generated sites are yours to license as you choose.
