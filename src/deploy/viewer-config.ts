import type { ViewerConfig } from "@coatless-wasm/exlibris";
import type { BakeResult } from "../offline/deploy/bake";
import type { DeployConfig } from "../offline/config";

const ENGINE_VERSION = "314.0.2"; // matches the pyodide devDep / exlibris-py engineVersion

// The packages the deployed session preloads at boot.
//
// exlibris reads exactly this field — Shell.tsx does `const toInstall = config.packages?.install ?? []`
// and runs driver.installPackages(toInstall) BEFORE the post-boot hook, file seeding and autorun —
// so anything missing here is simply not in the session. `requirements` is the one place a pybrarian
// deploy declares its Python packages (the offline vendorer resolves its wheel closure from the same
// field in resolveClosure), so mapping it here is what makes the online and offline builds agree:
// --offline only changes WHERE the wheels are fetched from, never WHICH packages get installed.
//
// The strings are passed through verbatim (only trimmed/deduped) because that is exactly what the
// vendorer resolves, so the vendored closure and the boot-time install list can never disagree.
// Always returns a real array: the v2 schema types `packages.install` as `string[]`, and an
// undefined/null here would serialize into the injected config as a missing/null field.
function installList(cfg: DeployConfig): string[] {
  const seen = new Set<string>();
  for (const r of cfg.requirements ?? []) {
    if (typeof r !== "string") continue;
    const name = r.trim();
    if (name) seen.add(name); // a blank entry would only log a no-op install in the terminal
  }
  return [...seen];
}

// Assemble the full v2 ViewerConfig the deploy injects as window.__VIEWER_CONFIG__.
// Mirrors what pyodide-repl's old index.tsx toViewerConfig() computed at runtime for the baked branch.
export function assembleViewerConfig(
  baked: BakeResult,
  cfg: DeployConfig,
  opts: { engineBaseUrl?: string; projectName: string },
): ViewerConfig {
  const dp = { editor: true, terminal: true, files: true, plot: true, environment: true, ...(cfg.panels ?? {}) };
  const config: ViewerConfig = {
    schemaVersion: 2,
    engine: "pyodide",
    engineVersion: ENGINE_VERSION,
    projectName: opts.projectName,
    mountPoint: cfg.mountPoint,
    panels: { editor: dp.editor, terminal: dp.terminal, files: dp.files, plot: dp.plot, environment: dp.files },
    packages: { install: installList(cfg) },
    files: baked.files,
    autoOpen: baked.files.filter((f) => f.isEntry).map((f) => f.vfsPath),
    autoRun: baked.autoRun,
  };
  if (opts.engineBaseUrl) config.engineBaseUrl = opts.engineBaseUrl;
  return config;
}
