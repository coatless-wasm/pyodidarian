import { describe, it, expect } from "vitest";
import { loadPyodide } from "pyodide";
import { resolveClosure } from "../../src/offline/resolve";
import { readSourceLock } from "../../src/offline/lock-types";
import { defaultSources } from "../../src/offline/config";

describe("resolveClosure", () => {
  it("captures the distribution closure incl. shared libs and a PyPI-only wheel", async () => {
    const lock = readSourceLock();
    const cfg = { requirements: ["scipy", "plotly"], sources: defaultSources(), scanFiles: [], full: false };
    const wheels = await resolveClosure(cfg, lock, loadPyodide);
    const names = wheels.map((w) => w.fileName);
    expect(names.some((n) => /^scipy-/.test(n))).toBe(true);
    expect(names.some((n) => /^numpy-/.test(n))).toBe(true);      // transitive dep (fetched via fresh cache)
    expect(names.some((n) => /^plotly-/.test(n))).toBe(true);     // PyPI-only via micropip
    const plotly = wheels.find((w) => /^plotly-/.test(w.fileName))!;
    expect(plotly.sha256).toMatch(/^[0-9a-f]{64}$/);
    expect(plotly.entry.imports).toContain("plotly");
    expect(plotly.entry.package_type).toBe("package");
  }, 180000);
});
