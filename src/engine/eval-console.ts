import type { PyodideInterface } from "pyodide";
import type { EvalResult, OutputRecord, FigureBlob } from "viewer-core";
import { captureFigures } from "./figures";

// Creates an evaluator that runs a COMPLETE code block and returns a normalized EvalResult.
//
// Each evalConsole call is a standalone submission of a full block (what the editor's
// "Run whole file" sends), not a line-at-a-time REPL session. So execution uses
// `pyodide.code.eval_code_async` (exec semantics): it handles multi-line/multi-statement
// blocks — functions, loops, imports, several statements — and returns the value of the
// trailing expression, if any. (The previous PyodideConsole.push path compiled in Python's
// `single` mode, which only accepts ONE statement and errored on whole blocks.)
export function makeEvaluator(py: PyodideInterface, opts: { plotlyJsUrl?: string } = {}) {
  const plotlyInclude = opts.plotlyJsUrl ? JSON.stringify(opts.plotlyJsUrl) : '"cdn"';
  py.runPython(`
import codeop as _codeop
from pyodide.code import eval_code_async as _eval_code_async

# Incompleteness detection, matching interactive-REPL continuation semantics:
# compile_command returns None for genuinely-incomplete input (e.g. 'def f():' with no
# body, an open bracket), a code object when the block is complete, and raises SyntaxError
# for a genuine syntax error. Using symbol='exec' (not 'single') so complete multi-statement
# blocks classify as complete rather than "multiple statements found".
def _classify(src):
    return _codeop.compile_command(src, "<input>", "exec")

# Rich-output introspection. After a block runs, the trailing expression's value is
# CLASSIFIED here (in Python, before crossing the FFI) so the JS side can emit the matching
# viewer-core OutputRecord. Each classifier returns a JSON-serializable dict; the result is
# marshalled to JS as a json string (robust, avoids PyProxy/Map churn) and parsed there.
import json as _json
import math as _math

_TABLE_CAP = 50  # max DataFrame rows serialized into a table record

# Coerces one DataFrame cell to a JSON-safe viewer-core Cell (str|number|bool|null):
# None/NaN/NaT/pd.NA -> None; numpy scalars unwrapped to native Python via .item();
# bool/int/float kept as-is (non-finite floats -> None); everything else -> str.
def _rich_cell(v):
    if v is None:
        return None
    try:
        import pandas as _pd
        if _pd.isna(v):
            return None
    except (ValueError, TypeError, ImportError):
        pass
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):
        try:
            v = v.item()
        except (ValueError, TypeError):
            pass
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        if _math.isnan(v) or _math.isinf(v):
            return None
        return v
    return str(v)

def _classify_dict(result):
    t = type(result)
    tname = t.__name__
    tmod = getattr(t, "__module__", "") or ""
    # 0. matplotlib Figure/Axes -> no record. The figure is captured separately (see
    # captureFigures) and shown in Plots, so emitting its repr would shadow the plot with a
    # redundant "<Figure size ...>" / "<Axes: >" text line. Only import matplotlib submodules
    # when the value is already a matplotlib object (tmod guard), never loading it otherwise.
    if tmod.startswith("matplotlib"):
        try:
            import matplotlib.figure as _mfig, matplotlib.axes as _maxes
            if isinstance(result, (_mfig.Figure, _maxes.Axes)):
                return {"kind": "none"}
        except Exception:
            pass
    # 1. pandas DataFrame -> table (serialize head(CAP); flag if more rows exist)
    if tname == "DataFrame" and tmod.startswith("pandas"):
        head = result.head(_TABLE_CAP)
        columns = [str(c) for c in head.columns]
        rows = [[_rich_cell(v) for v in row]
                for row in head.itertuples(index=False, name=None)]
        nrow = int(len(result))
        return {"kind": "table", "columns": columns, "rows": rows,
                "nrow": nrow, "truncated": nrow > _TABLE_CAP}
    # 2. plotly figure -> self-contained widget html
    if tmod.startswith("plotly"):
        try:
            html = result.to_html(full_html=True, include_plotlyjs=${plotlyInclude})
            return {"kind": "html", "widget": "plotly", "html": html}
        except Exception:
            pass
    # 3. generic _repr_html_ (pandas Styler, etc.) -> rich html
    if hasattr(result, "_repr_html_"):
        try:
            html = result._repr_html_()
            if isinstance(html, str) and html:
                return {"kind": "html", "html": html}
        except Exception:
            pass
    # 4. fall through to the plain repr value record
    return {"kind": "value"}

# Never raises: a classifier failure degrades to the value record.
def _classify_result(result):
    try:
        return _json.dumps(_classify_dict(result))
    except Exception:
        return _json.dumps({"kind": "value"})

# help(obj) -> Help tab. Render the docstring to HTML in _WV_HELP instead of printing it to
# the console; the JS layer turns it into a role:"help" record so the shell routes it to the
# Help pane (like webR's ?topic). Bare help() would block on stdin in this non-interactive
# REPL, so it returns a hint instead of entering the interactive helper.
import pydoc as _pydoc
import html as _html
_WV_HELP = None
def _wv_help(*args):
    global _WV_HELP
    if not args:
        _WV_HELP = "<p>Type <code>help(object)</code> for help on that object.</p>"
        return
    try:
        text = _pydoc.plain(_pydoc.render_doc(args[0]))
    except Exception:
        try:
            text = _pydoc.plain(_pydoc.render_doc(args[0], forceload=0))
        except Exception:
            text = None
    _WV_HELP = None if text is None else (
        '<pre style="white-space:pre-wrap;word-break:break-word;font:13px/1.5 '
        'ui-monospace,Menlo,Consolas,monospace;padding:12px 14px;margin:0;color:#1a1a1a;'
        'background:#fff">' + _html.escape(text) + '</pre>')
help = _wv_help

# Runs the full block in the main namespace and returns the trailing expression's value,
# its Python repr() (computed on the Python side to preserve Python-native formatting like
# 'hello' not hello, True not true), and its rich-output classification as a json string.
async def _run(src):
    global _WV_HELP
    _WV_HELP = None
    result = await _eval_code_async(src, globals=globals())
    if result is None:
        return None
    return (result, repr(result), _classify_result(result))
`);
  const classify = py.globals.get("_classify");
  const run = py.globals.get("_run");

  return async function evaluate(code: string): Promise<EvalResult> {
    const records: OutputRecord[] = [{ kind: "source", text: code }];

    // Genuinely-incomplete input (compile_command returns None -> JS undefined) is a
    // standalone submission that can't run yet. A genuine SyntaxError (classify throws)
    // is NOT incomplete: fall through so execution surfaces it as an error record.
    let incomplete = false;
    try {
      const codeObj = classify(code);
      if (codeObj === undefined || codeObj === null) incomplete = true;
      else codeObj.destroy?.();
    } catch {
      /* genuine syntax error — reported by the execution path below */
    }
    if (incomplete) {
      return { incomplete: true, records, figures: [], isError: false };
    }

    // Auto-load the distribution packages this block imports (pandas, numpy, matplotlib, …)
    // before running it. This lets a shared link carry ONLY the code — the `import` lines
    // declare the dependencies, so no explicit `?packages=` list is needed in the URL.
    // Pyodide silently ignores imports it can't map to a distribution package (local modules,
    // and PyPI-only packages such as plotly — those still need an explicit install via
    // micropip). Best-effort: a load failure must never block the run, which surfaces its own
    // error (e.g. ModuleNotFoundError) if a package really is unavailable.
    try {
      await py.loadPackagesFromImports(code);
    } catch {
      /* unknown/unavailable imports are ignored here; the run below surfaces any real error */
    }

    // Capture stdout/stderr in chronological order. We use raw `write` (not `batched`) so a
    // trailing NEWLINE-LESS write (`print('x', end='')`, a progress bar) is not lost — batched
    // only fires on '\n', so the final partial line vanished when the stream was reset. We
    // still emit one record per LINE (matching webR + the shell's per-record line model) by
    // buffering and splitting on '\n'; the remaining partial is flushed after the run.
    let outBuf = "";
    let errBuf = "";
    const outDec = new TextDecoder();
    const errDec = new TextDecoder();
    py.setStdout({
      write: (buf: Uint8Array) => {
        outBuf += outDec.decode(buf, { stream: true });
        let nl: number;
        while ((nl = outBuf.indexOf("\n")) >= 0) {
          records.push({ kind: "stdout", text: outBuf.slice(0, nl) });
          outBuf = outBuf.slice(nl + 1);
        }
        return buf.length;
      },
    });
    py.setStderr({
      write: (buf: Uint8Array) => {
        errBuf += errDec.decode(buf, { stream: true });
        let nl: number;
        while ((nl = errBuf.indexOf("\n")) >= 0) {
          records.push({ kind: "stderr", text: errBuf.slice(0, nl) });
          errBuf = errBuf.slice(nl + 1);
        }
        return buf.length;
      },
    });
    // Flush the trailing partial line (no newline) so it isn't dropped. Python's sys.stdout is
    // line-buffered, so `print('x', end='')` sits in Python's OWN buffer (above our write
    // handler) and, unflushed, would leak into the NEXT eval's output. Flush Python first so
    // our write handler receives those bytes, then emit whatever remains. Called right after
    // the run so it lands before the trailing-value/error records, preserving output order.
    const flushStreams = () => {
      try {
        py.runPython("__import__('sys').stdout.flush(); __import__('sys').stderr.flush()");
      } catch {
        /* best-effort */
      }
      outBuf += outDec.decode();
      errBuf += errDec.decode();
      if (outBuf) { records.push({ kind: "stdout", text: outBuf }); outBuf = ""; }
      if (errBuf) { records.push({ kind: "stderr", text: errBuf }); errBuf = ""; }
    };

    let isError = false;
    let value: unknown;
    try {
      const paired = await run(code);
      flushStreams();
      if (paired !== undefined && paired !== null) {
        // Tuple (result, repr, richJson) -> [PyProxy|primitive, string, string] at depth 1.
        const [rawValue, reprText, richJson] = paired.toJs({ depth: 1 });
        paired.destroy?.();
        // For any non-primitive trailing value (list/dict/DataFrame/object) rawValue is a
        // live PyProxy. Display uses reprText/richJson and nothing consumes EvalResult.value,
        // so free it immediately — otherwise every such eval leaks a proxy.
        (rawValue as { destroy?: () => void })?.destroy?.();
        // Turn the Python classification into exactly ONE rich OutputRecord. A table/html
        // record REPLACES the plain value record; anything else falls back to value.
        let rich: any = { kind: "value" };
        try {
          rich = JSON.parse(richJson as string);
        } catch {
          /* malformed classification — fall back to the value record below */
        }
        if (rich.kind === "table") {
          records.push({
            kind: "table",
            table: { columns: rich.columns, rows: rich.rows, nrow: rich.nrow, truncated: rich.truncated },
          });
        } else if (rich.kind === "html" && typeof rich.html === "string") {
          records.push(
            rich.widget
              ? { kind: "html", html: rich.html, widget: rich.widget }
              : { kind: "html", html: rich.html },
          );
        } else if (rich.kind === "none") {
          // Deliberately no record: a matplotlib Figure/Axes trailing value whose plot is
          // already surfaced in the Plots pane (avoids a redundant "<Figure ...>" text line).
        } else {
          records.push({ kind: "value", text: String(reprText) });
        }
      }
    } catch (e: any) {
      isError = true;
      flushStreams(); // partial output produced before the error should precede the error record
      // Show the full traceback like a normal Python REPL (the old last-line-only behavior hid
      // the real error, e.g. `import pandas` surfaced only the "See https://..." hint). But the
      // raw Pyodide traceback has harness frames (our _run wrapper + eval_code_async internals)
      // that aren't the user's code. Drop every frame whose File is not "<exec>" along with its
      // indented body, keeping the header, exception lines, and "During handling..." separators.
      // Structural (not a single slice) so it handles chained exceptions and SyntaxError too.
      const raw = String(e?.message ?? e).replace(/\s+$/, "");
      let message = raw || String(e);
      if (raw.startsWith("Traceback")) {
        const lines = raw.split("\n");
        const kept: string[] = [];
        for (let i = 0; i < lines.length; i++) {
          const m = lines[i].match(/^\s*File "([^"]*)", line \d+(?:, in (\S+))?/);
          // A harness frame is either a non-user file (eval_code_async internals) OR our own
          // _run wrapper (which is compiled as "<exec>" too, so a file check alone misses it).
          if (m && (m[1] !== "<exec>" || m[2] === "_run")) {
            while (i + 1 < lines.length && /^\s/.test(lines[i + 1]) && !/^\s*File "/.test(lines[i + 1])) i++;
            continue;
          }
          kept.push(lines[i]);
        }
        const trimmed = kept.join("\n").trim();
        if (trimmed) message = trimmed;
      }
      records.push({ kind: "error", message, traceback: raw });
    } finally {
      py.setStdout();
      py.setStderr();
    }

    // help(obj) stashed rendered HTML in _WV_HELP (Python side, reset each run). Emit it as a
    // role:"help" html record so the shell routes it to the Help tab instead of the console.
    try {
      const helpHtml = py.runPython("_WV_HELP");
      if (helpHtml) records.push({ kind: "html", html: String(helpHtml), role: "help" });
    } catch {
      /* best-effort: no help pane record */
    }

    // When the block errored, drop any EMPTY figure: matplotlib opens a page the moment
    // plt.subplots()/figure() runs, so a plot that raised mid-render leaves a bare axes
    // frame that would otherwise show as a blank rectangle in Plots. Figures with data —
    // e.g. drawn by an earlier statement before the error — are kept.
    const figures: FigureBlob[] = [];
    for (const cap of captureFigures(py)) {
      if (isError && cap.empty) continue;
      figures.push(cap.blob);
    }
    figures.forEach((_f, i) => records.push({ kind: "figure", index: i }));
    return { incomplete: false, records, figures, value, isError };
  };
}
