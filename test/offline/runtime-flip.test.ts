import { describe, it, expect, vi } from "vitest";
import { makeEvaluator } from "../../src/engine/eval-console";

describe("runtime flip", () => {
  it("makeEvaluator interpolates a local plotly url (no undefined global)", () => {
    const runPython = vi.fn();
    const py: any = { runPython, globals: { get: () => () => {} } };
    makeEvaluator(py, { plotlyJsUrl: "./app/plotly.min.js" });
    const src = runPython.mock.calls[0][0] as string;
    expect(src).toContain('include_plotlyjs="./app/plotly.min.js"');
    expect(src).not.toContain("__OFFLINE__"); // no compile-time define leaks into the template
  });
  it("defaults to cdn when no plotly url given (unchanged behavior)", () => {
    const runPython = vi.fn();
    const py: any = { runPython, globals: { get: () => () => {} } };
    makeEvaluator(py);
    expect(runPython.mock.calls[0][0]).toContain('include_plotlyjs="cdn"');
  });
});
