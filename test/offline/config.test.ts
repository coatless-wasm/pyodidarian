import { describe, it, expect } from "vitest";
import { parseOfflineConfig, defaultSources } from "../../src/offline/config";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

describe("offline config", () => {
  it("defaults to [cdn, pypi] sources", () => {
    expect(defaultSources("314.0.2")).toEqual([
      "https://cdn.jsdelivr.net/pyodide/v314.0.2/full/",
      "https://pypi.org/simple/",
    ]);
  });
  it("reads requirements + sources from pyodide-offline.json and --full from argv", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "off-"));
    writeFileSync(path.join(dir, "pyodide-offline.json"), JSON.stringify({
      requirements: ["pandas", "plotly"], sources: ["https://corp/pyodide/"], scanFiles: ["a.py"],
    }));
    const cfg = parseOfflineConfig(["--offline", "--full"], dir);
    expect(cfg.requirements).toEqual(["pandas", "plotly"]);
    expect(cfg.sources[0]).toBe("https://corp/pyodide/");
    expect(cfg.scanFiles).toEqual(["a.py"]);
    expect(cfg.full).toBe(true);
  });
  it("tolerates a missing config file (requirements empty, default sources)", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "off-"));
    const cfg = parseOfflineConfig(["--offline"], dir);
    expect(cfg.requirements).toEqual([]);
    expect(cfg.sources.length).toBe(2);
    expect(cfg.full).toBe(false);
  });
  it("throws an error with file path when config JSON is malformed", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "off-"));
    writeFileSync(path.join(dir, "pyodide-offline.json"), "{invalid json");
    expect(() => parseOfflineConfig([], dir)).toThrow(/Invalid.*pyodide-offline\.json/);
  });
  it("filters non-string entries from sources array", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "off-"));
    writeFileSync(path.join(dir, "pyodide-offline.json"), JSON.stringify({
      sources: ["https://valid.org/", { url: "https://invalid.org/" }, null, 123],
    }));
    const cfg = parseOfflineConfig([], dir);
    expect(cfg.sources).toEqual(["https://valid.org/"]);
  });
  it("filters non-string entries from scanFiles array", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "off-"));
    writeFileSync(path.join(dir, "pyodide-offline.json"), JSON.stringify({
      scanFiles: ["file.py", { name: "invalid" }, null, 42],
    }));
    const cfg = parseOfflineConfig([], dir);
    expect(cfg.scanFiles).toEqual(["file.py"]);
  });
  it("filters non-string entries from requirements array", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "off-"));
    writeFileSync(path.join(dir, "pyodide-offline.json"), JSON.stringify({
      requirements: ["pandas", { url: "x" }, null, 42],
    }));
    const cfg = parseOfflineConfig([], dir);
    expect(cfg.requirements).toEqual(["pandas"]);
  });
  it("a JSON `null` config parses to defaults instead of throwing", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "off-"));
    writeFileSync(path.join(dir, "pyodide-offline.json"), "null");
    const cfg = parseOfflineConfig([], dir);
    expect(cfg.requirements).toEqual([]);
    expect(cfg.sources.length).toBe(2);
    expect(cfg.scanFiles).toEqual([]);
  });
});
