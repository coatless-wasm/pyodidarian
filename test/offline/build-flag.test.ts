import { describe, it, expect, vi } from "vitest";
import { shouldVendorOffline, offlineBase } from "../../build";

describe("build offline flag", () => {
  it("detects --offline and exposes the local base", () => {
    expect(shouldVendorOffline(["node", "build.ts", "--offline"])).toBe(true);
    expect(shouldVendorOffline(["node", "build.ts"])).toBe(false);
    expect(offlineBase()).toBe("./pyodide/");
  });
});
