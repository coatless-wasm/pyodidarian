import type { PyodideInterface } from "pyodide";
import type { EngineDriver, BootOptions, EngineFS, EvalOptions, EvalResult, PackageProgress, CompletionContext, Completion, EnvEntry, PlotSink } from "viewer-core";
import { cdnLoadPyodide, nodeDefaultIndexURL, LoadPyodideFn } from "./load-pyodide";
import { makePyodideFs } from "./pyodide-fs";
import { makeEvaluator } from "./eval-console";

export interface PyodideDriverOptions { loadPyodide?: LoadPyodideFn; indexURL?: string; }

export class PyodideEngineDriver implements EngineDriver {
  readonly id = "pyodide" as const;
  version = "";
  readonly interruptSupported =
    typeof (globalThis as any).crossOriginIsolated !== "undefined" &&
    (globalThis as any).crossOriginIsolated === true &&
    typeof SharedArrayBuffer !== "undefined";

  py!: PyodideInterface;                 // set in boot
  fs!: EngineFS;                         // set in boot (Task 4)
  private plot?: PlotSink;
  private interruptBuffer?: Uint8Array;
  private booted = false;
  private _eval!: (code: string) => Promise<EvalResult>;
  // Names present in globals() immediately after boot (driver-internal plumbing:
  // `os` from the Agg-backend setup, `_codeop`/`_eval_code_async`/`_classify`/`_run`
  // from makeEvaluator, etc). Excluded from inspectEnvironment/complete results so
  // the environment inspector and autocomplete only surface user-defined names.
  private bootGlobals!: Set<string>;

  constructor(private opts: PyodideDriverOptions = {}) {}

  // PRAGMATIC BRIDGE: exposes the raw Pyodide instance for UI code (Files tree,
  // cwd display, tab auto-save) that still calls pyodide.FS / runPython directly.
  // To be replaced later by driver.fs / driver.inspectEnvironment on the contract.
  get pyodide(): PyodideInterface { return this.py; }

  async boot(opts: BootOptions): Promise<void> {
    if (this.booted) return;
    opts.onStatus("Loading Python…");
    const load = this.opts.loadPyodide ?? cdnLoadPyodide;
    const indexURL = this.opts.indexURL ?? opts.config.engineBaseUrl ?? (await nodeDefaultIndexURL());
    this.py = await load(indexURL ? { indexURL } : undefined);
    this.version = this.py.version;
    this.fs = makePyodideFs(this.py);
    this.plot = opts.plot;
    if (this.interruptSupported) {
      this.interruptBuffer = new Uint8Array(new SharedArrayBuffer(1));
      this.py.setInterruptBuffer(this.interruptBuffer);
    }
    // Non-interactive Agg backend BEFORE any pyplot import. Figures are auto-captured after
    // each eval, so plt.show() is a no-op by design; silence matplotlib's spurious
    // "Matplotlib is currently using agg ... cannot show the figure" warning it would emit.
    // matplotlib's plt.show() under Agg warns; the wording differs across matplotlib
    // versions ("Matplotlib is currently using agg..." pre-3.9, "FigureCanvasAgg is
    // non-interactive..." in newer builds shipped with Pyodide 314). Silence both.
    await this.py.runPythonAsync(
      `import os, warnings\n` +
      `os.environ['MPLBACKEND'] = 'agg'\n` +
      `warnings.filterwarnings('ignore', message='Matplotlib is currently using agg')\n` +
      `warnings.filterwarnings('ignore', message='FigureCanvasAgg is non-interactive')`,
    );
    this._eval = makeEvaluator(this.py);
    const bootNames = await this.py.runPythonAsync(`list(globals().keys())`);
    this.bootGlobals = new Set<string>((bootNames?.toJs ? bootNames.toJs() : bootNames) as string[]);
    bootNames?.destroy?.();
    this.booted = true;
    opts.onStatus("Ready");
  }

  async dispose(): Promise<void> { this.interruptBuffer = undefined; this.booted = false; }

  interrupt(): void { if (this.interruptBuffer) { this.interruptBuffer[0] = 2; setTimeout(() => { if (this.interruptBuffer) this.interruptBuffer[0] = 0; }, 100); } }

  async reset(): Promise<void> { if (this.booted) await this.py.runPythonAsync(`globals().clear()`); }

  async evalConsole(code: string, _opts?: EvalOptions): Promise<EvalResult> {
    const r = await this._eval(code);
    for (const fig of r.figures) this.plot?.push(fig);
    return r;
  }

  private micropip: any;
  private async ensureMicropip() {
    if (!this.micropip) {
      await this.py.loadPackage("micropip");
      this.micropip = this.py.pyimport("micropip");
    }
    return this.micropip;
  }

  async installPackages(names: string[], onProgress?: (p: PackageProgress) => void): Promise<void> {
    const micropip = await this.ensureMicropip();
    for (let i = 0; i < names.length; i++) {
      onProgress?.({ name: names[i], index: i, total: names.length, phase: "installing" });
      try { await micropip.install(names[i]); } catch { /* tolerate: matches conformance "must not throw" */ }
      onProgress?.({ name: names[i], index: i, total: names.length, phase: "done" });
    }
  }

  async complete(ctx: CompletionContext): Promise<Completion[]> {
    const before = ctx.code.slice(0, ctx.offset);
    const fn = this.py.runPython(`
def _complete(src):
    from pyodide.console import PyodideConsole
    c = PyodideConsole(globals())
    matches, _start = c.complete(src)
    return list(matches)
_complete
`);
    const result = fn(before);
    const matches = (result?.toJs ? (result.toJs() as string[]) : (result as string[])) ?? [];
    result?.destroy?.();
    fn.destroy?.();
    // Drop completions that resolve to driver-internal top-level names (os,
    // _codeop, _eval_code_async, _classify, _run, etc.) so only user/builtin names surface.
    const isTopLevelLeak = (m: string) => !m.includes(".") && this.bootGlobals.has(m);
    return matches.filter((m) => !isTopLevelLeak(m)).map((m) => ({ label: m }));
  }

  async inspectEnvironment(): Promise<EnvEntry[]> {
    const raw = await this.py.runPythonAsync(`
def _inspect():
    import json
    out = []
    for k, v in list(globals().items()):
        if k.startswith("_"): continue
        out.append((k, v))
    payload = []
    for k, v in out:
        try: summary = repr(v)[:80]
        except Exception: summary = "<unrepr>"
        payload.append({"name": k, "type": type(v).__name__, "summary": summary})
    return json.dumps(payload)
_inspect()
`);
    const entries = JSON.parse(raw as string) as EnvEntry[];
    return entries.filter((e) => !this.bootGlobals.has(e.name));
  }
}
