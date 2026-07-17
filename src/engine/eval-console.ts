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
export function makeEvaluator(py: PyodideInterface) {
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
            html = result.to_html(full_html=True, include_plotlyjs="cdn")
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

# Runs the full block in the main namespace and returns the trailing expression's value,
# its Python repr() (computed on the Python side to preserve Python-native formatting like
# 'hello' not hello, True not true), and its rich-output classification as a json string.
async def _run(src):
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

    // Capture stdout/stderr emitted during execution, in chronological order, by routing
    // Python's streams into `records` for the duration of the run, then restoring defaults.
    py.setStdout({ batched: (s: string) => records.push({ kind: "stdout", text: s }) });
    py.setStderr({ batched: (s: string) => records.push({ kind: "stderr", text: s }) });

    let isError = false;
    let value: unknown;
    try {
      const paired = await run(code);
      if (paired !== undefined && paired !== null) {
        // Tuple (result, repr, richJson) -> [PyProxy|primitive, string, string] at depth 1.
        const [rawValue, reprText, richJson] = paired.toJs({ depth: 1 });
        paired.destroy?.();
        value = rawValue;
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
        } else {
          records.push({ kind: "value", text: String(reprText) });
        }
      }
    } catch (e: any) {
      isError = true;
      const full = String(e?.message ?? e);
      const lines = full.split("\n").filter((l) => l.trim().length > 0);
      const message = lines.length > 0 ? lines[lines.length - 1] : full;
      records.push({ kind: "error", message, traceback: full });
    } finally {
      py.setStdout();
      py.setStderr();
    }

    const figures: FigureBlob[] = captureFigures(py);
    figures.forEach((_f, i) => records.push({ kind: "figure", index: i }));
    return { incomplete: false, records, figures, value, isError };
  };
}
