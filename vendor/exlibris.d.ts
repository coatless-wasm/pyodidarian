// Type shim for the vendored exlibris runtime.
//
// pyodidarian ships exlibris' COMPILED bundle (vendor/exlibris-py.js) rather than
// depending on the exlibris package: exlibris is private and its package
// `main`/`types` point at raw `src/*.ts` with `dist/` gitignored, so a
// `file:../exlibris` (or even a published) dependency would give consumers no
// runtime and no usable types. The bundle is bytes; the only thing the build
// tooling needs from exlibris at compile time is the shape of the config it
// injects into the page, so that shape is declared here instead.
//
// This is the wire contract between pyodidarian's `--deploy` output
// (`window.__VIEWER_CONFIG__`) and the vendored runtime that reads it at boot.
// It mirrors exlibris' `src/core/viewer-config.schema.json` at the pinned commit
// recorded in vendor/PROVENANCE.json, and must be re-checked against that file
// whenever the pin moves - a drift here is silent, because the bundle validates
// the injected JSON against its own JSON Schema at runtime, not against these
// types.
//
// The keys are lowercase kebab-case because that is what the schema declares and
// what the runtime reads. exlibris holds the same config in camelCase internally
// and converts on the way in; that internal shape is exlibris' business, not the
// contract, so it is deliberately not mirrored here.
//
// Only the declarations pyodidarian actually uses are reproduced. Everything else
// exlibris exports (drivers, the React shell, profiles) lives inside the bundle
// and is never imported by this package.

declare module "@coatless-wasm/exlibris" {
  /** Language runtime a deployment targets. pyodidarian only ever emits "pyodide". */
  export type EngineId = "webr" | "pyodide";

  /** One project file seeded into the engine's virtual filesystem at boot. */
  export interface ViewerFile {
    /** Project-relative name, e.g. "app.py". */
    name: string;
    /** Absolute path inside the engine VFS, e.g. "/home/pyodide/app.py". */
    "vfs-path": string;
    /** Where the runtime fetches the bytes: a deploy-relative URL or a data: URL. */
    "fetch-path": string;
    /** Open this file in the editor on startup. */
    "is-entry"?: boolean;
  }

  /** The payload the runtime reads from `window.__VIEWER_CONFIG__`. */
  export interface ViewerConfig {
    "schema-version": 1;
    engine: EngineId;
    "engine-version": string;
    /** Base URL the engine is loaded from; set to a local dir for offline builds. */
    "engine-base-url"?: string;
    "project-name": string;
    packages?: { install?: string[]; repos?: string[]; "repo-url"?: string };
    files?: ViewerFile[];
    "mount-point"?: string;
    panels: {
      editor?: boolean;
      terminal?: boolean;
      files?: boolean;
      plot?: boolean;
      environment?: boolean;
    };
    "auto-open"?: string[];
    "auto-run"?: string[];
    "startup-script"?: string | null;
  }
}
