import { describe, it, expect } from "vitest";
import { loadPyodide } from "pyodide";
import { PyodideEngineDriver } from "../src/engine/pyodide-driver";
import type { BootOptions } from "viewer-core";

const boot: BootOptions = { config: { schemaVersion: 2, engine: "pyodide", engineVersion: "0", projectName: "t", panels: {} }, terminal: { write() {}, clear() {}, onInput: () => () => {} }, plot: { push() {}, clear() {} }, onStatus() {} };

// A distribution package must install via the native loadPackage, NOT micropip (which does a
// slow PyPI round-trip that can hang boot). Guards against a regression reordering to
// micropip-first: micropip is loaded lazily, so it must stay untouched for a pure-distribution
// install.
describe("installPackages prefers loadPackage over micropip", () => {
  it("installs a distribution package without loading micropip", async () => {
    const d = new PyodideEngineDriver({ loadPyodide });
    await d.boot(boot);
    expect((d as unknown as { micropip: unknown }).micropip).toBeUndefined();

    await d.installPackages(["pandas"]); // a Pyodide-distribution package

    const r = await d.evalConsole("import pandas as pd; pd.__name__");
    expect(r.isError).toBe(false);
    expect(r.records.some((x) => x.kind === "value" && x.text.includes("pandas"))).toBe(true);

    // micropip was never fetched — loadPackage handled the distribution package.
    expect((d as unknown as { micropip: unknown }).micropip).toBeUndefined();
  }, 180000);
});
