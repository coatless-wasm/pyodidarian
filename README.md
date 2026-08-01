# pyodidarian

pyodidarian bundles Python files and packages into a deployable, offline-capable
[Pyodide](https://pyodide.org) site. You point it at a directory holding your `.py` files and a small
JSON config; it writes a `dist/` you can upload to any static host.

It is a build tool, not a Pyodide editor. The editor — a four-panel browser workspace (editor over
terminal on the left, file tree over an output/plot/help tab group on the right) — is
[exlibris](https://github.com/coatless-wasm/exlibris), whose compiled bundle pyodidarian ships as
vendored bytes under `vendor/`. pyodidarian owns the Node/TypeScript side: resolving and baking a
project's files, resolving and downloading the closure of Python wheels needed to run offline, and
assembling the config the exlibris bundle reads at startup.

**Note**: this local directory is still named `pyodide-repl`; the GitHub repo is
`coatless-wasm/pyodidarian`.

## How this fits together

```mermaid
%%{init: {'theme':'base','fontFamily':'system-ui, -apple-system, Segoe UI, sans-serif','flowchart':{'wrappingWidth':420},'themeVariables':{'primaryColor':'#F6EDD6','primaryTextColor':'#2A2620','primaryBorderColor':'#B8860B','lineColor':'#B2A98F','secondaryColor':'#E7EDF3','tertiaryColor':'#E4EDE7','clusterBkg':'#FDFBF5','clusterBorder':'#B8860B','edgeLabelBackground':'#FDFBF5','textColor':'#2A2620','fontFamily':'system-ui, -apple-system, Segoe UI, sans-serif'}}}%%
flowchart TB
  accTitle: How exlibris, webrarian and pyodidarian fit together
  accDescr {
    exlibris is a shared browser runtime that owns the four-panel UI, one engine-neutral
    driver contract, and the ViewerConfig schema; it builds two bundles. webrarian, an R
    package, vendors the webR bundle and writes the config in R. pyodidarian, a Node command
    line tool, vendors the Pyodide bundle and writes the same config in TypeScript. Each
    injects it into the generated page as window.__VIEWER_CONFIG__, which the bundle reads
    at startup.
  }

  subgraph EX["exlibris · the shared runtime · knows nothing about R, Python, or either front end"]
    direction LR
    UI["OWNS THE UI<br/>one four-panel shell:<br/>editor, terminal, files,<br/>plot / output / help"]
    CT["OWNS THE CONTRACT<br/>EngineDriver<br/>ViewerConfig: TS type + JSON Schema"]
    BD["BUILDS TWO BUNDLES<br/>exlibris-r.js · exlibris-py.js<br/>dist/ is gitignored"]
    UI ~~~ CT ~~~ BD
  end

  EX -->|vendored as bytes| WR
  EX -->|vendored as bytes| PB

  WR["webrarian · the R front end<br/>an R package, heading for CRAN<br/>catalog() → acquire_*() → bind() → circulate_via_*()<br/>writes the config in R, validates it against the schema"]
  PB["pyodidarian · the Python front end<br/>a Node command line tool<br/>pyodidarian --deploy [--offline]<br/>writes the same config in TypeScript, vendors wheels"]

  WR -->|injects it into the page it generates| CFG
  PB -->|injects it into the page it generates| CFG

  CFG["window.__VIEWER_CONFIG__"]
  CFG --> READ["the vendored bundle reads it at startup<br/>and mounts the four-panel shell"]

  classDef card fill:#FBF7EC,stroke:#B2A98F,color:#2A2620
  classDef rside fill:#E7EDF3,stroke:#3E5C76,color:#2A2620
  classDef pyside fill:#E4EDE7,stroke:#4A6B5A,color:#2A2620
  classDef seam fill:#F6EDD6,stroke:#B8860B,stroke-width:1.5px,color:#8A6508
  class UI,CT,BD card
  class WR rside
  class PB pyside
  class CFG seam
  class READ card
```

One shared browser runtime, two language front ends:

- **exlibris** is the browser half. It owns the four-panel UI shell, the engine-neutral
  `EngineDriver` contract, and the v2 `ViewerConfig` schema (a TypeScript type *and* a JSON Schema).
  It builds two bundles, `exlibris-r.js` and `exlibris-py.js`. It knows nothing about R, Python,
  webrarian or pyodidarian.
- **pyodidarian** (this repo) is the Python front end: a Node CLI that vendors `exlibris-py` and writes
  the config in TypeScript (`src/deploy/viewer-config.ts`).
- **webrarian** is the R sibling: an R package that vendors `exlibris-r` and writes the *same* config
  in R.

The seam between them is one object. Each front end independently produces a v2 `ViewerConfig` and
injects it into the page it generates as `<script>window.__VIEWER_CONFIG__ = {…}</script>`; the
bundle reads that global at startup and mounts the shell. That is the whole contract — the front ends
never call into exlibris's source, and exlibris never learns which one produced the page.

The canonical explanation lives in exlibris's
[`ARCHITECTURE.md`](https://github.com/coatless-wasm/exlibris/blob/main/ARCHITECTURE.md).

### Vendoring, not depending

exlibris is a private repo whose `package.json` points at raw `src/*.ts` with `dist/` gitignored, so
an npm dependency on it would hand consumers no runtime bundle at all. pyodidarian therefore commits
exlibris's *built bytes*:

| Path | What |
| --- | --- |
| `vendor/exlibris-py.js`, `vendor/exlibris-py.css` | the compiled Pyodide runtime, copied into every build's output |
| `vendor/exlibris.d.ts` | a hand-maintained type shim declaring the `ViewerConfig` shape the build tooling emits |
| `vendor/PROVENANCE.json` | the exlibris commit, tag and per-file sha256 the vendored bytes came from |

The pin is exlibris tag `vendored-2026-07-23`. **You do not need an exlibris checkout to install,
build or use pyodidarian** — CI doesn't have one either. Re-vendoring is a maintainer task:
`npm run vendor:exlibris` (see `tools/vendor-exlibris.sh`), which exports the pinned ref to a temp
tree, builds it there, and rewrites `vendor/` plus `PROVENANCE.json`.

## Requirements

Node >= 22.

## Install

Not published to npm yet. Clone it and install its own dependencies once:

```bash
git clone https://github.com/coatless-wasm/pyodidarian.git
cd pyodidarian
npm install
```

Then add it to the project you want to deploy:

```bash
cd ../my-project
npm install ../pyodidarian
npx pyodidarian --help
```

That puts a `pyodidarian` executable on the project's `node_modules/.bin`, with the vendored exlibris
runtime alongside it — nothing else has to be present. The first step is not optional: installing the
clone into your project runs its `prepare` script, which compiles the CLI with `esbuild`, and that
fails with `esbuild: command not found` if the clone has no `node_modules` of its own.

To hand the tool to someone else instead, build a tarball from the prepared clone
(`npm pack`, which produces `pyodidarian-0.1.0.tgz`) and `npm install` that file — the tarball carries
`bin/`, the compiled `lib/` and `vendor/`, and needs no clone at the other end.

If you'd rather not install into the project at all, run pyodidarian straight out of its own checkout —
see [Development](#development).

## Quick Start

Make a project directory with one Python file:

```python
# app.py
import numpy as np

print("mean:", np.array([1, 2, 3]).mean())
```

and a `_pyodidarian.yml` next to it describing what to deploy:

```yaml
packages:
  requirements: [numpy]
files:
  include: [app.py]
  entry: app.py
```

Build the site:

```bash
npx pyodidarian --deploy
```

`--deploy` is the flag that makes the page work: it bakes the listed files into the output and
injects the viewer config. A build with *no* flags only copies the exlibris runtime, leaving the page
with no config; the runtime then aborts with
`window.__VIEWER_CONFIG__ is absent and the URL carries no config.` and you get a blank page.

The build writes:

```
dist/
├── _headers          cache policy for Netlify / Cloudflare Pages
├── exlibris-py.css   the vendored runtime
├── exlibris-py.js
└── index.html        host page + the injected window.__VIEWER_CONFIG__
```

Serve it with any static file server:

```bash
python3 -m http.server -d dist 8000
```

Open <http://localhost:8000>. The session boots Pyodide, installs `numpy`, seeds `app.py` into the
virtual filesystem and opens it in the editor.

By default the output goes to `<project-dir>/dist`; `build.output-dir` or `-o` changes it, and `-p`
(or a positional argument) points the build at a project directory other than the current one.

## Deploy configuration

The build reads `_pyodidarian.yml` from the project directory. The file, every section and every
key are optional, and the sections match webrarian's `_webrarian.yml`. Keys are lowercase with
hyphens.

```yaml
project:
  name: fuel-economy

packages:
  requirements: [numpy, matplotlib]
  scan-files: []
  full: false

files:
  include: ["*.py", "data/"]
  exclude: ["test_*.py"]
  entry: app.py
  mount-point: /home/pyodide

repl:
  auto-run: [app.py]
  allow-url-override: false
  panels:
    editor: true
    terminal: true
    files: true
    plot: true

build:
  output-dir: dist
  service-worker: false
```

| Key | Type | Meaning |
| --- | --- | --- |
| `project.name` | `string` | Name the UI shows. Default `pyodidarian`. |
| `packages.requirements` | `string[]` or `string` | Python packages installed at session boot. A string is read as a path to a newline-delimited requirements file (`#` comments allowed). |
| `packages.scan-files` | `string[]` | Extra `.py` paths to scan for imports when vendoring offline. A `--deploy --offline` build already scans the baked `.py` files. |
| `packages.full` | `boolean` | Same as `--full`: vendor the whole distribution rather than a resolved closure. |
| `pyodide.sources` | `string[]` | Wheel index URLs for `--offline`. Defaults to the jsDelivr Pyodide CDN plus `https://pypi.org/simple/`. |
| `files.include` | `string[]` | Project-relative names or globs to bake into the site. Empty or absent means a bare REPL: engine plus `requirements`, no starter files. |
| `files.exclude` | `string[]` | Globs subtracted from `files.include`. |
| `files.entry` | `string` | One name from `files.include`, opened in the editor at startup. |
| `files.mount-point` | `string` | Directory the files land in inside the Pyodide VFS. Default `/home/pyodide`. |
| `repl.auto-run` | `string[]` | Names from `files.include` to execute at startup. |
| `repl.app` | `string` | Path to a JSON file of `{name, content, type}` entries, an alternative to `files.include`. Mutually exclusive with it. |
| `repl.allow-url-override` | `boolean` | Let a share-link URL override the baked config. Default `false`. |
| `repl.panels` | `{[name]: boolean}` | Turn panels off: `editor`, `terminal`, `files`, `plot`. All default to on. `environment` is not independently settable — it deliberately follows `files`, and a value supplied for it is ignored. |
| `build.output-dir` | `string` | Where the site is written, relative to the project. Default `dist`. `-o` overrides it. |
| `build.service-worker` | `boolean` | Same as `--service-worker`. Default `false`. |

A key the build does not read is reported rather than ignored, and because the layout is nested
that catches a real key in the wrong section too — `mount-point` under `repl:` is not silently
dropped.

`files.entry` and `repl.auto-run` are checked against the resolved file list, and a name that
escapes the mount point is rejected, so a typo fails the build rather than silently doing nothing
at runtime.

`packages.requirements` does double duty: it is the list the session installs at boot (it becomes
`packages.install` in the injected config, which exlibris installs before seeding files and running
`repl.auto-run`) **and** the set `--offline` resolves a wheel closure from. Online and offline
builds therefore install exactly the same packages; `--offline` only changes where the wheels come
from.

## Offline builds

```bash
npx pyodidarian --deploy --offline
```

This downloads the wheel closure your project needs into `dist/pyodide/` — the Pyodide runtime,
`pyodide-lock.json`, and one `.whl` per resolved package — and points the injected config's
`engineBaseUrl` at it. The deployed page then makes **zero** external requests, which is what
air-gapped hosting needs. Add `--full` to vendor every package in the Pyodide lock instead of just
the closure (much larger).

Use `--offline` together with `--deploy`. On its own it vendors wheels but injects no viewer config,
so the page still comes up blank.

Wheels are cached on the *building* machine at `$XDG_CACHE_HOME/pyodidarian/wheels/<pyodide-version>/`
(or `~/.cache/pyodidarian/wheels/<pyodide-version>/` when `XDG_CACHE_HOME` is unset), so repeat builds
don't re-download them. Entries are verified by sha256 against the lock before being reused.

One constraint: an `app`-based project cannot be import-scanned, because its file contents live in
the JSON rather than on disk. Combining `app` with `--offline` and an empty `requirements` fails the
build instead of shipping a site that breaks on its first blocked CDN fetch.

## Deployment

### GitHub Pages / static hosting

Upload the `dist/` produced by a `--deploy` build to any static host:

```bash
npx pyodidarian --deploy
# deploy the contents of dist/ to GitHub Pages, Netlify, Vercel, …
```

**Note**: Ctrl+C interrupt for long-running Python code is unavailable on static hosts, because it
needs `SharedArrayBuffer` and therefore cross-origin isolation, which those hosts can't turn on.
Everything else works normally.

### A server that sets COOP/COEP (full features)

For Ctrl+C interrupt support, serve the site with these response headers:

```
Cross-Origin-Opener-Policy: same-origin
Cross-Origin-Embedder-Policy: require-corp
```

The repo's `server.js` does that:

```bash
npm run serve
```

It is a development server: it serves the `dist/` directory sitting next to `server.js`, so it is
useful from a pyodidarian source checkout (`npm run build -- --deploy`), not from a project that
installed pyodidarian as a dependency. For those, point your own server at your project's `dist/`.

## Caching

A deployed site is mostly one large static payload: the Pyodide runtime plus a wheel per package,
tens of megabytes of it. Two mechanisms keep a returning visitor from downloading it all again. (Both
are about the *visitor's* browser. The wheel cache under `$XDG_CACHE_HOME/pyodidarian/wheels/` is a
separate, build-time cache on *your* machine — see [Offline builds](#offline-builds).)

### `_headers` — always emitted

Every build writes a `_headers` file into the output. Netlify and Cloudflare Pages read it and apply
it to their responses:

| Path | `Cache-Control` | Why |
| --- | --- | --- |
| `/pyodide/*` | `public, max-age=31536000, immutable` | version-pinned runtime; wheel filenames carry their package version |
| `/exlibris-py.js`, `/exlibris-py.css`, `/plotly.min.js` | `public, max-age=31536000, immutable` | vendored bytes, change only when you upgrade |
| `/index.html`, `/`, `/files/*`, `/sw.js` | `no-cache` | carry this deploy's own content, must be revalidated |

(`/files/` holds baked project files too large for a `data:` URL, and `/plotly.min.js` is extracted
from the plotly wheel by an `--offline` build. Both paths are covered whether or not the build
happens to emit them.)

**GitHub Pages cannot set custom response headers** and ignores this file. It is harmless there, but
repeat visitors fall back to the browser's default heuristics — or to the service worker below, which
does work on GitHub Pages.

Caveat: `exlibris-py.js`/`.css` are served immutable under an unversioned name, so a visitor who
cached them keeps them across a redeploy that upgrades the runtime. Purge the host's cache when
upgrading, or enable the service worker, whose cache key is a hash of the whole build.

### Service worker — opt-in, off by default

Enable it with the `--service-worker` flag or `service-worker: true` under `build:`:

```bash
npx pyodidarian --deploy --service-worker
```

That adds exactly one file (`sw.js`) and one registration snippet in `index.html`. Nothing else
changes.

- The cache is named `pyodidarian-sw-<hash of the build>`, so a redeploy that changes any shipped byte
  lands in a fresh cache and the previous one is deleted on activation.
- Cache-first for the immutable set (`pyodide/`, `*.whl`, the exlibris bundle, `plotly.min.js`). On a
  cache miss it refetches with `cache: "no-cache"`, so it revalidates even against the `immutable`
  header above and the two layers cannot disagree.
- Network-first for `index.html` and `files/`, falling back to the cache when the network is
  unavailable.
- Same-origin `GET`s only, and no precache manifest: the worker never fetches a URL the page did not
  already request, and never touches another origin. An `--offline` deploy still makes **zero**
  external requests with the worker installed.
- Service workers need HTTPS (or `localhost`); a failed registration is swallowed and the page works
  as usual.

Building again without the flag deletes the generated `sw.js`. Note that a browser which already
installed the worker only drops it on a later update check, so removal is not instantaneous for
existing visitors.

## CLI reference

```
Usage:
  pyodidarian [options] [project-dir]

Options:
  -p, --project <dir>  Project directory holding _pyodidarian.yml and the files it references
                       (default: current directory). May also be given as a positional
                       argument.
  -o, --out <dir>      Output directory (overrides build.output-dir; default:
                       <project-dir>/dist)
      --deploy         Bake the project's files into the site and inject its viewer config
      --offline        Vendor the resolved Python wheel closure into <out>/pyodide so the
                       site runs with no network access
      --full           With --offline, vendor every package in the Pyodide lock, not just
                       the closure the project needs
      --service-worker Emit sw.js so returning visitors reuse the cached Pyodide runtime and
                       wheels instead of re-downloading them (off by default; may also be set
                       as build.service-worker: true in the config)
  -h, --help           Show this message
  -V, --version        Print the pyodidarian version

With no flags, pyodidarian only copies the exlibris runtime into <out>; the page needs a
--deploy build to receive a viewer config.
```

## Development

From a pyodidarian source checkout:

```bash
npm install                # deps; also compiles the CLI into lib/ via the "prepare" script
npm run build -- --deploy -p /path/to/project   # run the CLI from source with tsx
npm run compile            # rebuild lib/pyodidarian.js on its own
npm test                   # vitest (the acceptance suites boot Pyodide and hit the network)
npm run typecheck          # tsc --noEmit
npm run vendor:exlibris    # re-vendor exlibris-py.{js,css} (maintainers; needs an exlibris checkout)
npm run serve              # serve <repo>/dist with the COOP/COEP headers Ctrl+C interrupt needs
```

`bin/pyodidarian.js` is a thin, dependency-free entry point; all the logic is bundled into
`lib/pyodidarian.js` from `build.ts` + `src/`.

## License

AGPL-3

pyodidarian is released under the GNU Affero General Public License v3 (AGPL-3). Bundled and dependency
components (the exlibris runtime, Pyodide, CodeMirror, xterm, and others) retain their own licenses.
