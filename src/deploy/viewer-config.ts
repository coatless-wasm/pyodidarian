import type { ViewerConfig } from "@coatless-wasm/exlibris";
import type { BakeResult } from "../offline/deploy/bake";
import type { DeployConfig } from "../offline/config";

const ENGINE_VERSION = "314.0.2"; // matches the pyodide devDep / exlibris-py engine-version

// The packages the deployed session preloads at boot.
//
// exlibris reads exactly this field — Shell.tsx does `const toInstall = config.packages?.install ?? []`
// and runs driver.installPackages(toInstall) BEFORE the post-boot hook, file seeding and autorun —
// so anything missing here is simply not in the session. `requirements` is the one place a pyodidarian
// deploy declares its Python packages (the offline vendorer resolves its wheel closure from the same
// field in resolveClosure), so mapping it here is what makes the online and offline builds agree:
// --offline only changes WHERE the wheels are fetched from, never WHICH packages get installed.
//
// The strings are passed through verbatim (only trimmed/deduped) because that is exactly what the
// vendorer resolves, so the vendored closure and the boot-time install list can never disagree.
// Always returns a real array: the schema types `packages.install` as `string[]`, and an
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

// Assemble the full ViewerConfig the deploy injects as window.__VIEWER_CONFIG__. The keys are
// the schema's kebab-case ones: this object is serialized straight into the page, so it is built
// in the form the runtime reads rather than converted on the way out.
export function assembleViewerConfig(
  baked: BakeResult,
  cfg: DeployConfig,
  opts: { engineBaseUrl?: string; projectName: string },
): ViewerConfig {
  const dp = { editor: true, terminal: true, files: true, plot: true, environment: true, ...(cfg.panels ?? {}) };
  const config: ViewerConfig = {
    "schema-version": 1,
    engine: "pyodide",
    "engine-version": ENGINE_VERSION,
    "project-name": opts.projectName,
    "mount-point": cfg.mountPoint,
    panels: { editor: dp.editor, terminal: dp.terminal, files: dp.files, plot: dp.plot, environment: dp.files },
    packages: { install: installList(cfg) },
    files: baked.files,
    "auto-open": baked.files.filter((f) => f["is-entry"]).map((f) => f["vfs-path"]),
    "auto-run": baked.autoRun,
  };
  if (opts.engineBaseUrl) config["engine-base-url"] = opts.engineBaseUrl;
  return config;
}
