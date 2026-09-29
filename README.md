# pyodidarian

pyodidarian turns a folder of Python files and a list of packages into a static website
where visitors run your code in the browser, on [Pyodide](https://pyodide.org). The site
has an editor, a terminal, a files panel and a plot pane, with your files already loaded and
your packages already installed. It is plain files: publish it on GitHub Pages, Netlify or
any web host, or build it to work with no network at all.

It is the Python sibling of the R package
[webrarian](https://github.com/coatless-wasm/webrarian), with the same editor
([exlibris](https://github.com/coatless-wasm/exlibris)) and the same function names.

## Install

```sh
pip install pyodidarian
# or, as a stand-alone command:
uv tool install pyodidarian
```

Python 3.11 or newer. Nothing else is needed to build a site; building a local package into
a wheel also uses `uv` or `pip`.

## Quick start

```sh
pyodidarian catalog my-site --template data-analysis   # write _pyodidarian.yml and starter files
cd my-site
pyodidarian acquire-package seaborn                    # checked against Pyodide before it is added
pyodidarian bind                                       # build the site into _site/
pyodidarian reading-room --watch                       # preview it; rebuilds as you edit
pyodidarian circulate-via-github                       # a workflow that publishes to GitHub Pages
```

Or from Python:

```python
import pyodidarian

pyodidarian.catalog("my-site", template="data-analysis")
pyodidarian.acquire_package("seaborn", path="my-site")
result = pyodidarian.bind("my-site")
room = pyodidarian.reading_room("my-site", block=False)
```

A collection is a directory with a `_pyodidarian.yml`:

```yaml
project:
  name: fuel-economy
packages:
  requirements: [numpy, pandas, matplotlib, "tabulate==0.9.0"]
files:
  include: ["*.py", data/, "notebooks/*.ipynb"]
repl:
  auto-open: [analysis.py]
  share-links: open
build:
  offline: false
```

`bind` writes `pylock.pyodidarian.toml`, the exact version of every package; commit it, and
CI builds with `pyodidarian bind --locked`. `build.offline: true` puts the Pyodide runtime and
every wheel into the site, so it makes no request to any other site.

The API is experimental before 1.0: later releases may change it, with deprecation warnings
where practical.

## Commands

| Command | Python |
|---|---|
| `pyodidarian catalog [PATH]` | `catalog()` |
| `pyodidarian acquire-package` / `withdraw-package` | `acquire_package()` / `withdraw_package()` |
| `pyodidarian acquire-file` / `withdraw-file` | `acquire_file()` / `withdraw_file()` |
| `pyodidarian collection-packages` / `collection-files` / `collection-settings` | `collection_packages()` / `collection_files()` / `collection_settings()` |
| `pyodidarian settings-get KEY` / `settings-set KEY=VALUE` | `settings_get()` / `settings_set()` |
| `pyodidarian bind [--offline] [--upgrade] [--locked]` | `bind()` |
| `pyodidarian reading-room [--watch] [--port N]` | `reading_room()`, `reading_room_close()` |
| `pyodidarian circulate-via-github` / `circulate-via-netlify` | `circulate_via_github()` / `circulate_via_netlify()` |
| `pyodidarian collection-mirror DEST` | `collection_mirror()` |
| `pyodidarian check-inventory` / `diagnose-collection` | `check_inventory()` / `diagnose_collection()` |
| `pyodidarian clean-shelves` / `collection-example NAME` | `clean_shelves()` / `collection_example()` |
| `pyodidarian pyodide-cache-info` / `pyodide-cache-clear` | `pyodide_cache_info()` / `pyodide_cache_clear()` |

Exit codes: 0 for success, 1 for a failure, 2 for a usage error. `--quiet` and `--verbose`
go before the command.

## Documentation

The guides (files and notebooks, packages and the lock, branding, deployment, offline
mirrors, troubleshooting) and the reference are at
<https://coatless-wasm.github.io/pyodidarian/>.

## Development

pyodidarian uses [uv](https://docs.astral.sh/uv/).

```sh
uv sync                                  # .venv with the runtime and dev dependencies
uv run pytest                            # unit tests; no network needed
uv run pytest -m e2e                     # build every example, online and offline (network)
uv run playwright install chromium firefox webkit
uv run pytest -m browser --browser chromium   # drive built sites in a browser (network)
uv run pytest -m micropip                # resolver vs real micropip (needs node and npm)
uv run ruff check && uv run ruff format --check && uv run ty check src
uv run coverage run -m pytest && uv run coverage report   # floor: 85%
uv sync --group docs && uv run python tools/gen_docs_data.py
(cd docs && uv run quartodoc build && quarto render)      # the docs site, into docs/_site
```

`tools/vendor-exlibris.sh` re-vendors the exlibris bundle; never edit
`src/pyodidarian/_vendor/exlibris/` by hand. Then run `uv run python tools/gen_docs_data.py`:
`docs/_variables.yml` carries the vendored commit, ref and version, and
`tests/test_docs.py` fails until it is regenerated.

## License

AGPL-3.0-only (`LICENSE`), with an additional permission for the files pyodidarian
generates (`EXCEPTION.md`): your sites are yours to license as you choose. Every site lists
the licenses of what it ships in its `LICENSES/` folder.
