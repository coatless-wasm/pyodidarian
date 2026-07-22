// test/deploy/viewer-config.test.ts
import { describe, it, expect } from "vitest";
import { assembleViewerConfig } from "../../src/deploy/viewer-config";

const cfg: any = { mountPoint: "/home/pyodide", panels: undefined, allowUrlOverride: false };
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
