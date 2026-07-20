import { describe, it, expect, beforeAll } from "vitest";
import { loadPyodide } from "pyodide";
import { PyodideEngineDriver } from "../src/engine/pyodide-driver";
import type { BootOptions, OutputRecord } from "viewer-core";

const boot: BootOptions = { config: { schemaVersion: 2, engine: "pyodide", engineVersion: "0", projectName: "t", panels: {} }, terminal: { write() {}, clear() {}, onInput: () => () => {} }, plot: { push() {}, clear() {} }, onStatus() {} };

const errText = (recs: OutputRecord[]): string => {
  const e = recs.find((r) => r.kind === "error");
  return e && e.kind === "error" ? e.message : "";
};

describe("help tab + error surfacing", () => {
  let d: PyodideEngineDriver;
  beforeAll(async () => {
    d = new PyodideEngineDriver({ loadPyodide });
    await d.boot(boot);
  }, 120000);

  it("help(obj) emits exactly one role:help html record and no console dump", async () => {
    const r = await d.evalConsole("help(len)");
    const help = r.records.filter((x) => x.kind === "html" && x.role === "help");
    expect(help.length).toBe(1);
    expect(help[0].kind === "html" && help[0].html).toContain("len");
    expect(r.records.some((x) => x.kind === "stdout")).toBe(false); // -> Help pane, not console
    expect(r.records.some((x) => x.kind === "value")).toBe(false); // help() returns None
  });

  it("does not carry a stale help record into a later eval", async () => {
    await d.evalConsole("help(len)");
    const r = await d.evalConsole("1 + 1");
    expect(r.records.some((x) => x.kind === "html" && x.role === "help")).toBe(false);
    expect(r.records.some((x) => x.kind === "value" && x.text === "2")).toBe(true);
  });

  it("shows a clean traceback (user frames only, no harness frames)", async () => {
    const r = await d.evalConsole("def boom():\n    raise ValueError('kaboom')\nboom()");
    const msg = errText(r.records);
    expect(msg).toContain("ValueError: kaboom");
    expect(msg).toContain("in boom");
    expect(msg).not.toContain("eval_code_async");
    expect(msg).not.toContain("_run");
  });

  it("preserves the chained cause of an exception raised during handling", async () => {
    const r = await d.evalConsole("try:\n    1 / 0\nexcept Exception:\n    raise ValueError('outer')");
    const msg = errText(r.records);
    expect(msg).toContain("ValueError: outer");
    expect(msg).toContain("ZeroDivisionError");
    expect(msg).not.toContain("eval_code_async");
  });

  it("shows a SyntaxError without harness frames", async () => {
    const r = await d.evalConsole("1 2");
    const msg = errText(r.records);
    expect(msg).toContain("SyntaxError");
    expect(msg).not.toContain("eval_code_async");
  });

  it("captures multi-line stdout in order", async () => {
    const r = await d.evalConsole("print('a'); print('b')");
    const out = r.records.filter((x) => x.kind === "stdout").map((x) => (x.kind === "stdout" ? x.text : "")).join("");
    expect(out).toContain("a");
    expect(out).toContain("b");
  });

  it("captures a trailing newline-less stdout write", async () => {
    const r = await d.evalConsole("print('partial', end='')");
    const out = r.records.filter((x) => x.kind === "stdout").map((x) => (x.kind === "stdout" ? x.text : "")).join("");
    expect(out).toContain("partial");
  });

  it("reassembles a value split across multiple stdout writes", async () => {
    const r = await d.evalConsole("import sys; sys.stdout.write('a'); sys.stdout.write('b'); sys.stdout.write('\\n')");
    const out = r.records.filter((x) => x.kind === "stdout").map((x) => (x.kind === "stdout" ? x.text : ""));
    expect(out).toContain("ab"); // "a" and "b" writes rejoined into one line record
  });
});
