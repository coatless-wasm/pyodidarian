import { describe, it, expect, vi } from "vitest";
import { runOfflineVendor } from "../../src/offline/vendor";
import { readSourceLock } from "../../src/offline/lock-types";
import { mkdtempSync, writeFileSync, existsSync, readFileSync, mkdirSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

vi.mock("../../src/offline/resolve", () => ({
  resolveClosure: async () => [{
    fileName: "numpy.whl", bytes: Buffer.from("W"), sha256: "a".repeat(64),
    entry: { name: "numpy", version: "1", file_name: "numpy.whl", package_type: "package",
      install_dir: "site", sha256: "a".repeat(64), imports: ["numpy"], depends: [] },
  }],
  VERSION: "314.0.2",
}));

const downloadWheel = vi.fn(async (fileName: string) => Buffer.from(`fake-${fileName}`));
vi.mock("../../src/offline/sources", () => ({
  downloadWheel: (...args: Parameters<typeof downloadWheel>) => downloadWheel(...args),
}));

describe("runOfflineVendor", () => {
  it("writes pyodide dir (core + wheel + lock) and injects the offline config into index.html", async () => {
    const dist = mkdtempSync(path.join(tmpdir(), "dist-"));
    mkdirSync(dist, { recursive: true });
    writeFileSync(path.join(dist, "index.html"), "<head></head><body></body>");
    await runOfflineVendor({
      cfg: { requirements: ["numpy"], sources: [], scanFiles: [], full: false },
      distDir: dist, loadPyodideFn: (async () => ({})) as any, base: "./pyodide/",
    });
    expect(existsSync(path.join(dist, "pyodide", "numpy.whl"))).toBe(true);
    expect(existsSync(path.join(dist, "pyodide", "pyodide-lock.json"))).toBe(true);
    expect(existsSync(path.join(dist, "pyodide", "pyodide.mjs"))).toBe(true); // core copied
    expect(readFileSync(path.join(dist, "index.html"), "utf8")).toContain("__VIEWER_OFFLINE__");
  }, 60000);

  it("--full downloads and writes a real wheel for every source-lock package (not empty placeholders)", async () => {
    downloadWheel.mockClear();
    const dist = mkdtempSync(path.join(tmpdir(), "dist-full-"));
    mkdirSync(dist, { recursive: true });
    writeFileSync(path.join(dist, "index.html"), "<head></head><body></body>");

    const sourceLock = readSourceLock();
    const numpyEntry = sourceLock.packages["numpy"];
    expect(numpyEntry).toBeDefined();

    await runOfflineVendor({
      cfg: { requirements: [], sources: ["https://example.invalid/"], scanFiles: [], full: true },
      distDir: dist, loadPyodideFn: (async () => ({})) as any, base: "./pyodide/",
    });

    // downloadWheel was invoked once per source-lock package (mocked, so this runs instantly).
    expect(downloadWheel).toHaveBeenCalledTimes(Object.keys(sourceLock.packages).length);
    expect(downloadWheel).toHaveBeenCalledWith(
      numpyEntry.file_name, numpyEntry.sha256, ["https://example.invalid/"], "314.0.2");

    // A known wheel file actually landed on disk with real (non-empty) bytes.
    const wheelPath = path.join(dist, "pyodide", numpyEntry.file_name);
    expect(existsSync(wheelPath)).toBe(true);
    expect(statSync(wheelPath).size).toBeGreaterThan(0);
    expect(readFileSync(wheelPath, "utf8")).toBe(`fake-${numpyEntry.file_name}`);

    // The extended lock references every vendored package.
    const lock = JSON.parse(readFileSync(path.join(dist, "pyodide", "pyodide-lock.json"), "utf8"));
    expect(Object.keys(lock.packages).length).toBe(Object.keys(sourceLock.packages).length);
  }, 60000);
});
