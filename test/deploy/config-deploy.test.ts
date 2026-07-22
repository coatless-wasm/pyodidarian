import { describe, it, expect } from "vitest";
import { parseDeployConfig } from "../../src/offline/config";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

describe("parseDeployConfig", () => {
  it("reads pyodide-deploy.json deploy fields + defaults", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "dep-"));
    writeFileSync(path.join(dir, "pyodide-deploy.json"), JSON.stringify({
      files: ["playground.py", "*.py"], exclude: ["test_*.py"],
      entry: "playground.py", autorun: ["playground.py"], allowUrlOverride: true,
      mountPoint: "/home/pyodide", requirements: ["pandas"],
    }));
    const cfg = parseDeployConfig(["--deploy"], dir);
    expect(cfg.files).toEqual(["playground.py", "*.py"]);
    expect(cfg.exclude).toEqual(["test_*.py"]);
    expect(cfg.entry).toBe("playground.py");
    expect(cfg.autorun).toEqual(["playground.py"]);
    expect(cfg.allowUrlOverride).toBe(true);
    expect(cfg.mountPoint).toBe("/home/pyodide");
    expect(cfg.requirements).toEqual(["pandas"]); // offline field still parsed
  });
  it("falls back to pyodide-offline.json and applies deploy defaults", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "dep-"));
    writeFileSync(path.join(dir, "pyodide-offline.json"), JSON.stringify({ requirements: ["numpy"] }));
    const cfg = parseDeployConfig(["--offline"], dir);
    expect(cfg.requirements).toEqual(["numpy"]);
    expect(cfg.files).toEqual([]);
    expect(cfg.allowUrlOverride).toBe(false); // default fixed
    expect(cfg.mountPoint).toBe("/home/pyodide"); // default
  });
});
