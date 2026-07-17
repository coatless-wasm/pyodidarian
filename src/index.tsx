import { parseUrlConfig, encodeCode, type UrlConfig } from "./url-config";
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

// Map the parsed URL config onto the engine-neutral ViewerConfig the shell consumes.
// The shell owns file seeding, editor-open, autorun, package install, REPL loop and
// record routing; every panel/file/package decision travels through this object.
function toViewerConfig(url: UrlConfig): ViewerConfig {
  const files: ViewerFile[] =
    url.files.length > 0
      ? url.files.map((f, i) => inlineFile(f.name, f.content, i === 0))
      : url.code
        ? [inlineFile(pythonProfile.defaultFileName, url.code, true)]
        : [];
  const names = files.map((f) => f.name);
  return {
    schemaVersion: 2,
    engine: "pyodide",
    engineVersion: ENGINE_VERSION,
    projectName: "pyodide-repl",
    panels: {
      editor: url.mode.editor,
      terminal: url.mode.terminal,
      files: url.mode.files,
      plot: url.mode.plot,
      // The Environment/Modules inspector shares the right column with Files,
      // matching the pre-flip layout where both appeared together.
      environment: url.mode.files,
    },
    packages: { install: url.packages },
    files,
    autoOpen: names,
    autoRun: url.autorun ? names : [],
  };
}

const config = toViewerConfig(parseUrlConfig());
const driver = new PyodideEngineDriver();
const root = document.getElementById("root")!;
mountViewerShell(root, { driver, profile: pythonProfile, config });
