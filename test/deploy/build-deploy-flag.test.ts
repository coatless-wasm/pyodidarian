import { describe, it, expect } from "vitest";
import { shouldDeploy, assertAppOfflineCoverage } from "../../build";
import type { DeployConfig } from "../../src/offline/config";

describe("build deploy flag", () => {
  it("detects --deploy", () => {
    expect(shouldDeploy(["node", "build.ts", "--deploy"])).toBe(true);
    expect(shouldDeploy(["node", "build.ts", "--offline"])).toBe(false);
  });
});

const cfg = (o: Partial<DeployConfig>): DeployConfig => ({
  requirements: [], sources: [], scanFiles: [], full: false,
  files: [], exclude: [], autorun: [], allowUrlOverride: false, mountPoint: "/home/pyodide",
  unknownKeys: [],
  ...o,
});

describe("assertAppOfflineCoverage", () => {
  it("throws for an app.json source + --offline with no requirements", () => {
    expect(() => assertAppOfflineCoverage(cfg({ app: "a.json", requirements: [] }), true))
      .toThrow(/app\.json source/);
  });
  it("does not throw when requirements are declared", () => {
    expect(() => assertAppOfflineCoverage(cfg({ app: "a.json", requirements: ["numpy"] }), true))
      .not.toThrow();
  });
  it("does not throw when offline is off", () => {
    expect(() => assertAppOfflineCoverage(cfg({ app: "a.json", requirements: [] }), false))
      .not.toThrow();
  });
  it("does not throw for a glob (non-app.json) source", () => {
    expect(() => assertAppOfflineCoverage(cfg({ app: undefined, files: ["x.py"], requirements: [] }), true))
      .not.toThrow();
  });
});
