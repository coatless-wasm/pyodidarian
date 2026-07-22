import type { PyodideInterface } from "pyodide";
export type LoadPyodideFn = (opts?: { indexURL?: string; base?: string }) => Promise<PyodideInterface>;
const CDN = "https://cdn.jsdelivr.net/pyodide/v314.0.2/full/";

// Browser fallback: inject the CDN <script> then use window.loadPyodide.
// Node's `pyodide` package computes its own default indexURL by parsing an
// Error() stack trace to find the calling module's on-disk location. Under
// vitest's transformed/sourcemapped module URLs that heuristic resolves to
// the wrong directory (it drops the "pyodide" path segment), so package
// assets 404. Compute a reliable indexURL ourselves via import.meta.resolve
// when running under Node and the caller hasn't supplied one.
export async function nodeDefaultIndexURL(): Promise<string | undefined> {
  const proc = (globalThis as any).process;
  if (!proc?.versions?.node) return undefined;
  try {
    const path = await import("node:path");
    const { createRequire } = await import("node:module");
    const require_ = createRequire(import.meta.url);
    const resolved = require_.resolve("pyodide/pyodide.mjs");
    return path.dirname(resolved) + path.sep;
  } catch {
    return undefined;
  }
}

export async function cdnLoadPyodide(opts?: { indexURL?: string; base?: string }): Promise<PyodideInterface> {
  const w = globalThis as any;
  const scriptBase = opts?.base ?? CDN;
  if (!w.loadPyodide) {
    await new Promise<void>((resolve, reject) => {
      const s = document.createElement("script");
      s.src = scriptBase + "pyodide.js";
      s.onload = () => resolve();
      s.onerror = () => reject(new Error("failed to load pyodide.js"));
      document.head.appendChild(s);
    });
  }
  return w.loadPyodide({ indexURL: opts?.indexURL ?? opts?.base ?? CDN });
}
