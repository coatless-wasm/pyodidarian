import { describe, it, expect, beforeAll } from "vitest";
import { loadPyodide } from "pyodide";
import { PyodideEngineDriver } from "../src/engine/pyodide-driver";
import type { BootOptions } from "viewer-core";

const boot: BootOptions = { config: { schemaVersion: 2, engine: "pyodide", engineVersion: "0", projectName: "t", panels: {} }, terminal: { write() {}, clear() {}, onInput: () => () => {} }, plot: { push() {}, clear() {} }, onStatus() {} };

// Exercises the data-frame + object-tree viewers the Environment panel drives (getDataFrame,
// getObjectTree, inspectEnvironment viewer hints), against real Pyodide + pandas + narwhals.
describe("data/object viewers", () => {
  let d: PyodideEngineDriver;
  beforeAll(async () => {
    d = new PyodideEngineDriver({ loadPyodide });
    await d.boot(boot);
    await d.installPackages(["pandas", "narwhals"]);
    await d.evalConsole("import pandas as pd; df = pd.DataFrame({'city':['NYC','LA','SF','CHI'],'pop':[8.4,3.9,0.87,2.7]})");
  }, 180000);

  it("getDataFrame returns a typed, paged page for a pandas frame", async () => {
    const page = await d.getDataFrame("df", { offset: 0, limit: 2 });
    expect(page).not.toBeNull();
    expect(page!.columns).toEqual([{ name: "city", type: "chr" }, { name: "pop", type: "dbl" }]);
    expect(page!.nrow).toBe(4);
    expect(page!.ncol).toBe(2);
    expect(page!.offset).toBe(0);
    expect(page!.rows.length).toBe(2); // capped by limit
    expect(page!.rows[0]).toEqual(["NYC", 8.4]);
  });

  it("getDataFrame pages, sorts, and filters", async () => {
    const p2 = await d.getDataFrame("df", { offset: 2, limit: 2 });
    expect(p2!.offset).toBe(2);
    expect(p2!.rows[0][0]).toBe("SF");
    const sorted = await d.getDataFrame("df", { sortColumn: "pop", sortDirection: "asc", limit: 1 });
    expect(sorted!.rows[0][0]).toBe("SF"); // smallest pop (0.87)
    const filtered = await d.getDataFrame("df", { filter: "la" });
    expect(filtered!.nrow).toBe(1);
    expect(filtered!.rows[0][0]).toBe("LA"); // case-insensitive substring
  });

  it("getDataFrame returns null for a missing or non-frame name", async () => {
    expect(await d.getDataFrame("does_not_exist")).toBeNull();
    await d.evalConsole("scalar_x = 5");
    expect(await d.getDataFrame("scalar_x")).toBeNull();
  });

  it("getDataFrame survives duplicate column names (positional dtypes)", async () => {
    await d.evalConsole("dup = pd.DataFrame([[1, 2], [3, 4]], columns=['a', 'a'])");
    const page = await d.getDataFrame("dup");
    expect(page).not.toBeNull();
    expect(page!.columns.map((c) => c.name)).toEqual(["a", "a"]);
    expect(page!.rows[0]).toEqual([1, 2]);
  });

  it("getDataFrame reads a narwhals frame by unwrapping to its backend", async () => {
    await d.evalConsole("import narwhals as nw; nd = nw.from_native(df)");
    const page = await d.getDataFrame("nd");
    expect(page).not.toBeNull();
    expect(page!.nrow).toBe(4);
    expect(page!.columns.map((c) => c.name)).toEqual(["city", "pop"]);
  });

  it("getObjectTree walks lists, dicts, and nested structures lazily", async () => {
    await d.evalConsole("obj = {'a': [1, 2], 'b': {'c': 3}}");
    const roots = await d.getObjectTree("obj", []);
    expect(roots).not.toBeNull();
    expect(roots!.map((n) => n.name)).toEqual(["a", "b"]);
    expect(roots!.every((n) => n.expandable)).toBe(true);
    const b = roots!.find((n) => n.name === "b")!;
    const kids = await d.getObjectTree("obj", b.path);
    expect(kids!.map((n) => n.name)).toEqual(["c"]);
    expect(kids![0].preview).toContain("3");
    expect(kids![0].expandable).toBe(false);
  });

  it("getObjectTree returns null for a missing name", async () => {
    expect(await d.getObjectTree("nope", [])).toBeNull();
  });

  it("inspectEnvironment tags frames with viewer:data and containers with viewer:object", async () => {
    await d.evalConsole("lst = [1, 2, 3]; dct = {'k': 1}; num = 42");
    const env = await d.inspectEnvironment();
    const find = (name: string) => env.find((e) => e.name === name);
    expect(find("df")?.viewer).toBe("data");
    expect(find("lst")?.viewer).toBe("object");
    expect(find("dct")?.viewer).toBe("object");
    expect(find("num")?.viewer).toBeUndefined();
  });
});
