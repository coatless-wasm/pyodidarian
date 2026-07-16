import { describe, it, expect, beforeAll } from "vitest";
import { loadPyodide } from "pyodide";
import { PyodideEngineDriver } from "../src/engine/pyodide-driver";
import type { BootOptions, FigureBlob } from "viewer-core";

describe("matplotlib Agg capture", () => {
  let d: PyodideEngineDriver;
  const pushed: FigureBlob[] = [];
  beforeAll(async () => {
    d = new PyodideEngineDriver({ loadPyodide });
    await d.boot({
      config: { schemaVersion: 2, engine: "pyodide", engineVersion: "0", projectName: "t", panels: {} },
      terminal: { write() {}, clear() {}, onInput: () => () => {} },
      plot: { push: (f) => pushed.push(f), clear() {} },
      onStatus() {},
    } as BootOptions);
    await d.installPackages(["matplotlib"]);
  }, 60000);
  it("produces a PNG figure blob pushed to the sink", async () => {
    const r = await d.evalConsole("import matplotlib.pyplot as plt; plt.plot([1,2,3]); plt.gcf()");
    expect(r.figures.length).toBeGreaterThanOrEqual(1);
    const png = r.figures[0];
    expect(png.mime).toBe("image/png");
    expect(png.bytes.slice(0, 8)).toEqual(new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])); // PNG magic
    expect(pushed.length).toBeGreaterThanOrEqual(1);
  }, 60000);
});
