import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import path from "node:path";

export interface LockPackage {
  name: string; version: string; file_name: string;
  package_type: string; install_dir: string; sha256: string;
  imports: string[]; depends: string[];
}
export interface PyodideLock {
  info: Record<string, unknown> & { abi_version: string };
  packages: Record<string, LockPackage>;
}

export function normalizeName(name: string): string {
  return name.toLowerCase().replace(/[-_.]+/g, "-");
}

export function pyodideDir(): string {
  const require_ = createRequire(import.meta.url);
  return path.dirname(require_.resolve("pyodide/pyodide.mjs"));
}

export function readSourceLock(): PyodideLock {
  const p = path.join(pyodideDir(), "pyodide-lock.json");
  return JSON.parse(readFileSync(p, "utf8")) as PyodideLock;
}

export function buildImportMap(lock: PyodideLock): Map<string, string> {
  const map = new Map<string, string>();
  for (const key of Object.keys(lock.packages)) {
    for (const imp of lock.packages[key].imports ?? []) map.set(imp, key);
  }
  return map;
}
