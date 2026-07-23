# pybrarian

A Python deploy tool over [exlibris](https://github.com/coatless-wasm/exlibris) — it vendors exlibris's prebuilt
`exlibris-py` bundle (the Pyodide editor runtime, 4-panel WebR-style layout: editor, terminal, files, plot) and
injects a `__VIEWER_CONFIG__` payload describing the project to deploy. pybrarian is **not** a standalone Pyodide
editor; the editor UI and Pyodide integration live in exlibris. This repo owns the TypeScript deploy/offline
tooling: baking project files, resolving and vendoring Python package wheels for offline use, and assembling the
config that exlibris's runtime reads at startup.

**Note**: this local directory stays named `pyodide-repl` until push; the GitHub repo will be
`coatless-wasm/pybrarian`.

## Quick Start

pybrarian is a deploy tool, not a standalone editor — there is no "just start it" mode. Building with no
flags only vendors the `exlibris-py` bundle into `dist/`; it injects no `__VIEWER_CONFIG__`, so the page's
`readViewerConfig()` throws and you get a blank page. That's expected. To get a working page, deploy a
project:

1. Build exlibris once so its bundle exists at `../exlibris/dist` (pybrarian vendors it at build time):

   ```bash
   npm run build --prefix ../exlibris
   ```

2. In your project, add a `pyodide-deploy.json` describing the files to bake, e.g.:

   ```json
   { "files": ["app.py"], "entry": "app.py" }
   ```

   See `src/offline/config.ts` for the full config shape.

3. Run a deploy build from the pybrarian directory:

   ```bash
   npx tsx build.ts --deploy
   ```

   Add `--offline` to also vendor the resolved Python wheel closure into `dist/pyodide/`, producing a
   self-contained bundle with no runtime CDN dependency (useful for air-gapped deployments):

   ```bash
   npx tsx build.ts --deploy --offline
   ```

4. Serve the `dist/` output:

   ```bash
   npm run serve
   ```

   Open http://localhost:8000 in your browser.

## Deployment

### GitHub Pages / Static Hosting

Deploy the `dist/` folder produced by a `--deploy` build to any static host:

```bash
npx tsx build.ts --deploy
# Deploy contents of dist/ to GitHub Pages, Netlify, Vercel, etc.
```

**Note**: Ctrl+C interrupt for long-running Python code is unavailable on static hosts because they don't support the required HTTP headers. Everything else works normally.

### Custom Server (Full Features)

For Ctrl+C interrupt support, use a server that sends these headers:

```
Cross-Origin-Opener-Policy: same-origin
Cross-Origin-Embedder-Policy: require-corp
```

The included `server.js` does this automatically:

```bash
npm run serve
```

## Deploy Options

`npx tsx build.ts --deploy` bakes a project (files + config) into `dist/` and injects `__VIEWER_CONFIG__` for
exlibris's runtime to read. Add `--offline` to additionally vendor the resolved Python wheel closure into
`dist/pyodide/` for fully offline operation. See `src/offline/config.ts` for the deploy config shape.

## Development

```bash
npm run build      # Vendor the exlibris-py bundle into dist/ (add -- --deploy [--offline] to bake a project)
npm run serve      # Serve dist/ with the COOP/COEP headers Ctrl+C interrupt needs
npm test           # Run the test suite
npm run typecheck  # Type-check without emitting
```

## License

AGPL-3

pybrarian is released under the GNU Affero General Public License v3
(AGPL-3). Bundled and dependency components (the exlibris runtime, Pyodide,
CodeMirror, xterm, and others) retain their own licenses.
