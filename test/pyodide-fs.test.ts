import { describe, it, expect, beforeAll } from "vitest";
import { loadPyodide } from "pyodide";
import { makePyodideFs } from "../src/engine/pyodide-fs";
import { nodeDefaultIndexURL } from "../src/engine/load-pyodide";
import type { EngineFS } from "viewer-core";

describe("pyodide EngineFS", () => {
  let fs: EngineFS;
  beforeAll(async () => {
    const indexURL = await nodeDefaultIndexURL();
    const py = await loadPyodide(indexURL ? { indexURL } : undefined);
    fs = makePyodideFs(py);
  });

  it("write/read round-trips", async () => {
    await fs.writeFile("/tmp/a", new Uint8Array([1, 2, 3]));
    expect(Array.from(await fs.readFile("/tmp/a"))).toEqual([1, 2, 3]);
  });
  it("stat returns null for a missing path (never throws)", async () => {
    expect(await fs.stat("/tmp/nope")).toBeNull();
  });
  it("mkdirp is recursive and stat reports directories", async () => {
    await fs.mkdirp("/tmp/x/y/z");
    expect((await fs.stat("/tmp/x/y/z"))?.isDir).toBe(true);
  });
  it("readdir omits . and ..", async () => {
    await fs.writeFile("/tmp/d/f", new Uint8Array([0]));
    const entries = await fs.readdir("/tmp/d");
    expect(entries).toContain("f");
    expect(entries).not.toContain(".");
    expect(entries).not.toContain("..");
  });
  it("exists reflects presence; rm removes", async () => {
    await fs.writeFile("/tmp/r", new Uint8Array([0]));
    expect(await fs.exists("/tmp/r")).toBe(true);
    await fs.rm("/tmp/r");
    expect(await fs.exists("/tmp/r")).toBe(false);
  });
  it("cwd() returns a non-empty absolute path string", async () => {
    const dir = await fs.cwd!();
    expect(typeof dir).toBe("string");
    expect(dir.length).toBeGreaterThan(0);
    expect(dir.startsWith("/")).toBe(true);
  });
});
