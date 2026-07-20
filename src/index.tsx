import { encodeCode } from "./url-config";
import { parseViewerUrl } from "viewer-core";
import type { ViewerConfig, ViewerFile } from "viewer-core";
import { mountViewerShell } from "viewer-shell";
import { PyodideEngineDriver } from "./engine/pyodide-driver";
import { pythonProfile } from "./python-profile";

// Pyodide package version the app bundles (matches devDependency "pyodide").
const ENGINE_VERSION = "314.0.2";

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
function toViewerConfig(parsed: ReturnType<typeof parseViewerUrl>): ViewerConfig {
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
const config = toViewerConfig(parsedUrl);
const driver = new PyodideEngineDriver();
const root = document.getElementById("root")!;
mountViewerShell(root, { driver, profile: pythonProfile, config });
