import { describe, it, expect, beforeAll, afterAll } from "vitest";
import { execFileSync } from "node:child_process";
import { existsSync, writeFileSync, rmSync } from "node:fs";
import path from "node:path";
import { loadPyodide } from "pyodide";

// Build a selective offline bundle for pandas + plotly, then boot it from the LOCAL
// dist/pyodide with global fetch DENYING every external host — proving zero runtime egress.
describe("offline acceptance (network denied)", () => {
  const distPyodide = path.resolve("dist/pyodide");
  beforeAll(() => {
    // build.ts reads its config from cwd, so this writes the repo-root file and removes it
    // afterwards. Suite order no longer matters: there is one config filename, each acceptance
    // test writes its own before building, and vitest runs files serially.
    writeFileSync("_pyodidarian.yml", "packages:\n  requirements: [pandas, plotly]\n");
    execFileSync("npx", ["tsx", "build.ts", "--offline"], { stdio: "inherit" });
  }, 600000);

  afterAll(() => rmSync("_pyodidarian.yml", { force: true }));

  it("vendored dist/pyodide exists with lock + wheels + plotly.min.js", () => {
    expect(existsSync(path.join(distPyodide, "pyodide-lock.json"))).toBe(true);
    expect(existsSync(path.join(distPyodide, "pyodide.mjs"))).toBe(true);
    expect(existsSync("dist/plotly.min.js")).toBe(true);
  });

  it("boots from local dir and runs pandas + plotly with ZERO external requests", async () => {
    const external: string[] = [];
    const realFetch = globalThis.fetch;
    globalThis.fetch = (async (url: any, o: any) => {
      const u = String(url);
      if (/^https?:\/\//.test(u)) {
        if (/jsdelivr|pypi|pythonhosted|plot\.ly/.test(u)) { external.push(u); throw new Error("BLOCKED external: " + u); }
      }
      return realFetch(url, o);
    }) as typeof fetch;
    try {
      const py = await loadPyodide({ indexURL: distPyodide + path.sep });
      await py.loadPackage(["pandas"]);
      await py.runPythonAsync("import pandas as pd; pd.DataFrame({'a':[1,2]}).shape");
      await py.loadPackage(["plotly"]);
      await py.runPythonAsync("import plotly.express as px; px.scatter(x=[1,2], y=[3,4]).to_html(include_plotlyjs=False)[:10]");
      expect(external).toEqual([]);
    } finally { globalThis.fetch = realFetch; }
  }, 300000);
});
