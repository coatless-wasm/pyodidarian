# pyodidarian <a href="https://coatless-wasm.github.io/pyodidarian/"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/coatless-wasm/pyodidarian/main/docs/images/pyodidarian-logo-dark-animated.svg"><img src="https://raw.githubusercontent.com/coatless-wasm/pyodidarian/main/docs/images/pyodidarian-logo-light-animated.svg" align="right" height="139" alt="pyodidarian website"></picture></a>

pyodidarian turns Python files, data and a list of packages into a static website where
Python runs in the visitor's browser, on [Pyodide](https://pyodide.org). Visitors get an
editor, a terminal, your files and your plots, with nothing to install. Nothing runs on a
server, so any static host will do.

Try the [live demo](https://coatless-wasm.github.io/pyodidarian/demo/), open another example
in the [gallery](https://coatless-wasm.github.io/pyodidarian/gallery/) or write your own code in
the [empty REPL](https://coatless-wasm.github.io/pyodidarian/repl/).

<picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/coatless-wasm/pyodidarian/main/docs/images/hero-dark.svg"><img src="https://raw.githubusercontent.com/coatless-wasm/pyodidarian/main/docs/images/hero-light.svg" alt="An open pop-up book. On the left page stand paper cut-outs of your files: analysis.py, sales.csv and _pyodidarian.yml. On the right page stands a browser window with a live Python session: an editor, a terminal, your files and a bar chart of revenue by region. A gold ribbon across the fold, pointing from the files to the page, reads pyodidarian bind. Readers need nothing installed, and any static host will do." width="100%"></picture>

You can learn a bit more about the package in the following video:

[![Watch Share Python Code Anyone Can Run, with Nothing to Install on YouTube](https://img.youtube.com/vi/EPUw8MZXeB4/maxresdefault.jpg)](https://www.youtube.com/watch?v=EPUw8MZXeB4)

## Install

```sh
pip install pyodidarian
```

Or `uv tool install pyodidarian` for the command on its own. It needs Python 3.11 or newer.

## Quick start

```sh
pyodidarian catalog my-site --template data-analysis
cd my-site
pyodidarian bind
pyodidarian reading-room
```

`catalog` writes the settings and some starter files, `bind` builds the site into `_site/`,
and `reading-room` previews it. Add to it with `acquire-file` and `acquire-package`, and
publish it to GitHub Pages with `circulate-via-github`.

Every [command](https://coatless-wasm.github.io/pyodidarian/commands.html) is also a Python
function:

```python
import pyodidarian

pyodidarian.catalog("my-site", template="data-analysis")
pyodidarian.bind("my-site")
pyodidarian.reading_room("my-site")
```

The API is experimental before 1.0: later releases may change it, with deprecation warnings
where practical.

## Learn more

- [Get started](https://coatless-wasm.github.io/pyodidarian/getting-started.html)
- [Packages and the lock file](https://coatless-wasm.github.io/pyodidarian/packages.html)
- [Deployment](https://coatless-wasm.github.io/pyodidarian/deployment.html)
- [Commands](https://coatless-wasm.github.io/pyodidarian/commands.html) and
  [configuration](https://coatless-wasm.github.io/pyodidarian/configuration.html)

[webrarian](https://github.com/coatless-wasm/webrarian) does the same for R. To work on
pyodidarian itself, read the
[contributing guide](https://github.com/coatless-wasm/pyodidarian/blob/main/.github/CONTRIBUTING.md).

## License

AGPL-3.0-only, though the sites pyodidarian generates are yours to license as you choose (see
[`EXCEPTION.md`](https://github.com/coatless-wasm/pyodidarian/blob/main/EXCEPTION.md)).
