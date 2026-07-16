import type { PyodideInterface } from "pyodide";
import type { FigureBlob } from "viewer-core";

// Returns any open matplotlib figures as PNG blobs, then closes them. Empty if matplotlib unused.
export function captureFigures(py: PyodideInterface): FigureBlob[] {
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
  const arr = pngs.toJs() as Uint8Array[];
  pngs.destroy?.();
  return arr.map((bytes) => ({ mime: "image/png" as const, bytes }));
}
