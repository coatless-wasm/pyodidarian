import { describe, it, expect, beforeAll } from "vitest";
import { loadPyodide } from "pyodide";
import { PyodideEngineDriver } from "../src/engine/pyodide-driver";
import type { BootOptions, OutputRecord } from "viewer-core";

// Rich-output introspection: evalConsole classifies the trailing expression's value and
// emits table / html / widget records instead of a plain value record. Verified against
// real Pyodide 314 with pandas + plotly installed.
describe("rich-output result introspection", () => {
  let d: PyodideEngineDriver;
  beforeAll(async () => {
    d = new PyodideEngineDriver({ loadPyodide });
    await d.boot({
      config: { schemaVersion: 2, engine: "pyodide", engineVersion: "0", projectName: "t", panels: {} },
      terminal: { write() {}, clear() {}, onInput: () => () => {} },
      plot: { push() {}, clear() {} },
      onStatus() {},
    } as BootOptions);
    await d.installPackages(["pandas", "plotly"]);
  }, 90000);

  const findTable = (recs: OutputRecord[]) =>
    recs.find((r) => r.kind === "table") as Extract<OutputRecord, { kind: "table" }> | undefined;
  const findHtml = (recs: OutputRecord[]) =>
    recs.find((r) => r.kind === "html") as Extract<OutputRecord, { kind: "html" }> | undefined;

  it("emits a table record for a pandas DataFrame (and no value record)", async () => {
    const r = await d.evalConsole("import pandas as pd\npd.DataFrame({'a':[1,2],'b':['x','y']})");
    expect(r.isError).toBe(false);
    const table = findTable(r.records);
    expect(table).toBeDefined();
    expect(table!.table.columns).toEqual(["a", "b"]);
    expect(table!.table.rows).toEqual([[1, "x"], [2, "y"]]);
    expect(table!.table.nrow).toBe(2);
    expect(table!.table.truncated).toBe(false);
    // The table record REPLACES the plain value record.
    expect(r.records.some((x) => x.kind === "value")).toBe(false);
  });

  it("caps table rows at 50 and flags truncation for a 100-row DataFrame", async () => {
    const r = await d.evalConsole("import pandas as pd\npd.DataFrame({'a': list(range(100))})");
    expect(r.isError).toBe(false);
    const table = findTable(r.records);
    expect(table).toBeDefined();
    expect(table!.table.rows.length).toBe(50);
    expect(table!.table.nrow).toBe(100);
    expect(table!.table.truncated).toBe(true);
  });

  it("emits a plotly widget html record for a plotly figure", async () => {
    const r = await d.evalConsole("import plotly.graph_objects as go\ngo.Figure(go.Scatter(y=[1,2,3]))");
    expect(r.isError).toBe(false);
    const html = findHtml(r.records);
    expect(html).toBeDefined();
    expect(html!.widget).toBe("plotly");
    expect(html!.html).toContain("Plotly");
  });

  it("emits a generic html record (no widget) for a custom _repr_html_", async () => {
    const r = await d.evalConsole(
      "class _Rich:\n    def _repr_html_(self):\n        return '<b>hi</b>'\n_Rich()",
    );
    expect(r.isError).toBe(false);
    const html = findHtml(r.records);
    expect(html).toBeDefined();
    expect(html!.widget).toBeUndefined();
    expect(html!.html).toContain("<b>hi</b>");
  });
});
