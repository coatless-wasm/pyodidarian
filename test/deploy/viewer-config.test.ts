// test/deploy/viewer-config.test.ts
import { describe, it, expect } from "vitest";
import { assembleViewerConfig } from "../../src/deploy/viewer-config";

const cfg: any = { mountPoint: "/home/pyodide", panels: undefined, allowUrlOverride: false, requirements: [] };
const baked = {
  files: [{ name: "app.py", vfsPath: "/home/pyodide/app.py", fetchPath: "data:...", isEntry: true }],
  autoRun: ["/home/pyodide/app.py"], sourcePyPaths: [],
};

describe("assembleViewerConfig", () => {
  it("builds a v2 ViewerConfig with baked files, isEntry autoOpen, and engineBaseUrl when offline", () => {
    const c = assembleViewerConfig(baked as any, cfg, { engineBaseUrl: "./pyodide/", projectName: "pybrarian" });
    expect(c.schemaVersion).toBe(2);
    expect(c.engine).toBe("pyodide");
    expect(c.engineVersion).toBe("314.0.2");
    expect(c.engineBaseUrl).toBe("./pyodide/");
    expect(c.mountPoint).toBe("/home/pyodide");
    expect(c.files).toEqual(baked.files);
    expect(c.autoOpen).toEqual(["/home/pyodide/app.py"]); // isEntry file's vfsPath
    expect(c.autoRun).toEqual(["/home/pyodide/app.py"]);
    expect(c.panels?.environment).toBe(c.panels?.files);   // environment coupled to files
  });
  it("omits engineBaseUrl when not offline", () => {
    const c = assembleViewerConfig(baked as any, cfg, { projectName: "pybrarian" });
    expect(c.engineBaseUrl).toBeUndefined();
  });
  it("emits files as a real empty array for a bare REPL (zero baked files)", () => {
    const bareBaked = { files: [], autoRun: [], sourcePyPaths: [] };
    const c = assembleViewerConfig(bareBaked as any, cfg, { projectName: "pybrarian" });
    expect(c.files).toEqual([]);
    expect(Array.isArray(c.files)).toBe(true);
    expect(c.autoOpen).toEqual([]);
    expect(c.autoRun).toEqual([]);
    // must serialize as `"files":[]`, never dropped (undefined) or nulled.
    expect(JSON.stringify(c)).toContain(`"files":[]`);
  });
  // Regression: packages.install used to be hardcoded to []. exlibris preloads exactly
  // config.packages.install (Shell.tsx: `config.packages?.install ?? []`), so declared
  // `requirements` were vendored for offline use but never installed into the session —
  // the REPL booted without them and the very first `import pandas` failed.
  it("preloads the declared requirements via packages.install", () => {
    const withReqs: any = { ...cfg, requirements: ["pandas", "plotly"] };
    const c = assembleViewerConfig(baked as any, withReqs, { projectName: "pybrarian" });
    expect(c.packages?.install).toEqual(["pandas", "plotly"]);
  });

  it("installs the same packages offline as online (engineBaseUrl only moves the wheels)", () => {
    const withReqs: any = { ...cfg, requirements: ["numpy"] };
    const online = assembleViewerConfig(baked as any, withReqs, { projectName: "pybrarian" });
    const offline = assembleViewerConfig(baked as any, withReqs, {
      engineBaseUrl: "./pyodide/", projectName: "pybrarian",
    });
    expect(offline.packages?.install).toEqual(online.packages?.install);
    expect(offline.packages?.install).toEqual(["numpy"]);
  });

  it("emits packages.install as a real empty array when nothing is declared", () => {
    const c = assembleViewerConfig(baked as any, cfg, { projectName: "pybrarian" });
    expect(c.packages?.install).toEqual([]);
    expect(Array.isArray(c.packages?.install)).toBe(true);
    // the shared v2 schema types install as string[]: never undefined/null in the injected JSON.
    expect(JSON.stringify(c)).toContain(`"packages":{"install":[]}`);
  });

  it("trims and dedupes requirements so a package is never installed twice", () => {
    const messy: any = { ...cfg, requirements: ["pandas", " pandas ", "", "  ", "numpy"] };
    const c = assembleViewerConfig(baked as any, messy, { projectName: "pybrarian" });
    expect(c.packages?.install).toEqual(["pandas", "numpy"]);
  });

  it("keeps packages.install an array when requirements is absent entirely", () => {
    const noReqs: any = { mountPoint: "/home/pyodide", allowUrlOverride: false };
    const c = assembleViewerConfig(baked as any, noReqs, { projectName: "pybrarian" });
    expect(c.packages?.install).toEqual([]);
  });

  it("couples panels.environment to panels.files, ignoring a supplied panels.environment", () => {
    // files:false, environment:true — if environment tracked its own supplied value, it would
    // stay true here. It doesn't: the production code sets `environment: dp.files`, so this
    // proves the coupling causally rather than by the files===environment default coincidence.
    const cfgWithPanels: any = {
      mountPoint: "/home/pyodide",
      panels: { files: false, environment: true },
      allowUrlOverride: false,
    };
    const c = assembleViewerConfig(baked as any, cfgWithPanels, { projectName: "pybrarian" });
    expect(c.panels?.files).toBe(false);
    expect(c.panels?.environment).toBe(false);
  });
});
