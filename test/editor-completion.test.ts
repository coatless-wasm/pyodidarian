import { describe, it, expect, beforeAll } from "vitest";
import { loadPyodide } from "pyodide";
import { PyodideEngineDriver } from "../src/engine/pyodide-driver";
import type { BootOptions, Completion } from "viewer-core";

// Verifies the async completion path that App.tsx wires into the CodeMirror editor:
// App's `handleComplete` simply forwards to `driver.complete`, and Editor.tsx maps the
// resulting Completion[] into CodeMirror options. Here we exercise the driver end
// (against real Pyodide) with the same input the editor sends, then apply the exact
// mapping the editor uses to assert the produced options are well-formed.

const boot: BootOptions = {
  config: { schemaVersion: 2, engine: "pyodide", engineVersion: "0", projectName: "t", panels: {} },
  terminal: { write() {}, clear() {}, onInput: () => () => {} },
  plot: { push() {}, clear() {} },
  onStatus() {},
};

// Mirrors the transform in src/components/Editor.tsx's completion source.
function toEditorOptions(completions: Completion[]) {
  return completions.map((c) => ({
    label: c.label,
    apply: c.insertText,
    detail: c.detail,
    type: c.kind,
  }));
}

describe("editor completion wiring", () => {
  let d: PyodideEngineDriver;
  beforeAll(async () => {
    d = new PyodideEngineDriver({ loadPyodide });
    await d.boot(boot);
  });

  it("driver.complete surfaces os.path-family names for a partial attribute", async () => {
    // Same code + offset the CodeMirror editor would send with the cursor after `os.pa`.
    const completions = await d.complete({ code: "import os\nos.pa", offset: 15 });
    expect(completions.length).toBeGreaterThan(0);
    // Completer returns fully-qualified labels (e.g. `os.path`); the segment after the
    // final dot is the thing the user is typing and must start with "pa".
    const lastSegment = (label: string) => label.split(".").pop() ?? label;
    expect(completions.some((c) => lastSegment(c.label).startsWith("pa"))).toBe(true);
    expect(completions.some((c) => c.label === "os.path")).toBe(true);
  });

  it("editor mapping produces well-formed CodeMirror options", async () => {
    const completions = await d.complete({ code: "import os\nos.pa", offset: 15 });
    const options = toEditorOptions(completions);
    // Every option carries a non-empty label (what CodeMirror renders / applies).
    expect(options.every((o) => typeof o.label === "string" && o.label.length > 0)).toBe(true);
    // The driver currently emits label-only completions, so apply/detail/type are
    // undefined -> CodeMirror falls back to inserting the label. Assert that shape.
    expect(options.every((o) => o.apply === undefined)).toBe(true);
  });
});
