// test/deploy/resolve-files.test.ts
import { describe, it, expect } from "vitest";
import { resolveDeployFiles } from "../../src/offline/deploy/resolve-files";
import type { DeployConfig } from "../../src/offline/config";
import { mkdtempSync, writeFileSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

const base = (): DeployConfig => ({ requirements: [], sources: [], scanFiles: [], full: false,
  files: [], exclude: [], autorun: [], allowUrlOverride: false, mountPoint: "/home/pyodide", unknownKeys: [] });

describe("resolveDeployFiles", () => {
  it("resolves exact paths + globs minus exclude, reading bytes", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "rf-"));
    writeFileSync(path.join(dir, "playground.py"), "import pandas");
    writeFileSync(path.join(dir, "widgets.py"), "x=1");
    writeFileSync(path.join(dir, "test_skip.py"), "y=1");
    const out = resolveDeployFiles({ ...base(), files: ["*.py"], exclude: ["test_*.py"] }, dir);
    const names = out.map((f) => f.name).sort();
    expect(names).toEqual(["playground.py", "widgets.py"]);
    expect(out.find((f) => f.name === "playground.py")!.bytes.toString()).toBe("import pandas");
  });
  // files.include takes a directory the way webrarian's does. Before this, a directory match
  // reached readFileSync and the build died with a bare "EISDIR".
  it("expands a directory to the files under it, recursively", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "rf-"));
    writeFileSync(path.join(dir, "app.py"), "x=1");
    mkdirSync(path.join(dir, "data", "raw"), { recursive: true });
    writeFileSync(path.join(dir, "data", "cars.csv"), "mpg\n21");
    writeFileSync(path.join(dir, "data", "raw", "notes.txt"), "hi");
    const out = resolveDeployFiles({ ...base(), files: ["app.py", "data/"] }, dir);
    expect(out.map((f) => f.name).sort()).toEqual(["app.py", "data/cars.csv", "data/raw/notes.txt"]);
    expect(out.find((f) => f.name === "data/cars.csv")!.bytes.toString()).toBe("mpg\n21");
  });

  it("applies exclude to files reached through a directory", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "rf-"));
    mkdirSync(path.join(dir, "data"));
    writeFileSync(path.join(dir, "data", "keep.csv"), "a");
    writeFileSync(path.join(dir, "data", "drop.tmp"), "b");
    const out = resolveDeployFiles({ ...base(), files: ["data/"], exclude: ["data/*.tmp"] }, dir);
    expect(out.map((f) => f.name)).toEqual(["data/keep.csv"]);
  });

  it("imports a shinylive app.json (text + base64 binary)", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "rf-"));
    writeFileSync(path.join(dir, "app.json"), JSON.stringify([
      { name: "app.py", content: "print(1)", type: "text" },
      { name: "d.bin", content: Buffer.from([0, 255, 128]).toString("base64"), type: "binary" },
    ]));
    const out = resolveDeployFiles({ ...base(), app: "app.json" }, dir);
    expect(out.find((f) => f.name === "app.py")!.bytes.toString()).toBe("print(1)");
    expect([...out.find((f) => f.name === "d.bin")!.bytes]).toEqual([0, 255, 128]);
  });
  it("errors when files and app are both set", () => {
    expect(() => resolveDeployFiles({ ...base(), files: ["a.py"], app: "app.json" }, "/tmp"))
      .toThrow(/both/i);
  });
  it("rejects a path-traversal name from an app.json entry", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "rf-"));
    writeFileSync(path.join(dir, "app.json"), JSON.stringify([
      { name: "../../evil.py", content: "x=1", type: "text" },
    ]));
    expect(() => resolveDeployFiles({ ...base(), app: "app.json" }, dir))
      .toThrow(/escapes the mount point/);
  });
  it("rejects a path-traversal exact-path files entry", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "rf-"));
    expect(() => resolveDeployFiles({ ...base(), files: ["../outside.py"] }, dir))
      .toThrow(/escapes the mount point/);
  });
  it("resolves to an empty list when neither `files` nor `app` is specified (bare REPL)", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "rf-"));
    expect(resolveDeployFiles({ ...base(), files: [] }, dir)).toEqual([]);
  });
  it("still throws the existing error when `app` is set but its target cannot be resolved", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "rf-"));
    expect(() => resolveDeployFiles({ ...base(), app: "missing.json" }, dir))
      .toThrow(/ENOENT|no such file/);
  });
  it("keeps the matched-nothing message when `files` is non-empty but everything is excluded", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "rf-"));
    writeFileSync(path.join(dir, "test_skip.py"), "y=1");
    expect(() => resolveDeployFiles({ ...base(), files: ["*.py"], exclude: ["*.py"] }, dir))
      .toThrow(/no files matched/);
  });
});
