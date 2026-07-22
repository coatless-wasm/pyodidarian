import { describe, it, expect } from "vitest";
import { shouldDeploy } from "../../build";

describe("build deploy flag", () => {
  it("detects --deploy", () => {
    expect(shouldDeploy(["node", "build.ts", "--deploy"])).toBe(true);
    expect(shouldDeploy(["node", "build.ts", "--offline"])).toBe(false);
  });
});
