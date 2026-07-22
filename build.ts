import * as esbuild from "esbuild";
import * as fs from "fs";
import * as path from "path";
import { pathToFileURL } from "node:url";

const isWatch = process.argv.includes("--watch");

const distDir = "dist";

export function shouldVendorOffline(argv = process.argv): boolean {
  return argv.includes("--offline");
}
export function offlineBase(): string {
  return "./pyodide/";
}

// Dedupe singleton libraries. viewer-shell is consumed as SYMLINKED SOURCE, so without
// this esbuild resolves the shell's imports against viewer-shell/node_modules and bundles
// a SECOND copy of React and CodeMirror. CodeMirror's Extension identity is per module
// instance, so a duplicate copy throws "Unrecognized extension value in extension set";
// React hooks break the same way. Force every such package to this app's single copy.
function dedupeSingletons(): Record<string, string> {
  const nm = path.resolve("node_modules");
  const names = new Set<string>(["react", "react-dom"]);
  for (const scope of ["@codemirror", "@lezer"]) {
    const dir = path.join(nm, scope);
    if (fs.existsSync(dir)) for (const p of fs.readdirSync(dir)) names.add(`${scope}/${p}`);
  }
  const alias: Record<string, string> = {};
  for (const n of names) {
    const p = path.join(nm, n);
    if (fs.existsSync(p)) alias[n] = p;
  }
  return alias;
}

const buildOptions: esbuild.BuildOptions = {
  entryPoints: ["src/index.tsx"],
  bundle: true,
  outfile: path.join(distDir, "app.js"),
  format: "esm",
  platform: "browser",
  target: ["es2021"],
  jsx: "automatic",
  minify: !isWatch,
  sourcemap: isWatch,
  loader: {
    ".css": "css",
  },
  define: {
    "process.env.NODE_ENV": isWatch ? '"development"' : '"production"',
  },
  alias: dedupeSingletons(),
  external: [],
};

async function build() {
  // Ensure dist directory exists
  if (!fs.existsSync(distDir)) {
    fs.mkdirSync(distDir, { recursive: true });
  }

  // Copy index.html to dist
  fs.copyFileSync("index.html", path.join(distDir, "index.html"));

  if (isWatch) {
    const ctx = await esbuild.context(buildOptions);
    await ctx.watch();
    console.log("Watching for changes...");
  } else {
    await esbuild.build(buildOptions);
    console.log("Build complete!");

    if (shouldVendorOffline()) {
      const { parseOfflineConfig } = await import("./src/offline/config");
      const { runOfflineVendor } = await import("./src/offline/vendor");
      const { loadPyodide } = await import("pyodide");
      const cfg = parseOfflineConfig(process.argv, process.cwd());
      console.log(`Vendoring offline Pyodide (${cfg.full ? "full" : "selective"})...`);
      await runOfflineVendor({ cfg, distDir, loadPyodideFn: loadPyodide as any, base: offlineBase() });
      console.log("Offline vendoring complete.");
    }
  }
}

// Only run the build when this file is executed directly (e.g. `tsx build.ts`),
// not when imported — importing (e.g. from tests) must not trigger a real esbuild run.
if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  build().catch((err) => {
    console.error(err);
    process.exit(1);
  });
}
