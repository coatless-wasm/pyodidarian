# Contributing to pyodidarian

Thank you for helping. This guide says how to report a problem, how to propose a change
and which checks to run.

## Reporting a problem

Open an issue at <https://github.com/coatless-wasm/pyodidarian/issues> and include:

- the output of `pyodidarian diagnose-collection` run in your collection;
- your `_pyodidarian.yml` and `pylock.pyodidarian.toml`, and the command that failed with
  its full message (run it again with `--verbose`);
- for a problem in the browser: the browser and its version, where the site is served
  from, and the errors in the browser's console.

Report a security problem privately instead: see [SECURITY.md](SECURITY.md).

## Proposing a change

1. For anything larger than a typo, open an issue first so we can agree on the approach.
2. Fork the repository and branch from `main`.
3. Write a test that fails without your change (pytest, in `tests/`), then make it pass.
4. Run the checks below.
5. Open a pull request against `main`.

Commit messages are one sentence-case imperative line with no `feat:` or `fix:` prefix,
for example "Guard the output directory before cleaning".

## Checks

```bash
uv sync                                          # the development environment
uv run pytest                                    # the default suite; needs no network
uv run ruff check && uv run ruff format --check
uv run ty check src
uv run coverage run -m pytest && uv run coverage report   # at least 85%
```

The suites behind markers need the network and are left out of the default run:

```bash
uv run pytest -m network
uv run pytest -m micropip                        # the resolver against real micropip (Node and npm)
uv run pytest -m e2e                             # bind() every example, online and offline
uv run playwright install chromium firefox webkit
uv run pytest -m browser --browser chromium --browser firefox --browser webkit
```

The docs site:

```bash
uv sync --group docs
uv run python tools/gen_docs_data.py
(cd docs && uv run quartodoc build && quarto render)
```

## The vendored editor

`src/pyodidarian/_vendor/exlibris/` holds the browser workspace built from
[exlibris](https://github.com/coatless-wasm/exlibris). Never edit those files by hand:
`tools/vendor-exlibris.sh` builds the exlibris ref it pins (`DEFAULT_REF`) and writes
them with `PROVENANCE.json`. After re-vendoring, run `uv run python tools/gen_docs_data.py`,
because the docs quote the pin.
