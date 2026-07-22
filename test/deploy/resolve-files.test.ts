// test/deploy/resolve-files.test.ts
import { describe, it, expect } from "vitest";
import { resolveDeployFiles } from "../../src/offline/deploy/resolve-files";
import { mkdtempSync, writeFileSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

const base = () => ({ requirements: [], sources: [], scanFiles: [], full: false,
  files: [], exclude: [], autorun: [], allowUrlOverride: false, mountPoint: "/home/pyodide" });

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
});
