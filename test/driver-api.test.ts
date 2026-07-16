import { describe, it, expect, beforeAll } from "vitest";
import { loadPyodide } from "pyodide";
import { PyodideEngineDriver } from "../src/engine/pyodide-driver";
import type { BootOptions } from "viewer-core";

const boot: BootOptions = { config: { schemaVersion: 2, engine: "pyodide", engineVersion: "0", projectName: "t", panels: {} }, terminal: { write() {}, clear() {}, onInput: () => () => {} }, plot: { push() {}, clear() {} }, onStatus() {} };

describe("driver api", () => {
  let d: PyodideEngineDriver;
  beforeAll(async () => { d = new PyodideEngineDriver({ loadPyodide }); await d.boot(boot); });

  it("installPackages tolerates a nonexistent package without throwing", async () => {
    await expect(d.installPackages(["definitely-not-a-real-pkg-xyz"])).resolves.not.toThrow();
  });
  it("complete returns completions for a partial identifier", async () => {
    await d.evalConsole("import math");
    const cs = await d.complete({ code: "math.sq", offset: 7 });
    expect(cs.some((c) => c.label.includes("sqrt"))).toBe(true);
  });
  it("inspectEnvironment reports a defined variable", async () => {
    await d.evalConsole("xyz = 42");
    const env = await d.inspectEnvironment();
    expect(env.some((e) => e.name === "xyz" && e.type === "int")).toBe(true);
  });
});
