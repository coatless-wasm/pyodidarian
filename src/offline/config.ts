import { readFileSync, existsSync } from "node:fs";
import path from "node:path";
import { parse as parseYaml } from "yaml";

const PY_VERSION = "314.0.2";

/** The one config file, named and sectioned to match webrarian's `_webrarian.yml`. */
export const CONFIG_NAME = "_pyodidarian.yml";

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
  outputDir?: string;
  /**
   * Emit a service worker that caches the runtime for repeat visitors. Off unless set here
   * or via `--service-worker`; optional so an omitted key reads as "off", never as "unset".
   */
  serviceWorker?: boolean;
  /**
   * Paths of keys in the config file that nothing here reads, as `section.key`. Parsing stays
   * pure, so the caller reports them; see UNKNOWN-KEY REPORTING below for why silence was the
   * wrong default.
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

function strList(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
}

function str(v: unknown): string | undefined {
  return typeof v === "string" ? v : undefined;
}

function section(raw: Record<string, unknown>, name: string): Record<string, unknown> {
  const v = raw[name];
  return typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
}

function parsePanels(v: unknown): Record<string, boolean> | undefined {
  if (typeof v !== "object" || v === null || Array.isArray(v)) return undefined;
  const out: Record<string, boolean> = {};
  for (const [k, val] of Object.entries(v)) if (typeof val === "boolean") out[k] = val;
  return out;
}

/**
 * UNKNOWN-KEY REPORTING
 *
 * Every key this file reads, by section. A misspelled key used to be silent: `bake` throws when
 * an auto-run *value* names no file, but a wrong *key* parsed to `[]` and the site shipped with
 * the REPL simply never running the user's code - no error, nothing in the output, nothing to
 * grep for. Listing the schema here turns that class of typo into a message at build time.
 *
 * A nested layout makes this sharper than it was when the config was flat: `mount-point` under
 * `repl:` is reported, even though `mount-point` is a real key under `files:`.
 */
const SCHEMA: Record<string, readonly string[]> = {
  project: ["name", "version", "description"],
  pyodide: ["version", "sources"],
  packages: ["requirements", "scan-files", "full"],
  files: ["include", "exclude", "entry", "mount-point"],
  repl: ["auto-run", "app", "allow-url-override", "panels"],
  build: ["output-dir", "service-worker"],
};

function unknownKeysIn(raw: Record<string, unknown>): string[] {
  const out: string[] = [];
  for (const [name, value] of Object.entries(raw)) {
    const known = SCHEMA[name];
    if (!known) { out.push(name); continue; }
    if (typeof value !== "object" || value === null || Array.isArray(value)) continue;
    for (const k of Object.keys(value)) if (!known.includes(k)) out.push(`${name}.${k}`);
  }
  return out;
}

/** Reads `_pyodidarian.yml` from `cwd`. A missing file is not an error - it means "all defaults". */
function readConfigFile(cwd: string): Record<string, unknown> {
  const p = path.join(cwd, CONFIG_NAME);
  if (!existsSync(p)) return {};
  let parsed: unknown;
  try {
    parsed = parseYaml(readFileSync(p, "utf8"));
  } catch (e) {
    throw new Error(`Invalid ${p}: ${(e as Error).message}`);
  }
  // An empty file parses to null, and a document that is a list or scalar has no sections.
  return typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)
    ? (parsed as Record<string, unknown>)
    : {};
}

/**
 * Just `build.output-dir`, for the CLI's argument parsing - which resolves the output directory
 * before it has any reason to read the rest of the config. Relative to the project directory,
 * the way `_site` is in webrarian; `--out` is relative to the shell's cwd and wins.
 */
export function configuredOutputDir(projectDir: string): string | undefined {
  return str(section(readConfigFile(projectDir), "build")["output-dir"]);
}

export function parseOfflineConfig(argv: string[], cwd: string): OfflineConfig {
  const raw = readConfigFile(cwd);
  const packages = section(raw, "packages");
  const sources = strList(section(raw, "pyodide").sources);
  return {
    requirements: toList(packages.requirements, cwd),
    sources: sources.length ? sources : defaultSources(),
    scanFiles: strList(packages["scan-files"]),
    full: argv.includes("--full") || packages.full === true,
  };
}

export function parseDeployConfig(argv: string[], cwd: string): DeployConfig {
  const raw = readConfigFile(cwd);
  const project = section(raw, "project");
  const files = section(raw, "files");
  const repl = section(raw, "repl");
  const build = section(raw, "build");

  return {
    ...parseOfflineConfig(argv, cwd),
    files: strList(files.include),
    exclude: strList(files.exclude),
    entry: str(files.entry),
    mountPoint: str(files["mount-point"]) ?? "/home/pyodide",
    autorun: strList(repl["auto-run"]),
    app: str(repl.app),
    // Closed unless asked for: a baked deploy should not take instructions from its URL
    // just because the key was left out.
    allowUrlOverride: repl["allow-url-override"] === true,
    panels: parsePanels(repl.panels),
    projectName: str(project.name),
    outputDir: str(build["output-dir"]),
    // Opt-in from either side; a non-boolean value in the file is never read as "on".
    serviceWorker: build["service-worker"] === true || argv.includes("--service-worker"),
    unknownKeys: unknownKeysIn(raw),
  };
}
