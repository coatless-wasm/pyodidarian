// Type shim for the vendored exlibris runtime.
//
// pybrarian ships exlibris' COMPILED bundle (vendor/exlibris-py.js) rather than
// depending on the exlibris package: exlibris is private and its package
// `main`/`types` point at raw `src/*.ts` with `dist/` gitignored, so a
// `file:../exlibris` (or even a published) dependency would give consumers no
// runtime and no usable types. The bundle is bytes; the only thing the build
// tooling needs from exlibris at compile time is the shape of the config it
// injects into the page, so that shape is declared here instead.
//
// This is the wire contract between pybrarian's `--deploy` output
// (`window.__VIEWER_CONFIG__`) and the vendored runtime that reads it at boot.
// It mirrors exlibris' `src/core/viewer-config.ts` at the pinned commit
// recorded in vendor/PROVENANCE.json (01a20fa, tag vendored-2026-07-23), and
// must be re-checked against that file whenever the pin moves - a drift here is
// silent, because the bundle validates the injected JSON against its own JSON
// Schema at runtime, not against these types.
//
// Only the declarations pybrarian actually uses are reproduced. Everything else
// exlibris exports (drivers, the React shell, profiles) lives inside the bundle
// and is never imported by this package.

declare module "@coatless-wasm/exlibris" {
  /** Language runtime a deployment targets. pybrarian only ever emits "pyodide". */
  export type EngineId = "webr" | "pyodide";

  /** One project file seeded into the engine's virtual filesystem at boot. */
  export interface ViewerFile {
    /** Project-relative name, e.g. "app.py". */
    name: string;
    /** Absolute path inside the engine VFS, e.g. "/home/pyodide/app.py". */
    vfsPath: string;
    /** Where the runtime fetches the bytes: a deploy-relative URL or a data: URL. */
    fetchPath: string;
    /** Open this file in the editor on startup. */
    isEntry?: boolean;
  }

  /** The v2 payload the runtime reads from `window.__VIEWER_CONFIG__`. */
  export interface ViewerConfig {
    schemaVersion: 2;
    engine: EngineId;
    engineVersion: string;
    /** Base URL the engine is loaded from; set to a local dir for offline builds. */
    engineBaseUrl?: string;
    projectName: string;
    packages?: { install?: string[]; repos?: string[]; repoUrl?: string };
    files?: ViewerFile[];
    mountPoint?: string;
    panels: {
      editor?: boolean;
      terminal?: boolean;
      files?: boolean;
      plot?: boolean;
      environment?: boolean;
    };
    autoOpen?: string[];
    autoRun?: string[];
    startupScript?: string | null;
  }
}
