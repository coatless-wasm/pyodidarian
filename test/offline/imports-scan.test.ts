import { describe, it, expect } from "vitest";
import { scanImports } from "../../src/offline/imports-scan";
import { readSourceLock } from "../../src/offline/lock-types";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

describe("scanImports", () => {
  it("maps imports in .py files to lock package names, ignoring unknowns/stdlib", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "scan-"));
    const f = path.join(dir, "a.py");
    writeFileSync(f, "import os\nimport numpy as np\nfrom bs4 import BeautifulSoup\nimport nonesuch_xyz\n");
    const pkgs = scanImports([f], readSourceLock());
    expect(pkgs).toContain("numpy");
    expect(pkgs).toContain("beautifulsoup4"); // bs4 -> beautifulsoup4
    expect(pkgs).not.toContain("os");         // stdlib, not in lock
    expect(pkgs).not.toContain("nonesuch_xyz"); // unknown, ignored
  });
  it("returns an empty list without crashing when there are no files to scan (bare REPL)", () => {
    expect(scanImports([], readSourceLock())).toEqual([]);
  });
});
