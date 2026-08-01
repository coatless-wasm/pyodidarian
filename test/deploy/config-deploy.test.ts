import { describe, it, expect } from "vitest";
import { parseDeployConfig, parseOfflineConfig, configuredOutputDir, CONFIG_NAME } from "../../src/offline/config";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

/** Write `_pyodidarian.yml` into a fresh directory and return the directory. */
function project(yml: string): string {
  const dir = mkdtempSync(path.join(tmpdir(), "dep-"));
  writeFileSync(path.join(dir, CONFIG_NAME), yml);
  return dir;
}

describe("parseDeployConfig", () => {
  it("reads every section", () => {
    const dir = project(`
project:
  name: fuel-economy
packages:
  requirements: [pandas]
  scan-files: [app.py]
files:
  include: ["playground.py", "*.py"]
  exclude: ["test_*.py"]
  entry: playground.py
  mount-point: /home/pyodide
repl:
  auto-run: [playground.py]
  allow-url-override: true
  app: dash
build:
  output-dir: _site
  service-worker: true
`);
    const cfg = parseDeployConfig(["--deploy"], dir);
    expect(cfg.projectName).toBe("fuel-economy");
    expect(cfg.requirements).toEqual(["pandas"]);
    expect(cfg.scanFiles).toEqual(["app.py"]);
    expect(cfg.files).toEqual(["playground.py", "*.py"]);
    expect(cfg.exclude).toEqual(["test_*.py"]);
    expect(cfg.entry).toBe("playground.py");
    expect(cfg.mountPoint).toBe("/home/pyodide");
    expect(cfg.autorun).toEqual(["playground.py"]);
    expect(cfg.allowUrlOverride).toBe(true);
    expect(cfg.app).toBe("dash");
    expect(cfg.outputDir).toBe("_site");
    expect(cfg.serviceWorker).toBe(true);
    expect(cfg.unknownKeys).toEqual([]);
  });

  it("applies defaults when there is no config file at all", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "dep-"));
    const cfg = parseDeployConfig(["--deploy"], dir);
    expect(cfg.files).toEqual([]);
    expect(cfg.allowUrlOverride).toBe(false);
    expect(cfg.mountPoint).toBe("/home/pyodide");
    expect(cfg.outputDir).toBeUndefined();
    expect(cfg.sources.length).toBeGreaterThan(0); // defaultSources()
  });

  it("an empty file parses to defaults instead of throwing", () => {
    const cfg = parseDeployConfig(["--deploy"], project(""));
    expect(cfg.files).toEqual([]);
    expect(cfg.mountPoint).toBe("/home/pyodide");
  });

  it("a document that is not a mapping parses to defaults", () => {
    expect(parseDeployConfig(["--deploy"], project("- a\n- b\n")).files).toEqual([]);
    expect(parseDeployConfig(["--deploy"], project("just a string\n")).files).toEqual([]);
  });

  it("reports malformed YAML with the file path", () => {
    expect(() => parseDeployConfig(["--deploy"], project("files:\n  include: [a\n")))
      .toThrow(/_pyodidarian\.yml/);
  });

  it("parses repl.panels, dropping non-boolean values", () => {
    const cfg = parseDeployConfig(["--deploy"], project("repl:\n  panels:\n    files: false\n    bogus: x\n"));
    expect(cfg.panels).toEqual({ files: false });
  });

  it("repl.panels is undefined when absent, or not a mapping", () => {
    expect(parseDeployConfig(["--deploy"], project("repl: {}\n")).panels).toBeUndefined();
    expect(parseDeployConfig(["--deploy"], project("repl:\n  panels: []\n")).panels).toBeUndefined();
  });

  it("--full and --service-worker turn on from either side", () => {
    const bare = project("");
    expect(parseDeployConfig(["--full", "--service-worker"], bare).full).toBe(true);
    expect(parseDeployConfig(["--full", "--service-worker"], bare).serviceWorker).toBe(true);
    const viaFile = project("packages:\n  full: true\nbuild:\n  service-worker: true\n");
    expect(parseDeployConfig([], viaFile).full).toBe(true);
    expect(parseDeployConfig([], viaFile).serviceWorker).toBe(true);
  });

  it("a non-boolean is never read as on", () => {
    const dir = project("build:\n  service-worker: yes-please\npackages:\n  full: 1\n");
    expect(parseDeployConfig([], dir).serviceWorker).toBe(false);
    expect(parseDeployConfig([], dir).full).toBe(false);
  });
});

// A misspelled key used to be silent, shipping a site whose REPL never ran the entry file.
describe("unknown keys", () => {
  it("reports keys nothing reads, qualified by section", () => {
    const cfg = parseDeployConfig(["--deploy"], project(`
files:
  include: [app.py]
  mountpoint: /home/pyodide
repl:
  auto-run-files: [app.py]
nonsense:
  a: 1
`));
    expect(cfg.unknownKeys).toEqual(["files.mountpoint", "repl.auto-run-files", "nonsense"]);
  });

  // The nested layout makes this catchable: mount-point is real, but not under repl.
  it("flags a real key placed in the wrong section", () => {
    const cfg = parseDeployConfig(["--deploy"], project("repl:\n  mount-point: /home/pyodide\n"));
    expect(cfg.unknownKeys).toEqual(["repl.mount-point"]);
    expect(cfg.mountPoint).toBe("/home/pyodide"); // the default, not the misplaced value
  });

  it("says nothing about a config that only uses known keys", () => {
    expect(parseDeployConfig(["--deploy"], project("files:\n  include: [a.py]\n")).unknownKeys).toEqual([]);
  });
});

describe("parseOfflineConfig", () => {
  it("reads the offline fields from the same file", () => {
    const cfg = parseOfflineConfig([], project(`
packages:
  requirements: [numpy]
  scan-files: [app.py]
pyodide:
  sources: ["https://example.test/simple/"]
`));
    expect(cfg.requirements).toEqual(["numpy"]);
    expect(cfg.scanFiles).toEqual(["app.py"]);
    expect(cfg.sources).toEqual(["https://example.test/simple/"]);
  });

  it("falls back to the default sources when none are given", () => {
    expect(parseOfflineConfig([], project("")).sources.length).toBeGreaterThan(0);
  });

  it("reads requirements from a referenced requirements file", () => {
    const dir = project("packages:\n  requirements: reqs.txt\n");
    writeFileSync(path.join(dir, "reqs.txt"), "# a comment\nnumpy\n\nmatplotlib\n");
    expect(parseOfflineConfig([], dir).requirements).toEqual(["numpy", "matplotlib"]);
  });
});

describe("configuredOutputDir", () => {
  it("returns build.output-dir when set", () => {
    expect(configuredOutputDir(project("build:\n  output-dir: _site\n"))).toBe("_site");
  });
  it("is undefined with no file, no section, or a non-string value", () => {
    expect(configuredOutputDir(mkdtempSync(path.join(tmpdir(), "dep-")))).toBeUndefined();
    expect(configuredOutputDir(project("build: {}\n"))).toBeUndefined();
    expect(configuredOutputDir(project("build:\n  output-dir: [a]\n"))).toBeUndefined();
  });
});
