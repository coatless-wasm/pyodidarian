import { useEffect, useRef, useState, useCallback } from "react";
import {
  FaArrowCircleLeft,
  FaArrowCircleRight,
  FaRegSave,
  FaTrashAlt,
} from "react-icons/fa";
import { PlotInterface } from "../pyodide-console";
import "./Plot.css";

interface PlotProps {
  plotInterface: PlotInterface;
}

export default function Plot({ plotInterface }: PlotProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const figureElements = useRef<HTMLElement[]>([]);
  const [selectedIndex, setSelectedIndex] = useState<number>(-1);
  const [plotCount, setPlotCount] = useState(0);

  // Update which figure is visible
  const updateDisplay = useCallback(() => {
    figureElements.current.forEach((fig, i) => {
      if (i === selectedIndex) {
        fig.style.display = "";
      } else {
        fig.style.display = "none";
      }
    });
  }, [selectedIndex]);

  useEffect(() => {
    updateDisplay();
  }, [updateDisplay]);

  useEffect(() => {
    if (!containerRef.current) return;

    // Set matplotlib target
    (document as any).pyodideMplTarget = containerRef.current;

    // Set up the plot interface (fallback for non-matplotlib use)
    plotInterface.newPlot = () => {
      // For non-matplotlib use - matplotlib_pyodide handles its own
    };

    plotInterface.drawImage = () => {
      // For non-matplotlib use - matplotlib_pyodide handles its own
    };

    // Use MutationObserver to detect matplotlib figures
    const observer = new MutationObserver((mutations) => {
      for (const mutation of mutations) {
        for (const node of mutation.addedNodes) {
          if (node instanceof HTMLElement) {
            // matplotlib_pyodide adds div elements with figure structure
            // Look for elements that contain canvas (matplotlib figures)
            const hasCanvas = node.querySelector("canvas") !== null;
            const isFigure = node.classList.contains("matplotlib") ||
                            node.tagName === "DIV" && hasCanvas;

            if (isFigure && !figureElements.current.includes(node)) {
              figureElements.current.push(node);
              const newCount = figureElements.current.length;
              setPlotCount(newCount);
              setSelectedIndex(newCount - 1);
            }
          }
        }
      }
    });

    observer.observe(containerRef.current, {
      childList: true,
      subtree: false,
    });

    return () => {
      observer.disconnect();
      (document as any).pyodideMplTarget = undefined;
    };
  }, [plotInterface]);

  const prevPlot = () => {
    if (selectedIndex > 0) {
      setSelectedIndex(selectedIndex - 1);
    }
  };

  const nextPlot = () => {
    if (selectedIndex < figureElements.current.length - 1) {
      setSelectedIndex(selectedIndex + 1);
    }
  };

  const savePlot = () => {
    if (selectedIndex < 0 || selectedIndex >= figureElements.current.length) return;

    const figure = figureElements.current[selectedIndex];
    if (!figure) return;

    // Find the canvas inside the matplotlib figure
    const canvas = figure.querySelector("canvas");
    if (!canvas) return;

    const link = document.createElement("a");
    link.download = `plot_${selectedIndex + 1}.png`;
    link.href = canvas.toDataURL("image/png");
    link.click();
    link.remove();
  };

  const clearPlots = () => {
    if (!confirm("Clear all plots?")) return;

    // Remove all figure elements from DOM
    figureElements.current.forEach((fig) => {
      fig.remove();
    });

    figureElements.current = [];
    setSelectedIndex(-1);
    setPlotCount(0);
  };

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
        <div ref={containerRef} className="plot-container" id="plot-container" />
      </div>
    </div>
  );
}
