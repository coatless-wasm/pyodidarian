import type { PyodideInterface } from "pyodide";
import type { FigureBlob } from "viewer-core";

// One captured matplotlib page: its PNG blob plus whether the figure was empty (all its
// axes had no plotted data). A failed plot leaves an empty page open — see captureFigures.
export interface CapturedFigure {
  blob: FigureBlob;
  empty: boolean;
}

// Returns any open matplotlib figures as PNG blobs, then closes them. Empty if matplotlib
// unused. Each figure is flagged `empty` when none of its axes has data: matplotlib opens a
// page as soon as plt.subplots()/figure() runs, so a plot that errors mid-render leaves a
// bare axes frame. The caller drops those on error rather than showing a blank rectangle.
export function captureFigures(py: PyodideInterface): CapturedFigure[] {
  const grabbed = py.runPython(`
def _grab():
    import sys
    if 'matplotlib' not in sys.modules:
        return []
    import matplotlib.pyplot as plt, io
    out = []
    for num in plt.get_fignums():
        fig = plt.figure(num)
        empty = (len(fig.axes) == 0) or all(not ax.has_data() for ax in fig.axes)
        buf = io.BytesIO(); fig.savefig(buf, format='png')
        out.append((buf.getvalue(), empty))
    plt.close('all')
    return out
_grab()
`);
  const arr = grabbed.toJs() as Array<[Uint8Array, boolean]>;
  grabbed.destroy?.();
  return arr.map(([bytes, empty]) => ({
    blob: { mime: "image/png" as const, bytes },
    empty: Boolean(empty),
  }));
}
