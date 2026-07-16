# Pyodide REPL Editor

A standalone Python REPL in the browser with a 4-panel WebR-style layout, powered by [Pyodide](https://pyodide.org/).

## Features

- **Editor** - CodeMirror 6 with Python syntax highlighting and autocomplete
- **Terminal** - xterm.js-based REPL with command history
- **Files** - Virtual filesystem browser with upload/download support
- **Plot** - Canvas-based matplotlib output

All panels are resizable and can be shown/hidden via URL parameters.

## Quick Start

```bash
npm install
npm run start
```

Open http://localhost:8000 in your browser.

## Deployment

### GitHub Pages / Static Hosting

Deploy the `dist/` folder contents to any static host:

```bash
npm run build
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

## URL Parameters

| Parameter | Description | Example |
|-----------|-------------|---------|
| `code` | Base64-encoded Python code to pre-load | `?code=cHJpbnQoIkhlbGxvIik=` |
| `packages` | Comma-separated packages to install | `?packages=numpy,pandas` |
| `mode` | Dash-separated panel names to show | `?mode=editor-terminal` |

### Mode Examples

- `?mode=editor-terminal-files-plot` - All panels (default)
- `?mode=editor-terminal` - Editor and terminal only
- `?mode=terminal` - Terminal only

## Keyboard Shortcuts

### Editor
- **Ctrl/Cmd + Enter** - Run selected code or current line
- **Ctrl/Cmd + Shift + Enter** - Run entire file

### Terminal
- **Ctrl + C** - Interrupt running code (requires custom server)
- **Tab** - Autocomplete

## Development

```bash
npm run watch   # Rebuild on file changes
npm run serve   # Start dev server
```

## License

AGPL-3
