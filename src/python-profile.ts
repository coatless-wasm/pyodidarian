import { python } from "@codemirror/lang-python";
import type { EngineDriver } from "viewer-core";
import type { EngineProfile } from "viewer-shell";
import { PyodideEngineDriver } from "./engine/pyodide-driver";

// The entire engine-specific surface the shared viewer-shell sees for Python.
// The shell never inspects driver.id — every Python literal (home dir, banner,
// file extension, matplotlib preload) rides this profile.
export const pythonProfile: EngineProfile = {
  language: python(),
  scriptsDir: "/home/pyodide",
  defaultFileName: "untitled.py",
  fileExtension: ".py",
  engineLabel: "Python",
  // Static welcome lines. The dynamic "Use Ctrl+C to interrupt." suffix is the
  // shell's concern (it reads driver.interruptSupported), so it is not encoded here.
  readyBanner: ["Pyodide REPL ready.", "Type Python code and press Enter."],
  showModulesTab: true,
  // help(obj) renders its doc into a Help tab (see eval-console _wv_help), matching webR's
  // ?topic pane instead of dumping the docstring into the console.
  showHelpTab: true,
  promptPrimary: ">>> ",
  promptContinuation: "... ",
  // Preload matplotlib so plots render out of the box. The driver already set the
  // non-interactive Agg backend in boot(); eval_code_async does not auto-install
  // imports, so without this `import matplotlib` would fail. loadPackage is
  // Pyodide-specific, so we narrow the generic EngineDriver to the concrete
  // app-owned driver here (the shell stays engine-neutral; this profile does not).
  async onAfterBoot(driver: EngineDriver, onStatus: (msg: string) => void): Promise<void> {
    try {
      onStatus("Loading matplotlib...");
      await (driver as PyodideEngineDriver).pyodide.loadPackage("matplotlib");
    } catch {
      // Plotting will be unavailable, but the REPL still works.
    }
  },
};
