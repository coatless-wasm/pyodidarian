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

# Runs the full block in the main namespace and pairs the trailing expression's value with
# its Python repr(), computed on the Python side before crossing the FFI. This preserves
# Python-native formatting (e.g. 'hello' not hello, True not true) that Pyodide's automatic
# JS coercion of str/bool/None would otherwise lose.
async def _run(src):
    result = await _eval_code_async(src, globals=globals())
    if result is None:
        return None
    return (result, repr(result))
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
        const [rawValue, reprText] = paired.toJs({ depth: 1 });
        paired.destroy?.();
        value = rawValue;
        records.push({ kind: "value", text: String(reprText) });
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
