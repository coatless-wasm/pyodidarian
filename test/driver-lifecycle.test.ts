import { describe, it, expect, beforeAll, afterAll } from "vitest";
import { loadPyodide } from "pyodide";
import { PyodideEngineDriver } from "../src/engine/pyodide-driver";
import type { BootOptions } from "viewer-core";

const NOOP_BOOT: BootOptions = {
  config: { schemaVersion: 2, engine: "pyodide", engineVersion: "0", projectName: "t", panels: {} },
  terminal: { write() {}, clear() {}, onInput: () => () => {} },
  plot: { push() {}, clear() {} },
  onStatus() {},
};

describe("PyodideEngineDriver lifecycle", () => {
  let d: PyodideEngineDriver;
  beforeAll(async () => { d = new PyodideEngineDriver({ loadPyodide }); await d.boot(NOOP_BOOT); });
  afterAll(async () => { await d.dispose(); });

  it("reports id and a real version after boot", () => {
    expect(d.id).toBe("pyodide");
    expect(d.version).toMatch(/^\d+\./);
  });
  it("interruptSupported is a boolean and interrupt() is a safe no-op in Node", () => {
    expect(typeof d.interruptSupported).toBe("boolean");
    expect(() => d.interrupt()).not.toThrow();
  });
  it("reset() does not throw", async () => { await expect(d.reset()).resolves.not.toThrow(); });
});
