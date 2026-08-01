var __defProp = Object.defineProperty;
var __getOwnPropNames = Object.getOwnPropertyNames;
var __esm = (fn, res) => function __init() {
  return fn && (res = (0, fn[__getOwnPropNames(fn)[0]])(fn = 0)), res;
};
var __export = (target, all) => {
  for (var name in all)
    __defProp(target, name, { get: all[name], enumerable: true });
};

// src/offline/config.ts
var config_exports = {};
__export(config_exports, {
  defaultSources: () => defaultSources,
  parseDeployConfig: () => parseDeployConfig,
  parseOfflineConfig: () => parseOfflineConfig
});
import { readFileSync as readFileSync2, existsSync as existsSync2 } from "node:fs";
import path3 from "node:path";
function defaultSources(version = PY_VERSION) {
  return [
    `https://cdn.jsdelivr.net/pyodide/v${version}/full/`,
    "https://pypi.org/simple/"
  ];
}
function toList(v, base) {
  if (Array.isArray(v)) return v.filter((x) => typeof x === "string");
  if (typeof v === "string") {
    const p = path3.resolve(base, v);
    if (existsSync2(p)) {
      return readFileSync2(p, "utf8").split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("#"));
    }
    return [v];
  }
  return [];
}
function parseOfflineConfig(argv, cwd) {
  const cfgPath = path3.join(cwd, "pyodide-offline.json");
  let raw = {};
  if (existsSync2(cfgPath)) {
    try {
      raw = JSON.parse(readFileSync2(cfgPath, "utf8"));
      if (typeof raw !== "object" || raw === null || Array.isArray(raw)) raw = {};
    } catch (e) {
      throw new Error(`Invalid ${cfgPath}: ${e.message}`);
    }
  }
  const sources = Array.isArray(raw.sources) && raw.sources.length ? raw.sources.filter((x) => typeof x === "string") : defaultSources();
  return {
    requirements: toList(raw.requirements, cwd),
    sources,
    scanFiles: Array.isArray(raw.scanFiles) ? raw.scanFiles.filter((x) => typeof x === "string") : [],
    full: argv.includes("--full")
  };
}
function strList(v) {
  return Array.isArray(v) ? v.filter((x) => typeof x === "string") : [];
}
function unknownKeysIn(raw) {
  return Object.keys(raw).filter((k) => !KNOWN_KEYS.has(k));
}
function parsePanels(v) {
  if (typeof v !== "object" || v === null || Array.isArray(v)) return void 0;
  const out = {};
  for (const [k, val] of Object.entries(v)) if (typeof val === "boolean") out[k] = val;
  return out;
}
function parseDeployConfig(argv, cwd) {
  let cfgPath = "";
  for (const n of CONFIG_NAMES) {
    const p = path3.join(cwd, n);
    if (existsSync2(p)) {
      cfgPath = p;
      break;
    }
  }
  let raw = {};
  if (cfgPath) {
    try {
      raw = JSON.parse(readFileSync2(cfgPath, "utf8"));
      if (typeof raw !== "object" || raw === null || Array.isArray(raw)) raw = {};
    } catch (e) {
      throw new Error(`Invalid ${cfgPath}: ${e.message}`);
    }
  }
  const sources = strList(raw.sources).length ? strList(raw.sources) : defaultSources();
  return {
    requirements: toList(raw.requirements, cwd),
    sources,
    scanFiles: strList(raw.scanFiles),
    full: argv.includes("--full"),
    files: strList(raw.files),
    exclude: strList(raw.exclude),
    entry: typeof raw.entry === "string" ? raw.entry : void 0,
    // `autoRun` matches the camelCase of every other key here and is what people reach for;
    // `autorun` shipped first, so it stays and wins when a config somehow carries both.
    autorun: strList(raw.autorun ?? raw.autoRun),
    allowUrlOverride: raw.allowUrlOverride === true,
    mountPoint: typeof raw.mountPoint === "string" ? raw.mountPoint : "/home/pyodide",
    app: typeof raw.app === "string" ? raw.app : void 0,
    panels: parsePanels(raw.panels),
    projectName: typeof raw.projectName === "string" ? raw.projectName : void 0,
    // Opt-in from either side; a non-boolean value in the JSON is never read as "on".
    serviceWorker: raw.serviceWorker === true || argv.includes("--service-worker"),
    unknownKeys: unknownKeysIn(raw)
  };
}
var PY_VERSION, CONFIG_NAMES, KNOWN_KEYS;
var init_config = __esm({
  "src/offline/config.ts"() {
    "use strict";
    PY_VERSION = "314.0.2";
    CONFIG_NAMES = ["pyodide-deploy.json", "pyodide-offline.json"];
    KNOWN_KEYS = /* @__PURE__ */ new Set([
      "sources",
      "requirements",
      "scanFiles",
      "files",
      "exclude",
      "entry",
      "autoRun",
      "autorun",
      "allowUrlOverride",
      "mountPoint",
      "app",
      "panels",
      "projectName",
      "serviceWorker"
    ]);
  }
});

// src/offline/deploy/resolve-files.ts
var resolve_files_exports = {};
__export(resolve_files_exports, {
  resolveDeployFiles: () => resolveDeployFiles
});
import { readFileSync as readFileSync3, globSync } from "node:fs";
import path4 from "node:path";
function assertSafeName(name) {
  const norm = path4.normalize(name);
  if (path4.isAbsolute(name) || norm === ".." || norm.startsWith(".." + path4.sep) || norm.startsWith("../")) {
    throw new Error(`deploy config: file name "${name}" escapes the mount point.`);
  }
}
function resolveDeployFiles(cfg, cwd) {
  if (cfg.app && cfg.files.length) {
    throw new Error("deploy config: set either `files` or `app`, not both.");
  }
  if (cfg.app) {
    const entries = JSON.parse(readFileSync3(path4.resolve(cwd, cfg.app), "utf8"));
    return entries.map((e) => {
      assertSafeName(e.name);
      return {
        name: e.name,
        bytes: e.type === "binary" ? Buffer.from(e.content, "base64") : Buffer.from(e.content, "utf8")
      };
    });
  }
  const excluded = new Set(
    cfg.exclude.flatMap((p) => globSync(p, { cwd }).map(String))
  );
  const seen = /* @__PURE__ */ new Map();
  for (const pat of cfg.files) {
    const matches = globSync(pat, { cwd }).map(String);
    const names = matches.length ? matches : [pat];
    for (const name of names) {
      assertSafeName(name);
      if (excluded.has(name)) continue;
      const abs = path4.resolve(cwd, name);
      seen.set(name, readFileSync3(abs));
    }
  }
  if (cfg.files.length > 0 && seen.size === 0) {
    throw new Error(`deploy config: no files matched ${JSON.stringify(cfg.files)}`);
  }
  return [...seen].map(([name, bytes]) => ({ name, bytes }));
}
var init_resolve_files = __esm({
  "src/offline/deploy/resolve-files.ts"() {
    "use strict";
  }
});

// src/offline/deploy/bake.ts
var bake_exports = {};
__export(bake_exports, {
  bake: () => bake
});
import { mkdirSync, writeFileSync as writeFileSync3 } from "node:fs";
import path5 from "node:path";
function isBinary(bytes) {
  return bytes.includes(0);
}
function bake(resolved, cfg, distDir) {
  const filesDir = path5.join(distDir, "files");
  const files = [];
  const sourcePyPaths = [];
  const byName = /* @__PURE__ */ new Map();
  for (const f of resolved) {
    const vfsPath = `${cfg.mountPoint}/${f.name}`;
    byName.set(f.name, vfsPath);
    const binary = isBinary(f.bytes);
    let fetchPath;
    if (!binary && f.bytes.length <= TEXT_DATAURL_MAX) {
      fetchPath = `data:text/plain;base64,${f.bytes.toString("base64")}`;
    } else {
      mkdirSync(path5.dirname(path5.join(filesDir, f.name)), { recursive: true });
      writeFileSync3(path5.join(filesDir, f.name), f.bytes);
      fetchPath = `files/${f.name}`;
    }
    files.push({ name: f.name, vfsPath, fetchPath, isEntry: f.name === cfg.entry });
    if (f.name.endsWith(".py")) sourcePyPaths.push(vfsPath);
  }
  if (cfg.entry && !byName.has(cfg.entry)) {
    throw new Error(`deploy config: entry "${cfg.entry}" matches no resolved file.`);
  }
  const autoRun = cfg.autorun.map((n) => {
    const vfs = byName.get(n);
    if (!vfs) throw new Error(`deploy config: autorun "${n}" matches no resolved file.`);
    return vfs;
  });
  return { files, autoRun, sourcePyPaths };
}
var TEXT_DATAURL_MAX;
var init_bake = __esm({
  "src/offline/deploy/bake.ts"() {
    "use strict";
    TEXT_DATAURL_MAX = 64 * 1024;
  }
});

// src/deploy/viewer-config.ts
var viewer_config_exports = {};
__export(viewer_config_exports, {
  assembleViewerConfig: () => assembleViewerConfig
});
function installList(cfg) {
  const seen = /* @__PURE__ */ new Set();
  for (const r of cfg.requirements ?? []) {
    if (typeof r !== "string") continue;
    const name = r.trim();
    if (name) seen.add(name);
  }
  return [...seen];
}
function assembleViewerConfig(baked, cfg, opts) {
  const dp = { editor: true, terminal: true, files: true, plot: true, environment: true, ...cfg.panels ?? {} };
  const config = {
    schemaVersion: 2,
    engine: "pyodide",
    engineVersion: ENGINE_VERSION,
    projectName: opts.projectName,
    mountPoint: cfg.mountPoint,
    panels: { editor: dp.editor, terminal: dp.terminal, files: dp.files, plot: dp.plot, environment: dp.files },
    packages: { install: installList(cfg) },
    files: baked.files,
    autoOpen: baked.files.filter((f) => f.isEntry).map((f) => f.vfsPath),
    autoRun: baked.autoRun
  };
  if (opts.engineBaseUrl) config.engineBaseUrl = opts.engineBaseUrl;
  return config;
}
var ENGINE_VERSION;
var init_viewer_config = __esm({
  "src/deploy/viewer-config.ts"() {
    "use strict";
    ENGINE_VERSION = "314.0.2";
  }
});

// src/offline/deploy/inject.ts
var inject_exports = {};
__export(inject_exports, {
  injectViewerConfig: () => injectViewerConfig
});
import { readFileSync as readFileSync4, writeFileSync as writeFileSync4 } from "node:fs";
import path6 from "node:path";
function injectViewerConfig(distDir, config, allowUrlOverride) {
  const idx = path6.join(distDir, "index.html");
  const json = JSON.stringify(config).replace(/</g, "\\u003c").replace(/>/g, "\\u003e").replace(/&/g, "\\u0026").replace(/\u2028/g, "\\u2028").replace(/\u2029/g, "\\u2029");
  const tag = `<script>window.__VIEWER_CONFIG__=${json};window.__VIEWER_ALLOW_URL_OVERRIDE__=${allowUrlOverride}</script>`;
  const html = readFileSync4(idx, "utf8").replace("</head>", `${tag}</head>`);
  writeFileSync4(idx, html);
}
var init_inject = __esm({
  "src/offline/deploy/inject.ts"() {
    "use strict";
  }
});

// src/offline/lock-types.ts
import { createRequire } from "node:module";
import { readFileSync as readFileSync5 } from "node:fs";
import path7 from "node:path";
function normalizeName(name) {
  return name.toLowerCase().replace(/[-_.]+/g, "-");
}
function pyodideDir() {
  const require_ = createRequire(import.meta.url);
  return path7.dirname(require_.resolve("pyodide/pyodide.mjs"));
}
function readSourceLock() {
  const p = path7.join(pyodideDir(), "pyodide-lock.json");
  return JSON.parse(readFileSync5(p, "utf8"));
}
function buildImportMap(lock) {
  const map = /* @__PURE__ */ new Map();
  for (const key of Object.keys(lock.packages)) {
    for (const imp of lock.packages[key].imports ?? []) map.set(imp, key);
  }
  return map;
}
var init_lock_types = __esm({
  "src/offline/lock-types.ts"() {
    "use strict";
  }
});

// src/offline/imports-scan.ts
import { readFileSync as readFileSync6 } from "node:fs";
function scanImports(files, lock) {
  const map = buildImportMap(lock);
  const out = /* @__PURE__ */ new Set();
  for (const file of files) {
    let text = "";
    try {
      text = readFileSync6(file, "utf8");
    } catch {
      continue;
    }
    for (const line of text.split("\n")) {
      const m = line.match(IMPORT_RE);
      const mod = m && (m[1] || m[2]);
      if (mod && map.has(mod)) out.add(map.get(mod));
    }
  }
  return [...out];
}
var IMPORT_RE;
var init_imports_scan = __esm({
  "src/offline/imports-scan.ts"() {
    "use strict";
    init_lock_types();
    IMPORT_RE = /^\s*(?:import\s+([a-zA-Z0-9_]+)|from\s+([a-zA-Z0-9_]+))/;
  }
});

// src/offline/cache.ts
import { createHash as createHash2 } from "node:crypto";
import { existsSync as existsSync3, mkdirSync as mkdirSync2, readFileSync as readFileSync7, writeFileSync as writeFileSync5 } from "node:fs";
import { homedir } from "node:os";
import path8 from "node:path";
function sha256hex(buf) {
  return createHash2("sha256").update(buf).digest("hex");
}
function cacheDir(version) {
  const base = process.env.XDG_CACHE_HOME || path8.join(homedir(), ".cache");
  return path8.join(base, "pybrarian", "wheels", version);
}
function cacheGet(version, fileName, sha256) {
  const p = path8.join(cacheDir(version), fileName);
  if (!existsSync3(p)) return null;
  const buf = readFileSync7(p);
  return sha256hex(buf) === sha256 ? buf : null;
}
function cachePut(version, fileName, bytes) {
  const dir = cacheDir(version);
  mkdirSync2(dir, { recursive: true });
  writeFileSync5(path8.join(dir, fileName), bytes);
}
var init_cache = __esm({
  "src/offline/cache.ts"() {
    "use strict";
  }
});

// src/offline/sources.ts
async function downloadWheel(fileName, sha256, sources, version, fetchImpl = globalThis.fetch) {
  const hit = cacheGet(version, fileName, sha256);
  if (hit) return hit;
  const tried = [];
  for (const src of sources) {
    const url = src.endsWith("/") ? src + fileName : `${src}/${fileName}`;
    tried.push(url);
    try {
      const res = await fetchImpl(url);
      if (!res.ok) continue;
      const buf = Buffer.from(await res.arrayBuffer());
      if (sha256 && sha256hex(buf) !== sha256) continue;
      cachePut(version, fileName, buf);
      return buf;
    } catch {
    }
  }
  throw new Error(`Could not fetch ${fileName} from any source. Tried:
  ${tried.join("\n  ")}`);
}
var init_sources = __esm({
  "src/offline/sources.ts"() {
    "use strict";
    init_cache();
  }
});

// src/offline/resolve.ts
import JSZip from "jszip";
async function wheelImports(bytes) {
  const zip = await JSZip.loadAsync(bytes);
  const tops = /* @__PURE__ */ new Set();
  for (const name of Object.keys(zip.files)) {
    const first = name.split("/")[0];
    if (!first || first.endsWith(".dist-info") || first.endsWith(".data") || first === "__pycache__") continue;
    const cand = first.endsWith(".py") ? first.slice(0, -3) : first;
    if (/^[A-Za-z_][A-Za-z0-9_]*$/.test(cand)) tops.add(cand);
  }
  return [...tops];
}
async function resolveClosure(cfg, sourceLock, loadPyodideFn) {
  const requested = [.../* @__PURE__ */ new Set([...cfg.requirements, ...scanImports(cfg.scanFiles, sourceLock)])];
  const distribution = requested.filter((n) => sourceLock.packages[normalizeName(n)]);
  const pypi = requested.filter((n) => !sourceLock.packages[normalizeName(n)]);
  const captured = /* @__PURE__ */ new Map();
  const realFetch = globalThis.fetch;
  const { createRequire: createRequire2 } = await import("node:module");
  const path11 = await import("node:path");
  const { mkdtempSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const require_ = createRequire2(import.meta.url);
  const indexURL = path11.dirname(require_.resolve("pyodide/pyodide.mjs")) + path11.sep;
  const packageCacheDir = mkdtempSync(path11.join(tmpdir(), "wv-pkgcache-"));
  globalThis.fetch = (async (url, opts) => {
    const u = url instanceof Request ? url.url : String(url);
    if (u.endsWith(".whl") || u.endsWith(".zip")) {
      const fileName = u.split("/").pop();
      const known = sourceLock.packages[Object.keys(sourceLock.packages).find((k) => sourceLock.packages[k].file_name === fileName) || ""];
      const sha = known?.sha256 ?? "";
      const buf = await downloadWheel(fileName, sha, cfg.sources, VERSION, (u2) => realFetch(u2)).catch(() => null) || Buffer.from(await (await realFetch(u, opts)).arrayBuffer());
      captured.set(fileName, buf);
      return new Response(new Uint8Array(buf));
    }
    return realFetch(url, opts);
  });
  try {
    const py = await loadPyodideFn({ indexURL, packageCacheDir });
    if (distribution.length) await py.loadPackage(distribution);
    let frozen = { packages: {} };
    if (pypi.length) {
      await py.loadPackage("micropip");
      const micropip = py.pyimport("micropip");
      await micropip.install(pypi, { keep_going: true });
      frozen = JSON.parse(await py.runPythonAsync("import micropip; micropip.freeze()"));
    }
    const out = [];
    for (const [fileName, bytes] of captured) {
      const key = Object.keys(sourceLock.packages).find((k) => sourceLock.packages[k].file_name === fileName);
      const sha256 = sha256hex(bytes);
      if (key) {
        out.push({ fileName, bytes, sha256, entry: sourceLock.packages[key] });
      } else {
        const fk = Object.keys(frozen.packages).find(
          (k) => String(frozen.packages[k].file_name).split("/").pop() === fileName
        );
        const f = fk ? frozen.packages[fk] : {};
        const imports = f.imports?.length ? f.imports : await wheelImports(bytes);
        out.push({
          fileName,
          bytes,
          sha256,
          entry: {
            name: f.name ?? fileName.split("-")[0],
            version: f.version ?? "0",
            file_name: fileName,
            package_type: "package",
            install_dir: "site",
            sha256,
            imports,
            depends: f.depends ?? []
          }
        });
      }
    }
    return out;
  } finally {
    globalThis.fetch = realFetch;
  }
}
var VERSION;
var init_resolve = __esm({
  "src/offline/resolve.ts"() {
    "use strict";
    init_lock_types();
    init_imports_scan();
    init_sources();
    init_cache();
    VERSION = "314.0.2";
  }
});

// src/offline/lock.ts
function buildExtendedLock(sourceLock, wheels) {
  const packages = {};
  for (const w of wheels) {
    packages[normalizeName(w.entry.name)] = { ...w.entry, sha256: w.sha256, file_name: w.fileName };
  }
  for (const key of Object.keys(packages)) {
    for (const dep of packages[key].depends) {
      if (!packages[normalizeName(dep)]) {
        throw new Error(`Closure incomplete: '${key}' depends on '${dep}', not vendored.`);
      }
    }
  }
  return { info: sourceLock.info, packages };
}
var init_lock = __esm({
  "src/offline/lock.ts"() {
    "use strict";
    init_lock_types();
  }
});

// src/offline/plotly-assets.ts
import JSZip2 from "jszip";
async function extractPlotlyJs(wheelBytes) {
  const zip = await JSZip2.loadAsync(wheelBytes);
  const f = zip.file("plotly/package_data/plotly.min.js");
  return f ? await f.async("nodebuffer") : null;
}
var init_plotly_assets = __esm({
  "src/offline/plotly-assets.ts"() {
    "use strict";
  }
});

// src/offline/vendor.ts
var vendor_exports = {};
__export(vendor_exports, {
  runOfflineVendor: () => runOfflineVendor
});
import { cpSync, mkdirSync as mkdirSync3, writeFileSync as writeFileSync6, readFileSync as readFileSync8 } from "node:fs";
import path9 from "node:path";
async function runOfflineVendor(opts) {
  const { cfg, distDir, loadPyodideFn, base } = opts;
  const sourceLock = readSourceLock();
  const outDir = path9.join(distDir, "pyodide");
  mkdirSync3(outDir, { recursive: true });
  const srcDir = pyodideDir();
  for (const f of CORE_FILES) {
    try {
      cpSync(path9.join(srcDir, f), path9.join(outDir, f));
    } catch {
    }
  }
  let wheels;
  if (cfg.full) {
    wheels = [];
    for (const e of Object.values(sourceLock.packages)) {
      const bytes = await downloadWheel(e.file_name, e.sha256, cfg.sources, VERSION);
      wheels.push({ fileName: e.file_name, bytes, sha256: e.sha256, entry: e });
    }
  } else {
    wheels = await resolveClosure(cfg, sourceLock, loadPyodideFn);
  }
  for (const w of wheels) {
    if (w.bytes.length) writeFileSync6(path9.join(outDir, w.fileName), w.bytes);
  }
  writeFileSync6(path9.join(outDir, "pyodide-lock.json"), JSON.stringify(buildExtendedLock(sourceLock, wheels)));
  let plotlyJs;
  const plotly = wheels.find((w) => /^plotly-/.test(w.fileName) && w.bytes.length);
  if (plotly) {
    const js = await extractPlotlyJs(plotly.bytes);
    if (js) {
      writeFileSync6(path9.join(distDir, "plotly.min.js"), js);
      plotlyJs = "plotly.min.js";
    }
  }
  const idxPath = path9.join(distDir, "index.html");
  const cfgJson = JSON.stringify({ pyodideBase: base, plotlyJs });
  const tag = `<script>window.__VIEWER_OFFLINE__=${cfgJson}</script>`;
  const html = readFileSync8(idxPath, "utf8").replace("</head>", `${tag}</head>`);
  writeFileSync6(idxPath, html);
}
var CORE_FILES;
var init_vendor = __esm({
  "src/offline/vendor.ts"() {
    "use strict";
    init_lock_types();
    init_resolve();
    init_sources();
    init_lock();
    init_plotly_assets();
    CORE_FILES = [
      "pyodide.mjs",
      "pyodide.asm.mjs",
      "pyodide.asm.wasm",
      "python_stdlib.zip",
      "pyodide.js"
    ];
  }
});

// build.ts
import * as fs from "fs";
import * as path10 from "path";
import { fileURLToPath, pathToFileURL } from "node:url";

// src/deploy/cache-headers.ts
import { writeFileSync } from "node:fs";
import path from "node:path";
var IMMUTABLE = "public, max-age=31536000, immutable";
var REVALIDATE = "no-cache";
function headerRules() {
  return [
    // The Pyodide engine and every wheel under it: the directory is written by
    // `--offline` from a version-pinned lock, and wheel filenames carry their own
    // package version, so these bytes never change under a fixed path.
    { path: "/pyodide/*", headers: { "Cache-Control": IMMUTABLE } },
    // The vendored exlibris runtime + the plotly bundle extracted from its wheel.
    { path: "/exlibris-py.js", headers: { "Cache-Control": IMMUTABLE } },
    { path: "/exlibris-py.css", headers: { "Cache-Control": IMMUTABLE } },
    { path: "/plotly.min.js", headers: { "Cache-Control": IMMUTABLE } },
    // Baked project files change whenever the author edits them, under a stable name.
    { path: "/files/*", headers: { "Cache-Control": REVALIDATE } },
    // A cached service worker script is how a site gets stuck on an old build forever.
    { path: "/sw.js", headers: { "Cache-Control": REVALIDATE } },
    // index.html carries __VIEWER_CONFIG__ (and the data: URLs of small baked files),
    // so it is the one document that must never be served stale. Both spellings: a host
    // serving "/" from index.html does not necessarily apply the "/index.html" rule.
    { path: "/index.html", headers: { "Cache-Control": REVALIDATE } },
    { path: "/", headers: { "Cache-Control": REVALIDATE } }
  ];
}
var PREAMBLE = [
  "# Generated by pybrarian. Cache policy for the deployed site.",
  "#",
  "# Read by Netlify and Cloudflare Pages. GitHub Pages CANNOT set custom response",
  "# headers and ignores this file; there, repeat visitors fall back to the browser's",
  "# heuristic caching, or to the optional service worker (build with --service-worker).",
  "#",
  "# Caveat: exlibris-py.js/.css are served immutable under an unversioned name, so a",
  "# visitor who cached them keeps them across a redeploy that upgrades the runtime.",
  "# Purge the host's cache when upgrading, or enable the service worker, whose cache",
  "# key is a hash of the whole build and which revalidates on every cache miss.",
  "",
  ""
];
function renderHeaders(rules = headerRules()) {
  const body = rules.map((r) => {
    const lines = Object.entries(r.headers).map(([k, v]) => `  ${k}: ${v}`);
    return [r.path, ...lines].join("\n");
  });
  return `${PREAMBLE.join("\n")}${body.join("\n\n")}
`;
}
function writeHeaders(outDir) {
  const p = path.join(outDir, "_headers");
  writeFileSync(p, renderHeaders());
  return p;
}

// src/deploy/service-worker.ts
import { createHash } from "node:crypto";
import { closeSync, existsSync, openSync, readSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync as writeFileSync2 } from "node:fs";
import path2 from "node:path";
var SW_MARKER = "pybrarian-sw";
var SW_FILENAME = "sw.js";
var HASH_EXCLUDE = /* @__PURE__ */ new Set([SW_FILENAME, "index.html"]);
var CHUNK = 1 << 20;
function sha256File(abs) {
  const h = createHash("sha256");
  const fd = openSync(abs, "r");
  try {
    const buf = Buffer.allocUnsafe(CHUNK);
    for (; ; ) {
      const n = readSync(fd, buf, 0, CHUNK, null);
      if (n <= 0) break;
      h.update(buf.subarray(0, n));
    }
  } finally {
    closeSync(fd);
  }
  return h.digest("hex");
}
function listTree(dir, rel = "") {
  const out = [];
  for (const entry of readdirSync(path2.join(dir, rel), { withFileTypes: true })) {
    const child = rel ? `${rel}/${entry.name}` : entry.name;
    if (entry.isDirectory()) out.push(...listTree(dir, child));
    else if (entry.isFile()) out.push(child);
  }
  return out.sort();
}
function computeBuildId(dir) {
  const h = createHash("sha256");
  for (const rel of listTree(dir)) {
    if (HASH_EXCLUDE.has(rel)) continue;
    const abs = path2.join(dir, rel);
    h.update(`${rel}\0${statSync(abs).size}\0${sha256File(abs)}
`);
  }
  return h.digest("hex").slice(0, 16);
}
function renderServiceWorker(buildId) {
  if (!/^[0-9a-f]{8,64}$/.test(buildId)) throw new Error(`service worker: invalid build id ${JSON.stringify(buildId)}`);
  return `// ${SW_MARKER} - generated by pybrarian, safe to delete.
//
// Caches this deploy's Pyodide runtime, wheels and editor bundle so a repeat visit does not
// re-download them. Cross-origin requests are never intercepted, and nothing is ever fetched
// that the page did not request, so an --offline deploy still makes zero external requests.
"use strict";

var CACHE = "${SW_MARKER}-${buildId}";

function scopePath() {
  return new URL(self.registration.scope).pathname;
}

// Version-pinned paths: the Pyodide engine directory, wheels, the vendored editor bundle.
function isImmutable(rel) {
  return rel.indexOf("pyodide/") === 0 ||
    rel === "exlibris-py.js" ||
    rel === "exlibris-py.css" ||
    rel === "plotly.min.js" ||
    /\\.whl$/.test(rel);
}

// The shell and the baked project files: served from network first so an edit shows up at once.
function isShell(rel) {
  return rel === "" || rel === "index.html" || rel.indexOf("files/") === 0;
}

function cacheable(res) {
  return !!res && res.status === 200 && (res.type === "basic" || res.type === "default") &&
    !res.headers.has("content-range");
}

// Returns a promise the fetch handler keeps alive with waitUntil, so a write is not lost to
// the worker being shut down right after the response is returned. Quota or clone errors must
// never surface as a failed page load.
function put(cache, req, res) {
  try { return cache.put(req, res.clone()).catch(function () {}); } catch (e) { return Promise.resolve(); }
}

// Force a revalidation even for assets served with \`Cache-Control: immutable\` (see _headers):
// this only runs on a cache-storage miss, i.e. first visit or after the build id rotated, and
// costs a 304 when the bytes are unchanged.
function revalidating(req) {
  try { return new Request(req, { cache: "no-cache" }); } catch (e) { return req; }
}

async function cacheFirst(event) {
  var req = event.request;
  var cache = await caches.open(CACHE);
  var hit = await cache.match(req, { ignoreSearch: true });
  if (hit) return hit;
  var res = await fetch(revalidating(req));
  if (cacheable(res)) event.waitUntil(put(cache, req, res));
  return res;
}

async function networkFirst(event) {
  var req = event.request;
  var cache = await caches.open(CACHE);
  try {
    var res = await fetch(req);
    if (cacheable(res)) event.waitUntil(put(cache, req, res));
    return res;
  } catch (err) {
    // Offline (or the host is down): fall back to whatever this build already cached.
    var hit = await cache.match(req, { ignoreSearch: true });
    if (!hit && req.mode === "navigate") hit = await cache.match(new URL("index.html", self.registration.scope).href);
    if (hit) return hit;
    throw err;
  }
}

self.addEventListener("install", function (event) {
  // No precache manifest: nothing is downloaded that the page did not ask for.
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", function (event) {
  event.waitUntil((async function () {
    var names = await caches.keys();
    await Promise.all(names.map(function (n) {
      return n !== CACHE && n.indexOf("${SW_MARKER}-") === 0 ? caches.delete(n) : null;
    }));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", function (event) {
  var req = event.request;
  if (req.method !== "GET") return;
  if (req.headers.has("range")) return; // a 206 must never land in the cache
  var url;
  try { url = new URL(req.url); } catch (e) { return; }
  if (url.origin !== self.location.origin) return; // never touch another origin
  var scope = scopePath();
  if (url.pathname.indexOf(scope) !== 0) return;
  var rel = url.pathname.slice(scope.length);
  if (isImmutable(rel)) { event.respondWith(cacheFirst(event)); return; }
  if (req.mode === "navigate" || isShell(rel)) { event.respondWith(networkFirst(event)); return; }
  // Anything else falls through to the network untouched.
});
`;
}
function registrationSnippet() {
  return `<script>if("serviceWorker" in navigator){addEventListener("load",function(){navigator.serviceWorker.register("${SW_FILENAME}").catch(function(){})})}</script>`;
}
function injectBeforeHead(distDir, snippet) {
  const idx = path2.join(distDir, "index.html");
  const html = readFileSync(idx, "utf8");
  if (html.includes(snippet)) return;
  if (!html.includes("</head>")) throw new Error(`service worker: ${idx} has no </head> to inject into.`);
  writeFileSync2(idx, html.replace("</head>", `${snippet}</head>`));
}
function emitServiceWorker(outDir) {
  const buildId = computeBuildId(outDir);
  const p = path2.join(outDir, SW_FILENAME);
  writeFileSync2(p, renderServiceWorker(buildId));
  injectBeforeHead(outDir, registrationSnippet());
  return { path: p, buildId };
}
function removeGeneratedServiceWorker(outDir) {
  const p = path2.join(outDir, SW_FILENAME);
  if (!existsSync(p)) return false;
  let head;
  try {
    head = readFileSync(p, "utf8").slice(0, 200);
  } catch {
    return false;
  }
  if (!head.includes(SW_MARKER)) return false;
  rmSync(p, { force: true });
  return true;
}

// build.ts
function packageRoot() {
  let dir = path10.dirname(fileURLToPath(import.meta.url));
  for (; ; ) {
    if (fs.existsSync(path10.join(dir, "vendor", "exlibris-py.js"))) return dir;
    const parent = path10.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  throw new Error(
    "pybrarian is missing its vendored exlibris runtime (vendor/exlibris-py.js).\n  In a source checkout, run: tools/vendor-exlibris.sh"
  );
}
var VENDOR_FILES = ["exlibris-py.js", "exlibris-py.css"];
function packageVersion(root) {
  try {
    const pkg = JSON.parse(fs.readFileSync(path10.join(root, "package.json"), "utf8"));
    return pkg.version ?? "0.0.0";
  } catch {
    return "0.0.0";
  }
}
function shouldVendorOffline(argv = process.argv) {
  return argv.includes("--offline");
}
function shouldDeploy(argv = process.argv) {
  return argv.includes("--deploy");
}
function shouldEmitServiceWorker(argv = process.argv) {
  return argv.includes("--service-worker");
}
function offlineBase() {
  return "./pyodide/";
}
function assertAppOfflineCoverage(cfg, offline) {
  if (cfg.app && offline && cfg.requirements.length === 0) {
    throw new Error(
      "app.json source + --offline: list packages in `requirements` (app.json content isn't on disk to import-scan)."
    );
  }
}
var USAGE = `pybrarian - bundle Python files and packages into a deployable Pyodide site

Usage:
  pybrarian [options] [project-dir]

Options:
  -p, --project <dir>  Project directory holding pyodide-deploy.json / pyodide-offline.json
                       and the files it references (default: current directory). May also be
                       given as a positional argument.
  -o, --out <dir>      Output directory (default: <project-dir>/dist)
      --deploy         Bake the project's files into the site and inject its viewer config
      --offline        Vendor the resolved Python wheel closure into <out>/pyodide so the
                       site runs with no network access
      --full           With --offline, vendor every package in the Pyodide lock, not just
                       the closure the project needs
      --service-worker Emit sw.js so returning visitors reuse the cached Pyodide runtime and
                       wheels instead of re-downloading them (off by default; may also be set
                       as "serviceWorker": true in the deploy config)
  -h, --help           Show this message
  -V, --version        Print the pybrarian version

With no flags, pybrarian only copies the exlibris runtime into <out>; the page needs a
--deploy build to receive a viewer config.`;
function parseCliOptions(argv, cwd = process.cwd()) {
  let project;
  let out;
  let help = false;
  let version = false;
  const needsValue = (i, flag) => {
    const v = argv[i + 1];
    if (v === void 0 || v.startsWith("-")) throw new Error(`${flag} requires a directory argument`);
    return v;
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    switch (a) {
      case "-p":
      case "--project":
        project = needsValue(i, a);
        i++;
        break;
      case "-o":
      case "--out":
        out = needsValue(i, a);
        i++;
        break;
      case "--deploy":
      case "--offline":
      case "--full":
      case "--service-worker":
        break;
      case "-h":
      case "--help":
        help = true;
        break;
      case "-V":
      case "--version":
        version = true;
        break;
      default:
        if (a.startsWith("-")) throw new Error(`unknown option: ${a}

${USAGE}`);
        if (project !== void 0) throw new Error(`unexpected extra argument: ${a}`);
        project = a;
    }
  }
  const projectDir = path10.resolve(cwd, project ?? ".");
  return {
    projectDir,
    outDir: path10.resolve(cwd, out ?? path10.join(projectDir, "dist")),
    deploy: shouldDeploy(argv),
    offline: shouldVendorOffline(argv),
    full: argv.includes("--full"),
    serviceWorker: shouldEmitServiceWorker(argv),
    help,
    version
  };
}
async function build(opts) {
  const root = packageRoot();
  const { projectDir, outDir } = opts;
  if (!fs.existsSync(projectDir) || !fs.statSync(projectDir).isDirectory()) {
    throw new Error(`project directory not found: ${projectDir}`);
  }
  fs.mkdirSync(outDir, { recursive: true });
  for (const f of VENDOR_FILES) {
    fs.copyFileSync(path10.join(root, "vendor", f), path10.join(outDir, f));
  }
  fs.copyFileSync(path10.join(root, "host.html"), path10.join(outDir, "index.html"));
  console.log(`Vendored exlibris-py bundle into ${outDir}.`);
  writeHeaders(outDir);
  const cfg = opts.deploy || opts.offline ? await buildProject(opts) : void 0;
  if (opts.serviceWorker || cfg?.serviceWorker) {
    const { buildId } = emitServiceWorker(outDir);
    console.log(`Service worker enabled (cache pybrarian-sw-${buildId}).`);
  } else if (removeGeneratedServiceWorker(outDir)) {
    console.log("Removed the service worker left by an earlier --service-worker build.");
  }
}
async function buildProject(opts) {
  const { projectDir, outDir } = opts;
  const { parseDeployConfig: parseDeployConfig2 } = await Promise.resolve().then(() => (init_config(), config_exports));
  const flags = [opts.full ? "--full" : "", opts.serviceWorker ? "--service-worker" : ""].filter(Boolean);
  const cfg = parseDeployConfig2(flags, projectDir);
  if (cfg.unknownKeys.length) {
    console.warn(
      `Ignoring ${cfg.unknownKeys.length} unrecognised config key(s): ${cfg.unknownKeys.join(", ")}.`
    );
  }
  assertAppOfflineCoverage(cfg, opts.offline);
  const onDiskPyPaths = [];
  if (opts.deploy) {
    const { resolveDeployFiles: resolveDeployFiles2 } = await Promise.resolve().then(() => (init_resolve_files(), resolve_files_exports));
    const { bake: bake2 } = await Promise.resolve().then(() => (init_bake(), bake_exports));
    const { assembleViewerConfig: assembleViewerConfig2 } = await Promise.resolve().then(() => (init_viewer_config(), viewer_config_exports));
    const { injectViewerConfig: injectViewerConfig2 } = await Promise.resolve().then(() => (init_inject(), inject_exports));
    const resolved = resolveDeployFiles2(cfg, projectDir);
    for (const f of resolved) if (f.name.endsWith(".py")) onDiskPyPaths.push(path10.resolve(projectDir, f.name));
    const baked = bake2(resolved, cfg, outDir);
    const config = assembleViewerConfig2(baked, cfg, {
      engineBaseUrl: opts.offline ? offlineBase() : void 0,
      projectName: cfg.projectName ?? "pybrarian"
    });
    injectViewerConfig2(outDir, config, cfg.allowUrlOverride);
    if (baked.files.length === 0) {
      console.log(`Baked 0 file(s) into ${outDir} - bare REPL, no starter files bundled.`);
    } else {
      console.log(`Baked ${baked.files.length} file(s) into ${outDir}.`);
    }
  }
  if (opts.offline) {
    const { runOfflineVendor: runOfflineVendor2 } = await Promise.resolve().then(() => (init_vendor(), vendor_exports));
    const { loadPyodide } = await import("pyodide");
    if (onDiskPyPaths.length) cfg.scanFiles = [...cfg.scanFiles, ...onDiskPyPaths];
    console.log(`Vendoring offline Pyodide (${cfg.full ? "full" : "selective"})...`);
    await runOfflineVendor2({ cfg, distDir: outDir, loadPyodideFn: loadPyodide, base: offlineBase() });
    console.log("Offline vendoring complete.");
  }
  return cfg;
}
async function main(argv = process.argv.slice(2)) {
  const opts = parseCliOptions(argv);
  if (opts.help) {
    console.log(USAGE);
    return;
  }
  if (opts.version) {
    console.log(packageVersion(packageRoot()));
    return;
  }
  await build(opts);
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((err) => {
    console.error(err instanceof Error ? err.message : err);
    process.exit(1);
  });
}
export {
  USAGE,
  assertAppOfflineCoverage,
  build,
  main,
  offlineBase,
  packageRoot,
  parseCliOptions,
  shouldDeploy,
  shouldEmitServiceWorker,
  shouldVendorOffline
};
