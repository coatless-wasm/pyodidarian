import { describe, it, expect, beforeAll, afterAll } from "vitest";
import { execFileSync } from "node:child_process";
import { existsSync, writeFileSync, readFileSync, rmSync } from "node:fs";
import path from "node:path";
import { loadPyodide } from "pyodide";

describe("deploy acceptance", () => {
  beforeAll(() => {
    writeFileSync("playground.py", "import pandas as pd\ndf = pd.DataFrame({'a':[1,2]})\n");
    // requirements is deliberately EMPTY: pandas must be vendored solely because the build
    // scans the baked playground.py's `import pandas` (Task 5 threads the resolved .py path into
    // scanFiles). If that wiring regressed, nothing would be vendored and the offline boot below
    // would fail — so this fixture proves the import-scan path, not the requirements list.
    writeFileSync("pyodide-deploy.json", JSON.stringify({
      files: ["playground.py"], entry: "playground.py", requirements: [],
    }));
    // build.ts now vendors exlibris's prebuilt exlibris-py bundle into dist/ instead of
    // bundling an app itself, so the exlibris dist/ output must exist first.
    execFileSync("npm", ["run", "build"], { cwd: path.resolve("../exlibris"), stdio: "inherit" });
    execFileSync("npx", ["tsx", "build.ts", "--deploy", "--offline"], { stdio: "inherit" });
  }, 600000);

  // These fixtures live at the repo root because build.ts reads its config from cwd. Since
  // pyodide-deploy.json outranks pyodide-offline.json in CONFIG_NAMES, leaving it on disk would
  // shadow the plain --offline acceptance test's config. Clean up so the suite stays isolated.
  afterAll(() => {
    rmSync("playground.py", { force: true });
    rmSync("pyodide-deploy.json", { force: true });
  });

  it("--deploy --offline vendors exlibris-py + injects __VIEWER_CONFIG__ + vendors pyodide", () => {
    // baked file is a real asset or data URL, and the viewer config names it:
    const html = readFileSync("dist/index.html", "utf8");
    expect(html).toContain("__VIEWER_CONFIG__");
    expect(html).toContain("playground.py");
    expect(existsSync("dist/exlibris-py.js")).toBe(true); // vendored exlibris-py bundle
    expect(existsSync("dist/pyodide/pyodide-lock.json")).toBe(true); // offline vendored
  });

  it("boots from local dist/pyodide and pandas (imported by the baked file) works offline", async () => {
    const external: string[] = [];
    const realFetch = globalThis.fetch;
    globalThis.fetch = (async (url: any, o: any) => {
      const u = String(url);
      if (/^https?:\/\//.test(u) && /jsdelivr|pypi|pythonhosted|plot\.ly/.test(u)) {
        external.push(u); throw new Error("BLOCKED " + u);
      }
      return realFetch(url, o);
    }) as typeof fetch;
    try {
      const py = await loadPyodide({ indexURL: path.resolve("dist/pyodide") + path.sep });
      await py.loadPackage(["pandas"]); // the closure the baked file's import drove
      await py.runPythonAsync("import pandas as pd; pd.DataFrame({'a':[1]}).shape");
      expect(external).toEqual([]);
    } finally { globalThis.fetch = realFetch; }
  }, 300000);
});
