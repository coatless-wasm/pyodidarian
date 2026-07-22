// src/offline/deploy/inject.ts
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import type { ViewerFile } from "viewer-core";

export function injectDeployConfig(distDir: string, deploy: {
  files: ViewerFile[]; autoRun: string[]; allowUrlOverride: boolean; panels?: Record<string, boolean>;
}): void {
  const idx = path.join(distDir, "index.html");
  // Deploy fields ONLY — orthogonal to subsystem-1's window.__VIEWER_OFFLINE__ (pyodideBase/plotlyJs).
  const tag = `<script>window.__VIEWER_DEPLOY__=${JSON.stringify(deploy)}</script>`;
  const html = readFileSync(idx, "utf8").replace("</head>", `${tag}</head>`);
  writeFileSync(idx, html);
}
