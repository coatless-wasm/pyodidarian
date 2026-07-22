import { describe, it, expect, beforeAll } from "vitest";
import { loadPyodide } from "pyodide";
import { PyodideEngineDriver } from "../src/engine/pyodide-driver";
import type { BootOptions } from "viewer-core";

const boot: BootOptions = { config: { schemaVersion: 2, engine: "pyodide", engineVersion: "0", projectName: "t", panels: {} }, terminal: { write() {}, clear() {}, onInput: () => () => {} }, plot: { push() {}, clear() {} }, onStatus() {} };

const textOf = (r: { records: { kind: string }[] }) =>
  r.records
    .map((x) => ("text" in x ? (x as { text: string }).text : "message" in x ? (x as { message: string }).message : ""))
    .join(" ");

describe("evalConsole", () => {
  let d: PyodideEngineDriver;
  beforeAll(async () => {
    d = new PyodideEngineDriver({ loadPyodide });
    await d.boot(boot);
    await d.installPackages(["matplotlib"]);
  }, 120000);

  it("captures a value record", async () => {
    const r = await d.evalConsole("1 + 1");
    expect(r.isError).toBe(false);
    expect(r.records.some((x) => x.kind === "value" && x.text.includes("2"))).toBe(true);
  });
  it("captures stdout", async () => {
    const r = await d.evalConsole("print('hi')");
    expect(r.records.some((x) => x.kind === "stdout" && x.text.includes("hi"))).toBe(true);
  });
  it("flags incomplete input", async () => {
    expect((await d.evalConsole("def f():")).incomplete).toBe(true);
  });
  it("reports errors as an error record", async () => {
    const r = await d.evalConsole("raise ValueError('boom')");
    expect(r.isError).toBe(true);
    expect(r.records.some((x) => x.kind === "error" && x.message.includes("boom"))).toBe(true);
  });

  // Regression: a complete multi-line / multi-statement block (as the editor's
  // "Run whole file" submits) must execute end-to-end, not just a single statement.
  it("runs a complete def + comprehension block and yields its value", async () => {
    const r = await d.evalConsole("def sq(x):\n    return x*x\n[sq(i) for i in range(6)]");
    expect(r.incomplete).toBe(false);
    expect(r.isError).toBe(false);
    expect(textOf(r)).toContain("25"); // sq(5) == 25, part of [0, 1, 4, 9, 16, 25]
  });
  it("runs a multi-statement import + matplotlib block and captures a figure", async () => {
    const r = await d.evalConsole(
      "import matplotlib.pyplot as plt\nplt.plot([1,4,9,16,25])\nplt.title('t')\nplt.gcf()"
    );
    expect(r.incomplete).toBe(false);
    expect(r.isError).toBe(false);
    expect(r.figures.length).toBeGreaterThanOrEqual(1);
  }, 60000);

  // Auto-import: evalConsole loadPackagesFromImports()s the code before running it, so a bare
  // `import` of a distribution package that was never explicitly installed still works. This is
  // what lets a shared link carry only the code (no ?packages= list). pyyaml (import name `yaml`)
  // is in the Pyodide distribution and is NOT pulled in by the matplotlib install in beforeAll.
  it("auto-loads a distribution package from a bare import (no explicit install)", async () => {
    const r = await d.evalConsole("import yaml\nyaml.safe_load('n: 42')['n']");
    expect(r.isError).toBe(false);
    expect(textOf(r)).toContain("42");
  }, 60000);
});
