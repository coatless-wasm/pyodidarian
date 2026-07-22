import type { PyodideInterface } from "pyodide";
import type { EngineDriver, BootOptions, EngineFS, EvalOptions, EvalResult, PackageProgress, CompletionContext, Completion, EnvEntry, PlotSink, DataFramePage, DataQuery, ObjectNode } from "viewer-core";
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
    const base = opts.config.engineBaseUrl;
    const indexURL = this.opts.indexURL ?? base ?? (await nodeDefaultIndexURL());
    this.py = await load({ indexURL, base });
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
    this._eval = makeEvaluator(this.py, { plotlyJsUrl: (opts.config as any).plotlyJsUrl });
    const bootNames = await this.py.runPythonAsync(`list(globals().keys())`);
    this.bootGlobals = new Set<string>((bootNames?.toJs ? bootNames.toJs() : bootNames) as string[]);
    bootNames?.destroy?.();
    this.booted = true;
    opts.onStatus("Ready");
  }

  async dispose(): Promise<void> { this.interruptBuffer = undefined; this.booted = false; }

  interrupt(): void { if (this.interruptBuffer) { this.interruptBuffer[0] = 2; setTimeout(() => { if (this.interruptBuffer) this.interruptBuffer[0] = 0; }, 100); } }

  async reset(): Promise<void> {
    if (!this.booted) return;
    // Clear only USER names. globals().clear() also wiped the evaluator plumbing that lives
    // in globals -- _run/_classify/_eval_code_async, help/_WV_HELP, os -- so every later
    // evalConsole and the data/object viewers broke. Keep everything present right after boot
    // and rebuild the lazily-added viewer helpers on next use.
    const keep = JSON.stringify([...this.bootGlobals]);
    await this.py.runPythonAsync(
      `def _wv_reset(_keep):\n` +
      `    for _k in [k for k in list(globals()) if k not in _keep]:\n` +
      `        del globals()[_k]\n` +
      `_wv_reset(set(${keep}))`,
    );
    this.viewersReady = false;
  }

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
    for (let i = 0; i < names.length; i++) {
      onProgress?.({ name: names[i], index: i, total: names.length, phase: "installing" });
      try {
        // Prefer Pyodide's native loader for packages in the distribution (pandas, numpy,
        // matplotlib, scikit-learn, ...): it is fast and needs no PyPI round-trip. Routing
        // everything through micropip.install resolves each name against PyPI, which is slow
        // and can hang the boot. Fall back to micropip only for PyPI-only packages (e.g.
        // plotly) that loadPackage does not know. micropip is loaded lazily, so a pure-
        // distribution install never pays to fetch it.
        try {
          await this.py.loadPackage(names[i]);
        } catch {
          const micropip = await this.ensureMicropip();
          await micropip.install(names[i]);
        }
      } catch { /* tolerate: matches conformance "must not throw" */ }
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
    import json, types as _t, reprlib
    # Bounded repr: repr(v)[:80] builds the FULL string first, freezing the tab for a huge
    # list/dict (repr runs after every eval). reprlib caps element/char counts up front.
    _r = reprlib.Repr()
    _r.maxstring = 80; _r.maxother = 80; _r.maxlist = 8; _r.maxdict = 6; _r.maxset = 8; _r.maxtuple = 8
    payload = []
    for k, v in list(globals().items()):
        if k.startswith("_"): continue
        try: summary = _r.repr(v)
        except Exception: summary = "<unrepr>"
        # viewer hint drives the clickable name in the Environment panel: a pandas
        # DataFrame opens the data grid; containers and plain objects open the tree.
        viewer = None
        t = type(v); tn = t.__name__; tm = getattr(t, "__module__", "") or ""
        if tn == "DataFrame" and tm.startswith(("pandas", "polars", "narwhals", "modin", "cudf", "geopandas")):
            viewer = "data"
        elif isinstance(v, (list, dict, tuple, set, frozenset)):
            viewer = "object"
        elif (not isinstance(v, (int, float, complex, bool, str, bytes, bytearray, type(None)))
              and not callable(v) and not isinstance(v, _t.ModuleType) and hasattr(v, "__dict__")):
            viewer = "object"
        entry = {"name": k, "type": tn, "summary": summary}
        if viewer: entry["viewer"] = viewer
        payload.append(entry)
    return json.dumps(payload)
_inspect()
`);
    const entries = JSON.parse(raw as string) as EnvEntry[];
    return entries.filter((e) => !this.bootGlobals.has(e.name));
  }

  // Data/object viewer support. The heavy Python helpers are defined once, lazily, then
  // reused across paging/sorting/expansion calls (getDataFrame is hit on every page).
  private viewersReady = false;
  private async ensureViewers(): Promise<void> {
    if (this.viewersReady) return;
    await this.py.runPythonAsync(`
import json as _wv_json, math as _wv_math

def _wv_backend(v):
    # Which eager-DataFrame backend is this, if any? narwhals is unwrapped to its native
    # frame by the caller; modin/cudf/geopandas expose the pandas API so they read as pandas.
    t = type(v)
    if t.__name__ != "DataFrame": return None
    tm = getattr(t, "__module__", "") or ""
    if tm.startswith("polars"): return "polars"
    if tm.startswith("narwhals"): return "narwhals"
    if tm.startswith(("pandas", "modin", "cudf", "geopandas")): return "pandas"
    return None

def _wv_is_df(v):
    return _wv_backend(v) is not None

def _wv_cell(x):
    if x is None: return None
    try:
        import pandas as _pd
        if _pd.isna(x): return None
    except (ValueError, TypeError, ImportError):
        pass
    if isinstance(x, bool): return x
    if isinstance(x, int): return x
    if isinstance(x, float):
        return None if (_wv_math.isnan(x) or _wv_math.isinf(x)) else x
    if hasattr(x, "item") and not isinstance(x, (str, bytes)):
        try:
            y = x.item()
            if isinstance(y, bool): return y
            if isinstance(y, int): return y
            if isinstance(y, float): return None if (_wv_math.isnan(y) or _wv_math.isinf(y)) else y
            return str(y)
        except Exception:
            pass
    return str(x)

def _wv_coltype(dt):
    if str(dt) == "category": return "fct"
    k = getattr(dt, "kind", "O")
    return {"i": "int", "u": "int", "f": "dbl", "b": "lgl", "M": "date", "c": "cpl"}.get(k, "chr")

def _wv_pl_coltype(dt):
    s = str(dt)
    if s.startswith(("Int", "UInt")): return "int"
    if s.startswith("Float") or s.startswith("Decimal"): return "dbl"
    if s == "Boolean": return "lgl"
    if s.startswith(("Date", "Datetime", "Time", "Duration")): return "date"
    if s in ("Categorical", "Enum"): return "fct"
    if s.startswith("List"): return "list"
    return "chr"

def _wv_df_page_pandas(df, off, limit, sort_col, sort_dir, filt):
    if filt:
        f = str(filt).lower()
        mask = df.astype(str).apply(lambda col: col.str.lower().str.contains(f, regex=False, na=False))
        df = df[mask.any(axis=1)]
    if sort_col and sort_col in list(df.columns):
        # A column of unorderable values (mixed types, dicts) makes sort_values raise; fall
        # back to the unsorted frame rather than blanking the whole grid.
        try:
            df = df.sort_values(by=sort_col, ascending=(sort_dir != "desc"), kind="stable")
        except Exception:
            pass
    nrow = int(len(df)); ncol = int(df.shape[1])
    page = df.iloc[off:off + limit]
    # Resolve dtypes positionally: df[c] with a duplicated label returns a DataFrame (no
    # .dtype), which would otherwise raise and null out the page.
    columns = [{"name": str(c), "type": _wv_coltype(dt)} for c, dt in zip(df.columns, df.dtypes)]
    rows = [[_wv_cell(x) for x in row] for row in page.itertuples(index=False, name=None)]
    return _wv_json.dumps({"columns": columns, "rows": rows, "nrow": nrow,
                           "ncol": ncol, "offset": off, "kind": "DataFrame"})

def _wv_df_page_polars(df, off, limit, sort_col, sort_dir, filt):
    import polars as _pl
    if filt:
        f = str(filt).lower()
        mask = None
        for c in df.columns:
            s = df[c].cast(_pl.Utf8, strict=False).str.to_lowercase().str.contains(f, literal=True).fill_null(False)
            mask = s if mask is None else (mask | s)
        if mask is not None:
            df = df.filter(mask)
    if sort_col and sort_col in df.columns:
        df = df.sort(sort_col, descending=(sort_dir == "desc"), nulls_last=True)
    nrow = int(df.height); ncol = int(df.width)
    page = df.slice(off, limit)
    columns = [{"name": str(c), "type": _wv_pl_coltype(dt)} for c, dt in zip(df.columns, df.dtypes)]
    rows = [[_wv_cell(x) for x in row] for row in page.rows()]
    return _wv_json.dumps({"columns": columns, "rows": rows, "nrow": nrow,
                           "ncol": ncol, "offset": off, "kind": "DataFrame"})

def _wv_df_page(name, offset, limit, sort_col, sort_dir, filt):
    v = globals().get(name)
    b = _wv_backend(v)
    if b is None: return "null"
    try:
        off = int(offset); lim = int(limit)
        if b == "narwhals":
            import narwhals as _nw
            v = _nw.to_native(v)
            b = _wv_backend(v)
            if b in (None, "narwhals"): return "null"
        if b == "polars":
            return _wv_df_page_polars(v, off, lim, sort_col, sort_dir, filt)
        return _wv_df_page_pandas(v, off, lim, sort_col, sort_dir, filt)
    except Exception:
        return "null"

def _wv_scalar(x):
    return isinstance(x, (int, float, complex, bool, str, bytes, bytearray, type(None)))

def _wv_attrs(x):
    d = getattr(x, "__dict__", None)
    return [(k, val) for k, val in d.items() if not str(k).startswith("_")] if isinstance(d, dict) else []

def _wv_expandable(x):
    if _wv_scalar(x) or _wv_is_df(x): return False  # data frames use the grid, not the tree
    if isinstance(x, (list, tuple, dict, set, frozenset)):
        try: return len(x) > 0
        except Exception: return False
    return len(_wv_attrs(x)) > 0

def _wv_len(x):
    try: return int(len(x))
    except Exception: return None

def _wv_preview(x):
    if _wv_is_df(x):
        try: return "DataFrame [%d x %d]" % (x.shape[0], x.shape[1])
        except Exception: return "DataFrame"
    if isinstance(x, dict): return "dict {%d}" % len(x)
    if isinstance(x, list): return "list [%d]" % len(x)
    if isinstance(x, tuple): return "tuple (%d)" % len(x)
    if isinstance(x, (set, frozenset)): return "set {%d}" % len(x)
    try: r = repr(x)
    except Exception: return "<unrepr>"
    return r if len(r) <= 60 else r[:57] + "..."

def _wv_child(n, tok):
    if isinstance(n, dict): return list(n.items())[int(tok)][1]
    if isinstance(n, (list, tuple)): return n[int(tok)]
    if isinstance(n, (set, frozenset)): return list(n)[int(tok)]
    return getattr(n, tok)

def _wv_node(nm, tok, v, base):
    return {"name": nm, "type": type(v).__name__, "preview": _wv_preview(v),
            "length": _wv_len(v), "expandable": _wv_expandable(v),
            "dataFrame": _wv_is_df(v), "path": base + [tok]}

def _wv_obj_tree(name, path_json):
    if name not in globals(): return "null"
    node = globals().get(name)
    try:
        path = _wv_json.loads(path_json) if path_json else []
        for tok in path:
            node = _wv_child(node, tok)
        out = []
        if isinstance(node, dict):
            for i, (k, val) in enumerate(node.items()):
                out.append(_wv_node(k if isinstance(k, str) else repr(k), str(i), val, path))
        elif isinstance(node, (list, tuple)):
            for i, val in enumerate(node):
                out.append(_wv_node("[%d]" % i, str(i), val, path))
        elif isinstance(node, (set, frozenset)):
            for i, val in enumerate(node):
                out.append(_wv_node("{%d}" % i, str(i), val, path))
        else:
            for k, val in _wv_attrs(node):
                out.append(_wv_node(str(k), str(k), val, path))
        return _wv_json.dumps(out)
    except Exception:
        return "null"
`);
    this.viewersReady = true;
  }

  async getDataFrame(name: string, query?: DataQuery): Promise<DataFramePage | null> {
    await this.ensureViewers();
    const q = query ?? {};
    const fn = this.py.globals.get("_wv_df_page");
    try {
      const json = fn(
        name,
        q.offset ?? 0,
        q.limit ?? 100,
        q.sortColumn ?? null,
        q.sortDirection ?? null,
        q.filter ?? null,
      ) as string;
      return !json || json === "null" ? null : (JSON.parse(json) as DataFramePage);
    } finally {
      fn?.destroy?.();
    }
  }

  async getObjectTree(name: string, path?: string[]): Promise<ObjectNode[] | null> {
    await this.ensureViewers();
    const fn = this.py.globals.get("_wv_obj_tree");
    try {
      const json = fn(name, JSON.stringify(path ?? [])) as string;
      return !json || json === "null" ? null : (JSON.parse(json) as ObjectNode[]);
    } finally {
      fn?.destroy?.();
    }
  }
}
