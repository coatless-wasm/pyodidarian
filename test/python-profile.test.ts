import { describe, it, expect } from "vitest";
import { pythonProfile } from "../src/python-profile";

describe("pythonProfile", () => {
  it("declares the Python engine seam values", () => {
    expect(pythonProfile.scriptsDir).toBe("/home/pyodide");
    expect(pythonProfile.defaultFileName).toBe("untitled.py");
    expect(pythonProfile.fileExtension).toBe(".py");
    expect(pythonProfile.engineLabel).toBe("Python");
    expect(pythonProfile.showModulesTab).toBe(true);
  });

  it("carries a CodeMirror language Extension", () => {
    // python() returns an Extension (an object or array); never null/undefined.
    expect(pythonProfile.language).toBeTruthy();
  });

  it("carries the ready banner lines and an onAfterBoot hook", () => {
    expect(pythonProfile.readyBanner).toEqual([
      "Pyodide REPL ready.",
      "Type Python code and press Enter.",
    ]);
    expect(typeof pythonProfile.onAfterBoot).toBe("function");
  });
});
