import { readFileSync, existsSync } from "node:fs";
import path from "node:path";

const PY_VERSION = "314.0.2";

export interface OfflineConfig {
  requirements: string[];
  sources: string[];
  scanFiles: string[];
  full: boolean;
}

export function defaultSources(version = PY_VERSION): string[] {
  return [
    `https://cdn.jsdelivr.net/pyodide/v${version}/full/`,
    "https://pypi.org/simple/",
  ];
}

function toList(v: unknown, base: string): string[] {
  if (Array.isArray(v)) return v.filter((x) => typeof x === "string");
  if (typeof v === "string") {
    // treat as a path to a newline-delimited requirements file
    const p = path.resolve(base, v);
    if (existsSync(p)) {
      return readFileSync(p, "utf8").split("\n").map((l) => l.trim())
        .filter((l) => l && !l.startsWith("#"));
    }
    return [v];
  }
  return [];
}

export function parseOfflineConfig(argv: string[], cwd: string): OfflineConfig {
  const cfgPath = path.join(cwd, "pyodide-offline.json");
  let raw: Record<string, unknown> = {};
  if (existsSync(cfgPath)) {
    try {
      raw = JSON.parse(readFileSync(cfgPath, "utf8"));
    } catch (e) {
      throw new Error(`Invalid ${cfgPath}: ${(e as Error).message}`);
    }
  }
  const sources = Array.isArray(raw.sources) && raw.sources.length
    ? raw.sources.filter((x: unknown): x is string => typeof x === "string") : defaultSources();
  return {
    requirements: toList(raw.requirements, cwd),
    sources,
    scanFiles: Array.isArray(raw.scanFiles)
      ? raw.scanFiles.filter((x: unknown): x is string => typeof x === "string")
      : [],
    full: argv.includes("--full"),
  };
}
