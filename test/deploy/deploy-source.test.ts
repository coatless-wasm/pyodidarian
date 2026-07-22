import { describe, it, expect } from "vitest";
import { chooseSource } from "../../src/deploy-source";

const dep = (allowUrlOverride: boolean) => ({ files: [], autoRun: [], allowUrlOverride });

describe("chooseSource", () => {
  it("no deploy config -> always url", () => {
    expect(chooseSource(true, undefined)).toBe("url");
    expect(chooseSource(false, undefined)).toBe("url");
  });
  it("deploy + allowUrlOverride=false -> baked, url ignored entirely", () => {
    expect(chooseSource(true, dep(false))).toBe("baked");
    expect(chooseSource(false, dep(false))).toBe("baked");
  });
  it("deploy + allowUrlOverride=true -> url only when there IS decodable code", () => {
    expect(chooseSource(true, dep(true))).toBe("url");   // decodable #code=
    expect(chooseSource(false, dep(true))).toBe("baked"); // no/undecodable code -> baked
  });
});
