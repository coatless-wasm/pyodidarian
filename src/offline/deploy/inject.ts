// src/offline/deploy/inject.ts
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import type { ViewerConfig } from "@coatless-wasm/exlibris";

// Inject the engine-neutral v2 ViewerConfig exlibris reads at boot, plus the allowUrlOverride flag.
// `name`/`vfsPath`/`autoRun` are filename-derived strings, so a name containing `</script>`
// could otherwise break out of the tag (stored XSS in the deployed static page). Escape the
// HTML-sensitive characters (and the Unicode line separators, which JS treats as line
// terminators inside a <script> body) before embedding; the escapes parse back to the
// original characters inside the JS string, so runtime behavior is unchanged.
export function injectViewerConfig(distDir: string, config: ViewerConfig, allowUrlOverride: boolean): void {
  const idx = path.join(distDir, "index.html");
  const json = JSON.stringify(config)
    .replace(/</g, "\\u003c")
    .replace(/>/g, "\\u003e")
    .replace(/&/g, "\\u0026")
    .replace(/\u2028/g, "\\u2028")
    .replace(/\u2029/g, "\\u2029");
  const tag = `<script>window.__VIEWER_CONFIG__=${json};window.__VIEWER_ALLOW_URL_OVERRIDE__=${allowUrlOverride}</script>`;
  const html = readFileSync(idx, "utf8").replace("</head>", `${tag}</head>`);
  writeFileSync(idx, html);
}
