import { encodeCode } from "./url-config";
import { parseViewerUrl } from "viewer-core";
import type { ViewerConfig, ViewerFile } from "viewer-core";
import { mountViewerShell } from "viewer-shell";
import { PyodideEngineDriver } from "./engine/pyodide-driver";
import { pythonProfile } from "./python-profile";
import { chooseSource, type DeployGlobal } from "./deploy-source";

// Pyodide package version the app bundles (matches devDependency "pyodide").
const ENGINE_VERSION = "314.0.2";

// viewer-core's ViewerConfig is engine-neutral and has no plotlyJsUrl field (it's
// pyodide-specific). Threaded as an ad-hoc extension rather than widening the shared type.
type PyodideViewerConfig = ViewerConfig & { plotlyJsUrl?: string };

// Runtime offline config injected by the offline build (src/offline/vendor.ts) as
// `<script>window.__VIEWER_OFFLINE__=...</script>` in dist/index.html. Absent in the
// CDN build, so every access below is optional-chained. NOT an esbuild define: this is a
// runtime global read at boot, so eval-console.ts/load-pyodide.ts stay define-free and the
// vitest driver tests (which run no esbuild pass) keep booting.
const offline = (window as any).__VIEWER_OFFLINE__ as { pyodideBase?: string; plotlyJs?: string } | undefined;
// plotlyJs is a RELATIVE filename (e.g. "plotly.min.js") written next to dist/index.html.
// Resolve it to an ABSOLUTE url against document.baseURI: the pyodide-driver's plotly branch
// runs inside a sandboxed srcdoc iframe with no base URL of its own (Spike B), so a relative
// url there would fail to load regardless of hosting sub-path.
const plotlyJsUrl = offline?.plotlyJs ? new URL(offline.plotlyJs, document.baseURI).href : undefined;

// Deployment-baked config injected by the build's injectDeployConfig (Task 4) as
// `<script>window.__VIEWER_DEPLOY__=...</script>`. Absent when the app was built without
// `deploy` config (the plain CDN/offline builds), so this stays optional-chained/undefined-checked
// throughout — same runtime-global-read rationale as `offline` above.
const deploy = (window as any).__VIEWER_DEPLOY__ as DeployGlobal | undefined;

// Encode inline file content (from the base64 URL param) as a data: URI so the
// shell's generic file-seeding can fetch it via ViewerFile.fetchPath — no inline
// engine reach, and no contract change (data: URLs are fetchable). vfsPath places
// the file under the profile's scripts dir.
function inlineFile(name: string, content: string, isEntry: boolean): ViewerFile {
  return {
    name,
    vfsPath: `${pythonProfile.scriptsDir}/${name}`,
    fetchPath: `data:text/plain;base64,${encodeCode(content)}`,
    isEntry,
  };
}

// Map the parsed share URL onto the engine-neutral ViewerConfig the shell consumes. Uses
// viewer-core's parseViewerUrl (the SAME codec the shell's Share modal builds with), so a
// link produced by this app's own Share button actually loads here — it also still accepts
// the legacy `?code=` query links. The shell owns file seeding, editor-open, autorun,
// package install, REPL loop and record routing; every decision travels through this object.
function toViewerConfig(parsed: ReturnType<typeof parseViewerUrl>): PyodideViewerConfig {
  const files: ViewerFile[] = (parsed.items ?? []).map((it, i) =>
    inlineFile(it.name, it.text ?? "", i === 0),
  );
  const names = files.map((f) => f.name);
  const o = parsed.overrides;
  const p = o.panels ?? { editor: true, terminal: true, files: true, plot: true, environment: true };
  return {
    schemaVersion: 2,
    engine: "pyodide",
    engineVersion: ENGINE_VERSION,
    // URL override wins; otherwise fall back to the offline build's local pyodide dir.
    engineBaseUrl: o.engineBaseUrl ?? offline?.pyodideBase,
    plotlyJsUrl,
    projectName: "pyodide-repl",
    panels: {
      editor: p.editor,
      terminal: p.terminal,
      files: p.files,
      plot: p.plot,
      // The Environment/Modules inspector shares the right column with Files.
      environment: p.files,
    },
    packages: o.packages ?? { install: [] },
    files,
    autoOpen: names,
    autoRun: parsed.autorun ? names : [],
  };
}

// A malformed share URL must not keep the app from mounting.
let parsedUrl: ReturnType<typeof parseViewerUrl>;
try {
  parsedUrl = parseViewerUrl(window.location.href);
} catch (err) {
  console.error("Failed to parse share URL; loading without it:", err);
  parsedUrl = { overrides: {}, autorun: false };
}
const urlHasCode = parsedUrl.items !== undefined;
let config: PyodideViewerConfig;
if (chooseSource(urlHasCode, deploy) === "baked" && deploy) {
  config = {
    schemaVersion: 2,
    engine: "pyodide",
    engineVersion: ENGINE_VERSION,
    engineBaseUrl: offline?.pyodideBase,
    plotlyJsUrl,
    projectName: "pyodide-repl",
    panels: deploy.panels ?? { editor: true, terminal: true, files: true, plot: true, environment: true },
    packages: { install: [] },
    files: deploy.files,
    autoOpen: deploy.files.filter((f) => f.isEntry).map((f) => f.vfsPath),
    autoRun: deploy.autoRun,
  };
} else {
  config = toViewerConfig(parsedUrl);
}
const driver = new PyodideEngineDriver();
const root = document.getElementById("root")!;
mountViewerShell(root, { driver, profile: pythonProfile, config });
