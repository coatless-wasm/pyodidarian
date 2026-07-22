import { cpSync, mkdirSync, writeFileSync, readFileSync } from "node:fs";
import path from "node:path";
import type { OfflineConfig } from "./config";
import { readSourceLock, pyodideDir } from "./lock-types";
import { resolveClosure, VERSION, type ResolvedWheel } from "./resolve";
import { downloadWheel } from "./sources";
import { buildExtendedLock } from "./lock";
import { extractPlotlyJs } from "./plotly-assets";

const CORE_FILES = [
  "pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide.js",
];

export async function runOfflineVendor(opts: {
  cfg: OfflineConfig; distDir: string; loadPyodideFn: any; base: string;
}): Promise<void> {
  const { cfg, distDir, loadPyodideFn, base } = opts;
  const sourceLock = readSourceLock();
  const outDir = path.join(distDir, "pyodide");
  mkdirSync(outDir, { recursive: true });

  // 1. copy the core runtime files
  const srcDir = pyodideDir();
  for (const f of CORE_FILES) {
    try { cpSync(path.join(srcDir, f), path.join(outDir, f)); } catch { /* .js optional across builds */ }
  }

  // 2. resolve + write wheels
  // --full vendors every package in the source lock: actually download each wheel (cache-first)
  // rather than pushing empty placeholder bytes, otherwise the write loop below skips them all
  // and loadPackage() 404s at runtime.
  let wheels: ResolvedWheel[];
  if (cfg.full) {
    wheels = [];
    for (const e of Object.values(sourceLock.packages)) {
      const bytes = await downloadWheel(e.file_name, e.sha256, cfg.sources, VERSION);
      wheels.push({ fileName: e.file_name, bytes, sha256: e.sha256, entry: e });
    }
  } else {
    wheels = await resolveClosure(cfg, sourceLock, loadPyodideFn);
  }
  for (const w of wheels) {
    if (w.bytes.length) writeFileSync(path.join(outDir, w.fileName), w.bytes);
  }

  // 3. extended lock
  writeFileSync(path.join(outDir, "pyodide-lock.json"), JSON.stringify(buildExtendedLock(sourceLock, wheels)));

  // 4. plotly.min.js -> dist ROOT (if plotly vendored). Inject only the RELATIVE filename;
  //    the runtime resolves it to absolute against document.baseURI (Spike B) so it loads
  //    inside the base-less srcdoc iframe under any hosting sub-path.
  let plotlyJs: string | undefined;
  const plotly = wheels.find((w) => /^plotly-/.test(w.fileName) && w.bytes.length);
  if (plotly) {
    const js = await extractPlotlyJs(plotly.bytes);
    if (js) { writeFileSync(path.join(distDir, "plotly.min.js"), js); plotlyJs = "plotly.min.js"; }
  }

  // 5. inject runtime offline config into index.html (no esbuild define)
  const idxPath = path.join(distDir, "index.html");
  const cfgJson = JSON.stringify({ pyodideBase: base, plotlyJs });
  const tag = `<script>window.__VIEWER_OFFLINE__=${cfgJson}</script>`;
  const html = readFileSync(idxPath, "utf8").replace("</head>", `${tag}</head>`);
  writeFileSync(idxPath, html);
}
