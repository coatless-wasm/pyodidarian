import { describe, it, expect } from "vitest";
import { bake } from "../../src/offline/deploy/bake";
import { mkdtempSync, existsSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

const cfg = (o: any) => ({ requirements: [], sources: [], scanFiles: [], full: false,
  files: [], exclude: [], autorun: [], allowUrlOverride: false, mountPoint: "/home/pyodide", unknownKeys: [], ...o });

describe("bake", () => {
  it("small text -> data: URL; large/binary -> dist/files asset; roles resolved", () => {
    const dist = mkdtempSync(path.join(tmpdir(), "dist-"));
    const resolved = [
      { name: "playground.py", bytes: Buffer.from("import pandas") },
      { name: "big.csv", bytes: Buffer.alloc(200_000, 65) }, // large -> asset
      { name: "d.bin", bytes: Buffer.from([0, 255, 128]) },  // binary -> asset
    ];
    const r = bake(resolved, cfg({ entry: "playground.py", autorun: ["playground.py"] }), dist);
    const py = r.files.find((f) => f.name === "playground.py")!;
    expect(py["fetch-path"].startsWith("data:")).toBe(true);
    expect(py["vfs-path"]).toBe("/home/pyodide/playground.py");
    expect(py["is-entry"]).toBe(true);
    const csv = r.files.find((f) => f.name === "big.csv")!;
    expect(csv["fetch-path"]).toBe("files/big.csv");
    expect(existsSync(path.join(dist, "files", "big.csv"))).toBe(true);
    // binary asset round-trips exact bytes:
    expect([...readFileSync(path.join(dist, "files", "d.bin"))]).toEqual([0, 255, 128]);
    // autorun resolved to vfs-path; sourcePyPaths lists .py:
    expect(r.autoRun).toEqual(["/home/pyodide/playground.py"]);
    expect(r.sourcePyPaths.some((p) => p.endsWith("playground.py"))).toBe(true);
  });
  it("throws when entry/autorun names no resolved file", () => {
    const dist = mkdtempSync(path.join(tmpdir(), "dist-"));
    expect(() => bake([{ name: "a.py", bytes: Buffer.from("x") }], cfg({ entry: "missing.py" }), dist))
      .toThrow(/missing\.py/);
  });
  it("bakes cleanly with zero resolved files (bare REPL)", () => {
    const dist = mkdtempSync(path.join(tmpdir(), "dist-"));
    const r = bake([], cfg({}), dist);
    expect(r.files).toEqual([]);
    expect(r.autoRun).toEqual([]);
    expect(r.sourcePyPaths).toEqual([]);
  });
});
