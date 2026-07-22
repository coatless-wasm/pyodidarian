import * as fs from "fs";
import * as path from "path";
import { pathToFileURL } from "node:url";
import type { DeployConfig } from "./src/offline/config";

const distDir = "dist";
const EXLIBRIS_DIST = path.resolve("../exlibris/dist");
const EXLIBRIS_BUNDLE = path.join(EXLIBRIS_DIST, "exlibris-py.js");

export function shouldVendorOffline(argv = process.argv): boolean {
  return argv.includes("--offline");
}
export function shouldDeploy(argv = process.argv): boolean {
  return argv.includes("--deploy");
}
export function offlineBase(): string {
  return "./pyodide/";
}

// For an app.json source the file content lives in the JSON, not on disk, so onDiskPyPaths
// below points at non-existent files and the offline import-scanner silently skips them ->
// imports never vendored -> offline autorun fails on a blocked CDN fetch. Fail the build
// loudly instead, rather than shipping a deployment that's broken at runtime.
export function assertAppOfflineCoverage(cfg: DeployConfig, offline: boolean): void {
  if (cfg.app && offline && cfg.requirements.length === 0) {
    throw new Error(
      "app.json source + --offline: list packages in `requirements` " +
      "(app.json content isn't on disk to import-scan).",
    );
  }
}

async function build() {
  // Ensure dist directory exists
  if (!fs.existsSync(distDir)) {
    fs.mkdirSync(distDir, { recursive: true });
  }

  // Vendor exlibris's prebuilt Python bundle + a host page (no app bundling in pybrarian).
  if (!fs.existsSync(EXLIBRIS_BUNDLE)) {
    throw new Error(
      "exlibris bundle not found at ../exlibris/dist — run 'npm run build' in ../exlibris first.",
    );
  }
  for (const f of ["exlibris-py.js", "exlibris-py.css"]) {
    fs.copyFileSync(path.join(EXLIBRIS_DIST, f), path.join(distDir, f));
  }
  fs.copyFileSync("host.html", path.join(distDir, "index.html"));
  console.log("Vendored exlibris-py bundle into dist/.");

  if (shouldDeploy() || shouldVendorOffline()) {
    const { parseDeployConfig } = await import("./src/offline/config");
    const cfg = parseDeployConfig(process.argv, process.cwd());
    assertAppOfflineCoverage(cfg, shouldVendorOffline());
    const onDiskPyPaths: string[] = [];

    if (shouldDeploy()) {
      const { resolveDeployFiles } = await import("./src/offline/deploy/resolve-files");
      const { bake } = await import("./src/offline/deploy/bake");
      const { assembleViewerConfig } = await import("./src/deploy/viewer-config");
      const { injectViewerConfig } = await import("./src/offline/deploy/inject");
      const resolved = resolveDeployFiles(cfg, process.cwd());
      for (const f of resolved) if (f.name.endsWith(".py")) onDiskPyPaths.push(path.resolve(process.cwd(), f.name));
      const baked = bake(resolved, cfg, distDir);
      const config = assembleViewerConfig(baked, cfg, {
        engineBaseUrl: shouldVendorOffline() ? offlineBase() : undefined,
        projectName: cfg.projectName ?? "pybrarian",
      });
      injectViewerConfig(distDir, config, cfg.allowUrlOverride);
      console.log(`Baked ${baked.files.length} file(s) into dist/.`);
    }

    if (shouldVendorOffline()) {
      const { runOfflineVendor } = await import("./src/offline/vendor");
      const { loadPyodide } = await import("pyodide");
      // Under --deploy, scan the baked .py files for imports (in addition to requirements).
      if (onDiskPyPaths.length) cfg.scanFiles = [...cfg.scanFiles, ...onDiskPyPaths];
      console.log(`Vendoring offline Pyodide (${cfg.full ? "full" : "selective"})...`);
      await runOfflineVendor({ cfg, distDir, loadPyodideFn: loadPyodide as any, base: offlineBase() });
      console.log("Offline vendoring complete.");
    }
  }
}

// Only run the build when this file is executed directly (e.g. `tsx build.ts`),
// not when imported — importing (e.g. from tests) must not trigger a real build.
if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  build().catch((err) => {
    console.error(err);
    process.exit(1);
  });
}
