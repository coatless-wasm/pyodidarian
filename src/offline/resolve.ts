import type { OfflineConfig } from "./config";
import type { PyodideLock, LockPackage } from "./lock-types";
import { normalizeName } from "./lock-types";
import { scanImports } from "./imports-scan";
import { downloadWheel } from "./sources";
import { sha256hex } from "./cache";
import JSZip from "jszip";

export interface ResolvedWheel { fileName: string; bytes: Buffer; sha256: string; entry: LockPackage; }
type LoadFn = (opts: { indexURL: string; packageCacheDir?: string }) => Promise<any>;

export const VERSION = "314.0.2";

// micropip.freeze() leaves `imports` empty for ad hoc PyPI installs (it's only populated for
// packages already present in the base pyodide lock). Derive import names directly from the
// wheel's top-level entries instead: real top-level packages/modules, excluding *.dist-info,
// *.data, *.libs (vendored shared libs), and __pycache__.
async function wheelImports(bytes: Buffer): Promise<string[]> {
  const zip = await JSZip.loadAsync(bytes);
  const tops = new Set<string>();
  for (const name of Object.keys(zip.files)) {
    const first = name.split("/")[0];
    if (!first || first.endsWith(".dist-info") || first.endsWith(".data") || first === "__pycache__") continue;
    const cand = first.endsWith(".py") ? first.slice(0, -3) : first;
    if (/^[A-Za-z_][A-Za-z0-9_]*$/.test(cand)) tops.add(cand);
  }
  return [...tops];
}

export async function resolveClosure(
  cfg: OfflineConfig, sourceLock: PyodideLock, loadPyodideFn: LoadFn,
): Promise<ResolvedWheel[]> {
  const requested = [...new Set([...cfg.requirements, ...scanImports(cfg.scanFiles, sourceLock)])];
  const distribution = requested.filter((n) => sourceLock.packages[normalizeName(n)]);
  const pypi = requested.filter((n) => !sourceLock.packages[normalizeName(n)]);

  // Shim fetch: route wheel requests through the ordered sources + cache; record bytes by file name.
  const captured = new Map<string, Buffer>();
  const realFetch = globalThis.fetch;
  const { createRequire } = await import("node:module");
  const path = await import("node:path");
  const { mkdtempSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const require_ = createRequire(import.meta.url);
  const indexURL = path.dirname(require_.resolve("pyodide/pyodide.mjs")) + path.sep;
  // Fresh EMPTY packageCacheDir (Spike A): forces every wheel — incl. any separately-loaded
  // shared library — to download via fetch so the shim below captures the complete closure.
  const packageCacheDir = mkdtempSync(path.join(tmpdir(), "wv-pkgcache-"));

  globalThis.fetch = (async (url: any, opts: any) => {
    // micropip issues fetch(Request) for PyPI index/wheel lookups (String(Request) is
    // "[object Request]"); Pyodide's own loadPackage issues fetch(string). Normalize both.
    const u = url instanceof Request ? url.url : String(url);
    if (u.endsWith(".whl") || u.endsWith(".zip")) {
      const fileName = u.split("/").pop()!;
      const known = sourceLock.packages[Object.keys(sourceLock.packages)
        .find((k) => sourceLock.packages[k].file_name === fileName) || ""];
      const sha = known?.sha256 ?? "";
      // Pass realFetch explicitly: downloadWheel's default fetchImpl param reads
      // globalThis.fetch at call time, which by then is THIS shim — omitting it recurses
      // into itself and blows the call stack.
      const buf = await downloadWheel(fileName, sha, cfg.sources, VERSION, (u2) => realFetch(u2)).catch(() => null)
        || Buffer.from(await (await realFetch(u, opts)).arrayBuffer());
      captured.set(fileName, buf);
      return new Response(new Uint8Array(buf));
    }
    return realFetch(url, opts);
  }) as typeof fetch;

  try {
    const py = await loadPyodideFn({ indexURL, packageCacheDir });
    if (distribution.length) await py.loadPackage(distribution);
    let frozen: Record<string, any> = { packages: {} };
    if (pypi.length) {
      // micropip ships as a distribution package in the lock; it must be loaded before it
      // can be pyimport()'d (matches the ensureMicropip pattern in exlibris's pyodide driver).
      await py.loadPackage("micropip");
      const micropip = py.pyimport("micropip");
      await micropip.install(pypi, { keep_going: true });
      // micropip.freeze() already returns a JSON STRING (a serialized lockfile) — do not
      // wrap it in json.dumps(...) again, or JSON.parse below yields a string, not an object.
      frozen = JSON.parse(await py.runPythonAsync("import micropip; micropip.freeze()"));
    }
    const out: ResolvedWheel[] = [];
    for (const [fileName, bytes] of captured) {
      const key = Object.keys(sourceLock.packages).find((k) => sourceLock.packages[k].file_name === fileName);
      const sha256 = sha256hex(bytes);
      if (key) {
        out.push({ fileName, bytes, sha256, entry: sourceLock.packages[key] });
      } else {
        const fk = Object.keys(frozen.packages).find(
          (k) => String(frozen.packages[k].file_name).split("/").pop() === fileName);
        const f = fk ? frozen.packages[fk] : {};
        const imports = f.imports?.length ? f.imports : await wheelImports(bytes);
        out.push({
          fileName, bytes, sha256,
          entry: {
            name: f.name ?? fileName.split("-")[0], version: f.version ?? "0",
            file_name: fileName, package_type: "package", install_dir: "site",
            sha256, imports, depends: f.depends ?? [],
          },
        });
      }
    }
    return out;
  } finally {
    globalThis.fetch = realFetch;
  }
}
