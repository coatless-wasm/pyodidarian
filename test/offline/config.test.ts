import { describe, it, expect } from "vitest";
import { parseOfflineConfig, defaultSources, CONFIG_NAME } from "../../src/offline/config";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

/** Write `_pyodidarian.yml` into a fresh directory and return the directory. */
function project(yml: string): string {
  const dir = mkdtempSync(path.join(tmpdir(), "off-"));
  writeFileSync(path.join(dir, CONFIG_NAME), yml);
  return dir;
}

describe("offline config", () => {
  it("defaults to [cdn, pypi] sources", () => {
    expect(defaultSources("314.0.2")).toEqual([
      "https://cdn.jsdelivr.net/pyodide/v314.0.2/full/",
      "https://pypi.org/simple/",
    ]);
  });
  it("reads packages + pyodide.sources from the config and --full from argv", () => {
    const cfg = parseOfflineConfig(["--offline", "--full"], project(`
packages:
  requirements: [pandas, plotly]
  scan-files: [a.py]
pyodide:
  sources: ["https://corp/pyodide/"]
`));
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
  it("throws an error naming the file when the YAML is malformed", () => {
    expect(() => parseOfflineConfig([], project("packages:\n  requirements: [a\n")))
      .toThrow(/Invalid.*_pyodidarian\.yml/);
  });
  it("filters non-string entries from sources", () => {
    const cfg = parseOfflineConfig([], project(`
pyodide:
  sources: ["https://valid.org/", { url: "https://invalid.org/" }, null, 123]
`));
    expect(cfg.sources).toEqual(["https://valid.org/"]);
  });
  it("filters non-string entries from scan-files", () => {
    const cfg = parseOfflineConfig([], project(`
packages:
  scan-files: ["file.py", { name: invalid }, null, 42]
`));
    expect(cfg.scanFiles).toEqual(["file.py"]);
  });
  it("filters non-string entries from requirements", () => {
    const cfg = parseOfflineConfig([], project(`
packages:
  requirements: [pandas, { url: x }, null, 42]
`));
    expect(cfg.requirements).toEqual(["pandas"]);
  });
  it("an empty file parses to defaults instead of throwing", () => {
    const cfg = parseOfflineConfig([], project(""));
    expect(cfg.requirements).toEqual([]);
    expect(cfg.sources.length).toBe(2);
    expect(cfg.scanFiles).toEqual([]);
  });
});
