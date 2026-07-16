import { describe, it, expect } from "vitest";
import { SCHEMA_VERSION, runEngineConformance } from "viewer-core";

describe("toolchain", () => {
  it("can import viewer-core", () => {
    expect(SCHEMA_VERSION).toBe(2);
    expect(typeof runEngineConformance).toBe("function");
  });
});
