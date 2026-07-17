// Minimal browser smoke harness: proves PyodideEngineDriver works end-to-end in a
// real browser (CDN Pyodide load, OutputRecord rendering, matplotlib Agg -> FigureBlob).
import { PyodideEngineDriver } from "./engine/pyodide-driver";
import type { ViewerConfig, TerminalInterface, PlotSink, OutputRecord } from "viewer-core";

const out = document.getElementById("out")!;
const plotEl = document.getElementById("plot")!;
const statusEl = document.getElementById("status")!;

function line(text: string, cls: string) {
  const d = document.createElement("div");
  d.className = "rec " + cls;
  d.textContent = text;
  out.appendChild(d);
}
function status(m: string) { statusEl.textContent = m; }

const terminal: TerminalInterface = {
  write: (t) => line(t, "stdout"),
  clear: () => { out.innerHTML = ""; },
  onInput: () => () => {},
};
const plot: PlotSink = {
  push: (fig) => {
    const img = document.createElement("img");
    img.src = URL.createObjectURL(new Blob([fig.bytes], { type: fig.mime }));
    plotEl.appendChild(img);
  },
  clear: () => { plotEl.innerHTML = ""; },
};
const config: ViewerConfig = {
  schemaVersion: 2, engine: "pyodide", engineVersion: "314.0.2", projectName: "smoke", panels: {},
};

function render(records: OutputRecord[]) {
  for (const r of records) {
    if (r.kind === "source") line(">>> " + r.text, "source");
    else if (r.kind === "stdout") line(r.text, "stdout");
    else if (r.kind === "stderr") line(r.text, "stderr");
    else if (r.kind === "value") line(r.text, "value");
    else if (r.kind === "error") line(r.message, "error");
    else if (r.kind === "html") { const d = document.createElement("div"); d.innerHTML = r.html; out.appendChild(d); }
  }
}

(async () => {
  status("booting Pyodide from CDN…");
  const driver = new PyodideEngineDriver(); // no injected loader -> uses cdnLoadPyodide (browser path)
  await driver.boot({ config, terminal, plot, onStatus: status });
  status(`ready — Pyodide ${driver.version}; interruptSupported=${driver.interruptSupported}`);

  render((await driver.evalConsole("print('hello from Pyodide via the viewer-core contract')")).records);
  render((await driver.evalConsole("2 ** 10")).records);
  render((await driver.evalConsole("def sq(x):\n    return x*x\n[sq(i) for i in range(6)]")).records);

  status("installing matplotlib…");
  await driver.installPackages(["matplotlib"]);
  status("plotting…");
  const r = await driver.evalConsole(
    "import matplotlib.pyplot as plt\nplt.plot([1,4,9,16,25])\nplt.title('viewer-core + Pyodide')\nplt.gcf()",
  );
  render(r.records);

  status(`DONE — ${r.figures.length} figure(s) captured as ${r.figures[0]?.mime}`);
  (window as any).__SMOKE_DONE__ = true;
})().catch((e) => {
  status("ERROR: " + (e?.message ?? e));
  (window as any).__SMOKE_ERROR__ = String(e?.stack ?? e);
});
