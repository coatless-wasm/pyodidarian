import type { ViewerConfig } from "@coatless-wasm/exlibris";
import type { BakeResult } from "../offline/deploy/bake";
import type { DeployConfig } from "../offline/config";

const ENGINE_VERSION = "314.0.2"; // matches the pyodide devDep / exlibris-py engineVersion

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
    packages: { install: [] },
    files: baked.files,
    autoOpen: baked.files.filter((f) => f.isEntry).map((f) => f.vfsPath),
    autoRun: baked.autoRun,
  };
  if (opts.engineBaseUrl) config.engineBaseUrl = opts.engineBaseUrl;
  return config;
}
