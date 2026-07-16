// src/engine/load-pyodide.ts
var CDN = "https://cdn.jsdelivr.net/pyodide/v0.26.1/full/";
async function nodeDefaultIndexURL() {
  const proc = globalThis.process;
  if (!proc?.versions?.node) return void 0;
  try {
    const path = await import("node:path");
    const { createRequire } = await import("node:module");
    const require_ = createRequire(import.meta.url);
    const resolved = require_.resolve("pyodide/pyodide.mjs");
    return path.dirname(resolved) + path.sep;
  } catch {
    return void 0;
  }
}
async function cdnLoadPyodide(opts) {
  const w = globalThis;
  if (!w.loadPyodide) {
    await new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = CDN + "pyodide.js";
      s.onload = () => resolve();
      s.onerror = () => reject(new Error("failed to load pyodide.js"));
      document.head.appendChild(s);
    });
  }
  return w.loadPyodide({ indexURL: opts?.indexURL ?? CDN });
}

// src/engine/pyodide-fs.ts
function makePyodideFs(py) {
  const FS = py.FS;
  function mkdirpSync(path) {
    const parts = path.split("/").filter(Boolean);
    let cur = "";
    for (const p of parts) {
      cur += "/" + p;
      try {
        FS.mkdir(cur);
      } catch {
      }
    }
  }
  function dirname(path) {
    const idx = path.lastIndexOf("/");
    return idx <= 0 ? "/" : path.slice(0, idx);
  }
  function rmSync(path) {
    const s = FS.stat(path);
    if (FS.isDir(s.mode)) {
      const entries = FS.readdir(path).filter((x) => x !== "." && x !== "..");
      for (const n of entries) {
        rmSync(path.replace(/\/$/, "") + "/" + n);
      }
      FS.rmdir(path);
    } else {
      FS.unlink(path);
    }
  }
  return {
    async readFile(path) {
      return FS.readFile(path);
    },
    async writeFile(path, data) {
      mkdirpSync(dirname(path));
      FS.writeFile(path, data);
    },
    async mkdirp(path) {
      mkdirpSync(path);
    },
    async readdir(path) {
      return FS.readdir(path).filter((n) => n !== "." && n !== "..");
    },
    async stat(path) {
      try {
        const s = FS.stat(path);
        return { isDir: FS.isDir(s.mode), size: s.size };
      } catch {
        return null;
      }
    },
    async exists(path) {
      try {
        FS.stat(path);
        return true;
      } catch {
        return false;
      }
    },
    async rm(path) {
      rmSync(path);
    },
    async rename(from, to) {
      mkdirpSync(dirname(to));
      FS.rename(from, to);
    }
  };
}

// src/engine/figures.ts
function captureFigures(py) {
  const pngs = py.runPython(`
def _grab():
    import sys
    if 'matplotlib' not in sys.modules:
        return []
    import matplotlib.pyplot as plt, io
    out = []
    for num in plt.get_fignums():
        buf = io.BytesIO(); plt.figure(num).savefig(buf, format='png'); out.append(buf.getvalue())
    plt.close('all')
    return out
_grab()
`);
  const arr = pngs.toJs();
  pngs.destroy?.();
  return arr.map((bytes) => ({ mime: "image/png", bytes }));
}

// src/engine/eval-console.ts
function makeEvaluator(py) {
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
  return async function evaluate(code) {
    const records = [{ kind: "source", text: code }];
    let incomplete = false;
    try {
      const codeObj = classify(code);
      if (codeObj === void 0 || codeObj === null) incomplete = true;
      else codeObj.destroy?.();
    } catch {
    }
    if (incomplete) {
      return { incomplete: true, records, figures: [], isError: false };
    }
    py.setStdout({ batched: (s) => records.push({ kind: "stdout", text: s }) });
    py.setStderr({ batched: (s) => records.push({ kind: "stderr", text: s }) });
    let isError = false;
    let value;
    try {
      const paired = await run(code);
      if (paired !== void 0 && paired !== null) {
        const [rawValue, reprText] = paired.toJs({ depth: 1 });
        paired.destroy?.();
        value = rawValue;
        records.push({ kind: "value", text: String(reprText) });
      }
    } catch (e) {
      isError = true;
      const full = String(e?.message ?? e);
      const lines = full.split("\n").filter((l) => l.trim().length > 0);
      const message = lines.length > 0 ? lines[lines.length - 1] : full;
      records.push({ kind: "error", message, traceback: full });
    } finally {
      py.setStdout();
      py.setStderr();
    }
    const figures = captureFigures(py);
    figures.forEach((_f, i) => records.push({ kind: "figure", index: i }));
    return { incomplete: false, records, figures, value, isError };
  };
}

// src/engine/pyodide-driver.ts
var PyodideEngineDriver = class {
  constructor(opts = {}) {
    this.opts = opts;
    this.id = "pyodide";
    this.version = "";
    this.interruptSupported = typeof globalThis.crossOriginIsolated !== "undefined" && globalThis.crossOriginIsolated === true && typeof SharedArrayBuffer !== "undefined";
    this.booted = false;
  }
  async boot(opts) {
    if (this.booted) return;
    opts.onStatus("Loading Python\u2026");
    const load = this.opts.loadPyodide ?? cdnLoadPyodide;
    const indexURL = this.opts.indexURL ?? opts.config.engineBaseUrl ?? await nodeDefaultIndexURL();
    this.py = await load(indexURL ? { indexURL } : void 0);
    this.version = this.py.version;
    this.fs = makePyodideFs(this.py);
    this.plot = opts.plot;
    if (this.interruptSupported) {
      this.interruptBuffer = new Uint8Array(new SharedArrayBuffer(1));
      this.py.setInterruptBuffer(this.interruptBuffer);
    }
    await this.py.runPythonAsync(`import os
os.environ['MPLBACKEND'] = 'agg'`);
    this._eval = makeEvaluator(this.py);
    const bootNames = await this.py.runPythonAsync(`list(globals().keys())`);
    this.bootGlobals = new Set(bootNames?.toJs ? bootNames.toJs() : bootNames);
    bootNames?.destroy?.();
    this.booted = true;
    opts.onStatus("Ready");
  }
  async dispose() {
    this.interruptBuffer = void 0;
    this.booted = false;
  }
  interrupt() {
    if (this.interruptBuffer) {
      this.interruptBuffer[0] = 2;
      setTimeout(() => {
        if (this.interruptBuffer) this.interruptBuffer[0] = 0;
      }, 100);
    }
  }
  async reset() {
    if (this.booted) await this.py.runPythonAsync(`globals().clear()`);
  }
  async evalConsole(code, _opts) {
    const r = await this._eval(code);
    for (const fig of r.figures) this.plot?.push(fig);
    return r;
  }
  async ensureMicropip() {
    if (!this.micropip) {
      await this.py.loadPackage("micropip");
      this.micropip = this.py.pyimport("micropip");
    }
    return this.micropip;
  }
  async installPackages(names, onProgress) {
    const micropip = await this.ensureMicropip();
    for (let i = 0; i < names.length; i++) {
      onProgress?.({ name: names[i], index: i, total: names.length, phase: "installing" });
      try {
        await micropip.install(names[i]);
      } catch {
      }
      onProgress?.({ name: names[i], index: i, total: names.length, phase: "done" });
    }
  }
  async complete(ctx) {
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
    const matches = (result?.toJs ? result.toJs() : result) ?? [];
    result?.destroy?.();
    fn.destroy?.();
    const isTopLevelLeak = (m) => !m.includes(".") && this.bootGlobals.has(m);
    return matches.filter((m) => !isTopLevelLeak(m)).map((m) => ({ label: m }));
  }
  async inspectEnvironment() {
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
    const entries = JSON.parse(raw);
    return entries.filter((e) => !this.bootGlobals.has(e.name));
  }
};

// src/smoke.ts
var out = document.getElementById("out");
var plotEl = document.getElementById("plot");
var statusEl = document.getElementById("status");
function line(text, cls) {
  const d = document.createElement("div");
  d.className = "rec " + cls;
  d.textContent = text;
  out.appendChild(d);
}
function status(m) {
  statusEl.textContent = m;
}
var terminal = {
  write: (t) => line(t, "stdout"),
  clear: () => {
    out.innerHTML = "";
  },
  onInput: () => () => {
  }
};
var plot = {
  push: (fig) => {
    const img = document.createElement("img");
    img.src = URL.createObjectURL(new Blob([fig.bytes], { type: fig.mime }));
    plotEl.appendChild(img);
  },
  clear: () => {
    plotEl.innerHTML = "";
  }
};
var config = {
  schemaVersion: 2,
  engine: "pyodide",
  engineVersion: "0.26.1",
  projectName: "smoke",
  panels: {}
};
function render(records) {
  for (const r of records) {
    if (r.kind === "source") line(">>> " + r.text, "source");
    else if (r.kind === "stdout") line(r.text, "stdout");
    else if (r.kind === "stderr") line(r.text, "stderr");
    else if (r.kind === "value") line(r.text, "value");
    else if (r.kind === "error") line(r.message, "error");
    else if (r.kind === "html") {
      const d = document.createElement("div");
      d.innerHTML = r.html;
      out.appendChild(d);
    }
  }
}
(async () => {
  status("booting Pyodide from CDN\u2026");
  const driver = new PyodideEngineDriver();
  await driver.boot({ config, terminal, plot, onStatus: status });
  status(`ready \u2014 Pyodide ${driver.version}; interruptSupported=${driver.interruptSupported}`);
  render((await driver.evalConsole("print('hello from Pyodide via the viewer-core contract')")).records);
  render((await driver.evalConsole("2 ** 10")).records);
  render((await driver.evalConsole("def sq(x):\n    return x*x\n[sq(i) for i in range(6)]")).records);
  status("installing matplotlib\u2026");
  await driver.installPackages(["matplotlib"]);
  status("plotting\u2026");
  const r = await driver.evalConsole(
    "import matplotlib.pyplot as plt\nplt.plot([1,4,9,16,25])\nplt.title('viewer-core + Pyodide')\nplt.gcf()"
  );
  render(r.records);
  status(`DONE \u2014 ${r.figures.length} figure(s) captured as ${r.figures[0]?.mime}`);
  window.__SMOKE_DONE__ = true;
})().catch((e) => {
  status("ERROR: " + (e?.message ?? e));
  window.__SMOKE_ERROR__ = String(e?.stack ?? e);
});
