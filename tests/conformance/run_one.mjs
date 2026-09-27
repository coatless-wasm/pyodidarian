// Ground truth for the resolver: run real micropip inside real Pyodide under Node.
//
//   node run_one.mjs '<json array of requirement strings>'
//
// A fresh interpreter and a fresh, empty package cache per call, so every wheel is fetched
// from the Pyodide CDN or PyPI exactly as a browser would. Prints one line:
//   RESULT {"ok", "error", "pyodide_version", "micropip_version", "closure": [...]}
// Each closure item: {name, version, source: distribution|pypi|other, file, sha256}.
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PYODIDE_DIR = path.join(HERE, "node_modules", "pyodide") + path.sep;
const reqs = JSON.parse(process.argv[2]);
const { loadPyodide, version } = await import(path.join(PYODIDE_DIR, "pyodide.mjs"));

const fetched = new Map(); // wheel file name -> URL it came from
const realFetch = globalThis.fetch;
globalThis.fetch = async (input, init) => {
  const url = input instanceof Request ? input.url : String(input);
  const clean = url.split("?")[0];
  if (clean.endsWith(".whl") || clean.endsWith(".zip")) {
    fetched.set(decodeURIComponent(clean.split("/").pop()), clean);
  }
  return realFetch(input, init);
};

const cacheDir = mkdtempSync(path.join(tmpdir(), "pyodidarian-truth-"));
const quiet = () => {};
const result = { ok: false, error: "", pyodide_version: version, closure: [] };
try {
  const py = await loadPyodide({ indexURL: PYODIDE_DIR, packageCacheDir: cacheDir, stdout: quiet, stderr: quiet });
  await py.loadPackage("micropip", { messageCallback: quiet, errorCallback: quiet });
  const bootstrap = new Set(Object.keys(py.loadedPackages));
  py.globals.set("REQS", py.toPy(reqs));
  try {
    await py.runPythonAsync("import micropip\nawait micropip.install(list(REQS))");
    result.ok = true;
  } catch (e) {
    const lines = String(e.message ?? e).trim().split("\n");
    result.error = lines[lines.length - 1];
  }
  const info = JSON.parse(await py.runPythonAsync(`
import json, micropip
json.dumps({"list": {k: {"name": v.name, "version": v.version} for k, v in micropip.list().items()},
            "freeze": json.loads(micropip.freeze()), "version": micropip.__version__})`));
  result.micropip_version = info.version;
  const norm = (n) => n.toLowerCase().replace(/[-_.]+/g, "-");
  const skip = new Set([...bootstrap].map(norm));
  const lockPkgs = info.freeze.packages;
  const seen = new Set();
  const add = (name, entry) => {
    if (skip.has(norm(name)) || seen.has(norm(name)) || !entry) return;
    seen.add(norm(name));
    const file = decodeURIComponent(String(entry.file_name).split("/").pop());
    const url = fetched.get(file) ?? String(entry.file_name);
    const source = url.includes("cdn.jsdelivr.net/pyodide/") ? "distribution"
      : url.includes("files.pythonhosted.org") ? "pypi" : "other";
    result.closure.push({ name, version: entry.version, source, file, sha256: entry.sha256 ?? "" });
  };
  const byNorm = (name) => lockPkgs[name] ?? Object.values(lockPkgs).find((p) => norm(p.name) === norm(name));
  for (const [key, v] of Object.entries(info.list)) add(v.name, byNorm(key));
  // Shared libraries are loaded but are not pip-visible distributions.
  for (const name of Object.keys(py.loadedPackages)) add(name, byNorm(name));
} catch (e) {
  result.error = result.error || `HARNESS: ${String(e?.stack ?? e)}`;
} finally {
  rmSync(cacheDir, { recursive: true, force: true });
}
console.log("RESULT " + JSON.stringify(result));
process.exit(0);
