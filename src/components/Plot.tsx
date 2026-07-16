import { useEffect, useMemo, useRef, useState } from "react";
import {
  FaArrowCircleLeft,
  FaArrowCircleRight,
  FaRegSave,
  FaTrashAlt,
} from "react-icons/fa";
import type { FigureBlob } from "viewer-core";
import "./Plot.css";

interface PlotProps {
  figures: FigureBlob[];
  onClear: () => void;
}

// Renders the figures pushed by the driver's PlotSink (PNG blobs from the Agg
// backend) as a simple image gallery with prev/next/save/clear controls.
export default function Plot({ figures, onClear }: PlotProps) {
  const [selectedIndex, setSelectedIndex] = useState<number>(-1);

  // Build an object URL per figure; revoke them when the set changes / unmounts.
  const urls = useMemo(
    () =>
      figures.map((f) =>
        URL.createObjectURL(new Blob([f.bytes], { type: f.mime }))
      ),
    [figures]
  );
  useEffect(() => {
    return () => {
      urls.forEach((u) => URL.revokeObjectURL(u));
    };
  }, [urls]);

  // Auto-select the newest figure as it arrives; keep the index in range.
  const prevLenRef = useRef(0);
  useEffect(() => {
    if (figures.length === 0) {
      setSelectedIndex(-1);
    } else if (figures.length > prevLenRef.current) {
      setSelectedIndex(figures.length - 1);
    } else if (selectedIndex >= figures.length) {
      setSelectedIndex(figures.length - 1);
    }
    prevLenRef.current = figures.length;
  }, [figures.length, selectedIndex]);

  const plotCount = figures.length;

  const prevPlot = () => {
    setSelectedIndex((i) => Math.max(0, i - 1));
  };

  const nextPlot = () => {
    setSelectedIndex((i) => Math.min(plotCount - 1, i + 1));
  };

  const savePlot = () => {
    if (selectedIndex < 0 || selectedIndex >= plotCount) return;
    const link = document.createElement("a");
    link.download = `plot_${selectedIndex + 1}.png`;
    link.href = urls[selectedIndex];
    link.click();
    link.remove();
  };

  const clearPlots = () => {
    if (!confirm("Clear all plots?")) return;
    onClear();
  };

  const currentUrl =
    selectedIndex >= 0 && selectedIndex < urls.length
      ? urls[selectedIndex]
      : null;

  return (
    <div className="plot-panel" role="region" aria-label="Plot Pane">
      <div className="panel-header">
        <h3>Plot</h3>
        <div className="toolbar">
          <button
            onClick={prevPlot}
            disabled={selectedIndex <= 0}
            title="Previous plot"
          >
            <FaArrowCircleLeft />
          </button>
          <span className="plot-counter">
            {plotCount > 0
              ? `${selectedIndex + 1} / ${plotCount}`
              : "No plots"}
          </span>
          <button
            onClick={nextPlot}
            disabled={selectedIndex >= plotCount - 1 || plotCount === 0}
            title="Next plot"
          >
            <FaArrowCircleRight />
          </button>
          <button
            onClick={savePlot}
            disabled={plotCount === 0}
            title="Save plot"
          >
            <FaRegSave /> Save
          </button>
          <button
            onClick={clearPlots}
            disabled={plotCount === 0}
            title="Clear all plots"
          >
            <FaTrashAlt /> Clear
          </button>
        </div>
      </div>
      <div className="plot-background">
        <div className="plot-container" id="plot-container">
          {currentUrl && (
            <img
              src={currentUrl}
              alt={`Plot ${selectedIndex + 1} of ${plotCount}`}
            />
          )}
        </div>
      </div>
    </div>
  );
}
