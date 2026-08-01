import * as fs from "fs";
import * as path from "path";
import { fileURLToPath, pathToFileURL } from "node:url";
import type { DeployConfig } from "./src/offline/config";
import { configuredOutputDir } from "./src/offline/config";
import { writeHeaders } from "./src/deploy/cache-headers";
import { emitServiceWorker, removeGeneratedServiceWorker } from "./src/deploy/service-worker";

// --- installed-package layout ----------------------------------------------

// The vendored exlibris runtime and the host page ship INSIDE this package, so
// they have to be resolved relative to this module, never relative to the
// process cwd or to a sibling checkout. The old `path.resolve("../exlibris/dist")`
// meant pyodidarian only ever built inside its author's own directory layout.
//
// Walks up from this module so the same code works both from source
// (<repo>/build.ts, vendor/ alongside) and from the compiled bundle
// (<pkg>/lib/pyodidarian.js, vendor/ one level up).
export function packageRoot(): string {
  let dir = path.dirname(fileURLToPath(import.meta.url));
  for (;;) {
    if (fs.existsSync(path.join(dir, "vendor", "exlibris-py.js"))) return dir;
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  throw new Error(
    "pyodidarian is missing its vendored exlibris runtime (vendor/exlibris-py.js).\n" +
    "  In a source checkout, run: tools/vendor-exlibris.sh",
  );
}

const VENDOR_FILES = ["exlibris-py.js", "exlibris-py.css"] as const;

function packageVersion(root: string): string {
  try {
    const pkg = JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8")) as { version?: string };
    return pkg.version ?? "0.0.0";
  } catch {
    return "0.0.0";
  }
}

// --- flags ------------------------------------------------------------------

export function shouldVendorOffline(argv = process.argv): boolean {
  return argv.includes("--offline");
}
export function shouldDeploy(argv = process.argv): boolean {
  return argv.includes("--deploy");
}
export function shouldEmitServiceWorker(argv = process.argv): boolean {
  return argv.includes("--service-worker");
}
export function offlineBase(): string {
  return "./pyodide/";
}

// For an app.json source the file content lives in the JSON, not on disk, so onDiskPyPaths
// below points at non-existent files and the offline import-scanner silently skips them ->
// imports never vendored -> offline autorun fails on a blocked CDN fetch. Fail the build
// loudly instead, rather than shipping a deployment that's broken at runtime.
export function assertAppOfflineCoverage(cfg: DeployConfig, offline: boolean): void {
  if (cfg.app && offline && cfg.requirements.length === 0) {
    throw new Error(
      "app.json source + --offline: list packages in `requirements` " +
      "(app.json content isn't on disk to import-scan).",
    );
  }
}

// --- CLI --------------------------------------------------------------------

export interface CliOptions {
  /** Directory the deploy config and project files are read from. */
  projectDir: string;
  /** Directory the deployable site is written to. */
  outDir: string;
  deploy: boolean;
  offline: boolean;
  full: boolean;
  /** Emit sw.js + its registration. OFF unless asked for here or in the deploy config. */
  serviceWorker: boolean;
  help: boolean;
  version: boolean;
}

export const USAGE = `pyodidarian - bundle Python files and packages into a deployable Pyodide site

Usage:
  pyodidarian [options] [project-dir]

Options:
  -p, --project <dir>  Project directory holding _pyodidarian.yml and the files it references
                       (default: current directory). May also be given as a positional
                       argument.
  -o, --out <dir>      Output directory (overrides build.output-dir; default:
                       <project-dir>/dist)
      --deploy         Bake the project's files into the site and inject its viewer config
      --offline        Vendor the resolved Python wheel closure into <out>/pyodide so the
                       site runs with no network access
      --full           With --offline, vendor every package in the Pyodide lock, not just
                       the closure the project needs
      --service-worker Emit sw.js so returning visitors reuse the cached Pyodide runtime and
                       wheels instead of re-downloading them (off by default; may also be set
                       as build.service-worker: true in the config)
  -h, --help           Show this message
  -V, --version        Print the pyodidarian version

With no flags, pyodidarian only copies the exlibris runtime into <out>; the page needs a
--deploy build to receive a viewer config.`;

/**
 * Parse CLI arguments. `argv` is the argument list only, i.e. process.argv.slice(2).
 */
export function parseCliOptions(argv: string[], cwd: string = process.cwd()): CliOptions {
  let project: string | undefined;
  let out: string | undefined;
  let help = false;
  let version = false;

  const needsValue = (i: number, flag: string): string => {
    const v = argv[i + 1];
    if (v === undefined || v.startsWith("-")) throw new Error(`${flag} requires a directory argument`);
    return v;
  };

  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    switch (a) {
      case "-p": case "--project": project = needsValue(i, a); i++; break;
      case "-o": case "--out": out = needsValue(i, a); i++; break;
      case "--deploy": case "--offline": case "--full": case "--service-worker": break;
      case "-h": case "--help": help = true; break;
      case "-V": case "--version": version = true; break;
      default:
        // A bare "--project=dir" or a typo'd flag would otherwise be silently ignored and
        // the build would quietly run against the wrong directory.
        if (a.startsWith("-")) throw new Error(`unknown option: ${a}\n\n${USAGE}`);
        if (project !== undefined) throw new Error(`unexpected extra argument: ${a}`);
        project = a;
    }
  }

  const projectDir = path.resolve(cwd, project ?? ".");
  // --out is relative to the shell's cwd; build.output-dir is relative to the project, the way
  // _site is in webrarian.
  const configured = configuredOutputDir(projectDir);
  return {
    projectDir,
    outDir: out
      ? path.resolve(cwd, out)
      : path.resolve(projectDir, configured ?? "dist"),
    deploy: shouldDeploy(argv),
    offline: shouldVendorOffline(argv),
    full: argv.includes("--full"),
    serviceWorker: shouldEmitServiceWorker(argv),
    help,
    version,
  };
}

// --- build ------------------------------------------------------------------

export async function build(opts: CliOptions): Promise<void> {
  const root = packageRoot();
  const { projectDir, outDir } = opts;

  if (!fs.existsSync(projectDir) || !fs.statSync(projectDir).isDirectory()) {
    throw new Error(`project directory not found: ${projectDir}`);
  }
  fs.mkdirSync(outDir, { recursive: true });

  // Vendor exlibris's prebuilt Python bundle + a host page (no app bundling in pyodidarian).
  for (const f of VENDOR_FILES) {
    fs.copyFileSync(path.join(root, "vendor", f), path.join(outDir, f));
  }
  fs.copyFileSync(path.join(root, "host.html"), path.join(outDir, "index.html"));
  console.log(`Vendored exlibris-py bundle into ${outDir}.`);

  // Runtime caching, part 1: always emitted, ignored by hosts that don't read it.
  writeHeaders(outDir);

  const cfg = (opts.deploy || opts.offline) ? await buildProject(opts) : undefined;

  // Runtime caching, part 2: opt-in, and LAST — the worker's cache name hashes the finished
  // tree, so every emitted byte (wheels included) has to be on disk before this runs.
  if (opts.serviceWorker || cfg?.serviceWorker) {
    const { buildId } = emitServiceWorker(outDir);
    console.log(`Service worker enabled (cache pyodidarian-sw-${buildId}).`);
  } else if (removeGeneratedServiceWorker(outDir)) {
    console.log("Removed the service worker left by an earlier --service-worker build.");
  }
}

/** The --deploy / --offline stages. Returns the config they ran with. */
async function buildProject(opts: CliOptions): Promise<DeployConfig> {
  const { projectDir, outDir } = opts;
  const { parseDeployConfig } = await import("./src/offline/config");
  const flags = [opts.full ? "--full" : "", opts.serviceWorker ? "--service-worker" : ""].filter(Boolean);
  const cfg = parseDeployConfig(flags, projectDir);
  if (cfg.unknownKeys.length) {
    console.warn(
      `Ignoring ${cfg.unknownKeys.length} unrecognised config key(s): ${cfg.unknownKeys.join(", ")}.`,
    );
  }
  assertAppOfflineCoverage(cfg, opts.offline);
  const onDiskPyPaths: string[] = [];

  if (opts.deploy) {
    const { resolveDeployFiles } = await import("./src/offline/deploy/resolve-files");
    const { bake } = await import("./src/offline/deploy/bake");
    const { assembleViewerConfig } = await import("./src/deploy/viewer-config");
    const { injectViewerConfig } = await import("./src/offline/deploy/inject");
    const resolved = resolveDeployFiles(cfg, projectDir);
    for (const f of resolved) if (f.name.endsWith(".py")) onDiskPyPaths.push(path.resolve(projectDir, f.name));
    const baked = bake(resolved, cfg, outDir);
    const config = assembleViewerConfig(baked, cfg, {
      engineBaseUrl: opts.offline ? offlineBase() : undefined,
      projectName: cfg.projectName ?? "pyodidarian",
    });
    injectViewerConfig(outDir, config, cfg.allowUrlOverride);
    if (baked.files.length === 0) {
      console.log(`Baked 0 file(s) into ${outDir} - bare REPL, no starter files bundled.`);
    } else {
      console.log(`Baked ${baked.files.length} file(s) into ${outDir}.`);
    }
  }

  if (opts.offline) {
    const { runOfflineVendor } = await import("./src/offline/vendor");
    const { loadPyodide } = await import("pyodide");
    // Under --deploy, scan the baked .py files for imports (in addition to requirements).
    if (onDiskPyPaths.length) cfg.scanFiles = [...cfg.scanFiles, ...onDiskPyPaths];
    console.log(`Vendoring offline Pyodide (${cfg.full ? "full" : "selective"})...`);
    await runOfflineVendor({ cfg, distDir: outDir, loadPyodideFn: loadPyodide as any, base: offlineBase() });
    console.log("Offline vendoring complete.");
  }

  return cfg;
}

export async function main(argv: string[] = process.argv.slice(2)): Promise<void> {
  const opts = parseCliOptions(argv);
  if (opts.help) { console.log(USAGE); return; }
  if (opts.version) { console.log(packageVersion(packageRoot())); return; }
  await build(opts);
}

// Only run the build when this file is executed directly (e.g. `tsx build.ts`),
// not when imported — importing (e.g. from tests, or from bin/pyodidarian.js,
// which calls main() itself) must not trigger a real build.
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((err) => {
    console.error(err instanceof Error ? err.message : err);
    process.exit(1);
  });
}
