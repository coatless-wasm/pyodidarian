import { describe, it, expect } from "vitest";
import { readSourceLock, buildImportMap, normalizeName } from "../../src/offline/lock-types";

describe("lock-types", () => {
  it("reads the source lock with info + 300+ packages", () => {
    const lock = readSourceLock();
    expect(lock.info.abi_version).toBe("2026_0");
    expect(Object.keys(lock.packages).length).toBeGreaterThan(300);
    expect(lock.packages["numpy"].file_name).toMatch(/^numpy-.*\.whl$/);
  });
  it("builds an import->package map from imports[]", () => {
    const map = buildImportMap(readSourceLock());
    expect(map.get("numpy")).toBe("numpy");
    // beautifulsoup4 provides the `bs4` import name:
    expect(map.get("bs4")).toBe("beautifulsoup4");
  });
  it("normalizes names per PEP 503", () => {
    expect(normalizeName("Foo.Bar_baz")).toBe("foo-bar-baz");
  });
});
