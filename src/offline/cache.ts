import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";

export function sha256hex(buf: Buffer): string {
  return createHash("sha256").update(buf).digest("hex");
}

export function cacheDir(version: string): string {
  const base = process.env.XDG_CACHE_HOME || path.join(homedir(), ".cache");
  return path.join(base, "pyodide-repl", "wheels", version);
}

export function cacheGet(version: string, fileName: string, sha256: string): Buffer | null {
  const p = path.join(cacheDir(version), fileName);
  if (!existsSync(p)) return null;
  const buf = readFileSync(p);
  return sha256hex(buf) === sha256 ? buf : null;
}

export function cachePut(version: string, fileName: string, bytes: Buffer): void {
  const dir = cacheDir(version);
  mkdirSync(dir, { recursive: true });
  writeFileSync(path.join(dir, fileName), bytes);
}
