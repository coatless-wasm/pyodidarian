import { readFileSync, existsSync } from "node:fs";
import path from "node:path";

const PY_VERSION = "314.0.2";

export interface OfflineConfig {
  requirements: string[];
  sources: string[];
  scanFiles: string[];
  full: boolean;
}

export interface DeployConfig extends OfflineConfig {
  files: string[];
  exclude: string[];
  entry?: string;
  autorun: string[];
  allowUrlOverride: boolean;
  mountPoint: string;
  app?: string;
  panels?: Record<string, boolean>;
  projectName?: string;
  /**
   * Emit a service worker that caches the runtime for repeat visitors. Off unless set here
   * or via `--service-worker`; optional so an omitted key reads as "off", never as "unset".
   */
  serviceWorker?: boolean;
  /**
   * Top-level keys in the config file that nothing here reads. Parsing stays pure, so the
   * caller reports them; see the note on KNOWN_KEYS for why silence was the wrong default.
   */
  unknownKeys: string[];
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
      if (typeof raw !== "object" || raw === null || Array.isArray(raw)) raw = {};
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

const CONFIG_NAMES = ["pyodide-deploy.json", "pyodide-offline.json"];

function strList(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
}

/**
 * Every top-level key either parser reads, including the `autorun` spelling kept for
 * compatibility. The union is deliberate: `pyodide-offline.json` doubles as a deploy config,
 * so an `--offline` run must not flag `files` or `entry` as unknown.
 *
 * A misspelled key used to be silent. `bake` throws when an autorun *value* names no file, but
 * a wrong *key* parsed to `[]` and the site shipped with the REPL simply never running the
 * user's code - no error, nothing in the output, nothing to grep for. Reporting unknown keys
 * turns that class of typo into a message at build time.
 */
const KNOWN_KEYS = new Set([
  "sources", "requirements", "scanFiles", "files", "exclude", "entry",
  "autoRun", "autorun", "allowUrlOverride", "mountPoint", "app", "panels",
  "projectName", "serviceWorker",
]);

function unknownKeysIn(raw: Record<string, unknown>): string[] {
  return Object.keys(raw).filter((k) => !KNOWN_KEYS.has(k));
}

function parsePanels(v: unknown): Record<string, boolean> | undefined {
  if (typeof v !== "object" || v === null || Array.isArray(v)) return undefined;
  const out: Record<string, boolean> = {};
  for (const [k, val] of Object.entries(v)) if (typeof val === "boolean") out[k] = val;
  return out;
}

export function parseDeployConfig(argv: string[], cwd: string): DeployConfig {
  let cfgPath = "";
  for (const n of CONFIG_NAMES) {
    const p = path.join(cwd, n);
    if (existsSync(p)) { cfgPath = p; break; }
  }
  let raw: Record<string, unknown> = {};
  if (cfgPath) {
    try {
      raw = JSON.parse(readFileSync(cfgPath, "utf8"));
      if (typeof raw !== "object" || raw === null || Array.isArray(raw)) raw = {};
    }
    catch (e) { throw new Error(`Invalid ${cfgPath}: ${(e as Error).message}`); }
  }
  const sources = strList(raw.sources).length ? strList(raw.sources) : defaultSources();
  return {
    requirements: toList(raw.requirements, cwd),
    sources,
    scanFiles: strList(raw.scanFiles),
    full: argv.includes("--full"),
    files: strList(raw.files),
    exclude: strList(raw.exclude),
    entry: typeof raw.entry === "string" ? raw.entry : undefined,
    // `autoRun` matches the camelCase of every other key here and is what people reach for;
    // `autorun` shipped first, so it stays and wins when a config somehow carries both.
    autorun: strList(raw.autorun ?? raw.autoRun),
    allowUrlOverride: raw.allowUrlOverride === true,
    mountPoint: typeof raw.mountPoint === "string" ? raw.mountPoint : "/home/pyodide",
    app: typeof raw.app === "string" ? raw.app : undefined,
    panels: parsePanels(raw.panels),
    projectName: typeof raw.projectName === "string" ? raw.projectName : undefined,
    // Opt-in from either side; a non-boolean value in the JSON is never read as "on".
    serviceWorker: raw.serviceWorker === true || argv.includes("--service-worker"),
    unknownKeys: unknownKeysIn(raw),
  };
}
