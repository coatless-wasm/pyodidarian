import { useState, useEffect, useCallback, useImperativeHandle, forwardRef } from "react";
import { FaSyncAlt } from "react-icons/fa";
import { PyodideEngineDriver } from "../engine/pyodide-driver";
import "./Environment.css";

interface PythonVariable {
  name: string;
  type: string;
  value: string;
}

export interface EnvironmentRef {
  refresh: () => Promise<void>;
}

interface EnvironmentProps {
  driverRef: React.MutableRefObject<PyodideEngineDriver | null>;
}

type EnvironmentTab = "variables" | "modules";

const Environment = forwardRef<EnvironmentRef, EnvironmentProps>(
  ({ driverRef }, ref) => {
    const [variables, setVariables] = useState<PythonVariable[]>([]);
    const [isLoading, setIsLoading] = useState(false);
    const [activeSubTab, setActiveSubTab] = useState<EnvironmentTab>("variables");

    // Filter variables based on active sub-tab
    const displayedVariables =
      activeSubTab === "variables"
        ? variables.filter((v) => v.type !== "module")
        : variables.filter((v) => v.type === "module");

    const refreshVariables = useCallback(async () => {
      const driver = driverRef.current;
      if (!driver) return;

      setIsLoading(true);
      try {
        // inspectEnvironment() already excludes dunder/underscore names and the
        // driver's boot-time internals, and reports each name's type + repr.
        const entries = await driver.inspectEnvironment();
        const vars: PythonVariable[] = entries
          .map((e) => ({
            name: e.name,
            type: e.type,
            value: e.summary ?? `<${e.type}>`,
          }))
          .sort((a, b) => a.name.localeCompare(b.name));
        setVariables(vars);
      } catch (err) {
        console.error("Failed to get variables:", err);
        setVariables([]);
      } finally {
        setIsLoading(false);
      }
    }, [driverRef]);

    // Expose refresh method via ref
    useImperativeHandle(ref, () => ({
      refresh: refreshVariables,
    }));

    // Initial load once the driver has booted
    useEffect(() => {
      const checkReady = setInterval(() => {
        if (driverRef.current) {
          clearInterval(checkReady);
          refreshVariables();
        }
      }, 500);

      return () => clearInterval(checkReady);
    }, [driverRef, refreshVariables]);

    return (
      <div className="environment-panel" role="region" aria-label="Environment Pane">
        <div className="panel-header">
          <button className="refresh-btn" onClick={refreshVariables} title="Refresh" disabled={isLoading}>
            <FaSyncAlt className={isLoading ? "spinning" : ""} />
            <span>Refresh</span>
          </button>
          <div className="environment-sub-tabs">
            <button
              className={activeSubTab === "variables" ? "active" : ""}
              onClick={() => setActiveSubTab("variables")}
            >
              Variables
            </button>
            <button
              className={activeSubTab === "modules" ? "active" : ""}
              onClick={() => setActiveSubTab("modules")}
            >
              Modules
            </button>
          </div>
        </div>
        <div className="environment-table">
          {displayedVariables.length === 0 ? (
            <div className="environment-empty">
              {activeSubTab === "variables"
                ? "No variables defined yet."
                : "No modules imported yet."}
            </div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Type</th>
                  <th>Value</th>
                </tr>
              </thead>
              <tbody>
                {displayedVariables.map((v) => (
                  <tr key={v.name}>
                    <td className="var-name">{v.name}</td>
                    <td className="var-type">{v.type}</td>
                    <td className="var-value">{v.value}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    );
  }
);

Environment.displayName = "Environment";

export default Environment;
