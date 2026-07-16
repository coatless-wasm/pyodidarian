import { useState, useEffect, useCallback, useImperativeHandle, forwardRef } from "react";
import { FaSyncAlt } from "react-icons/fa";
import { PyodideConsole } from "../pyodide-console";
import "./Environment.css";

interface PythonVariable {
  name: string;
  type: string;
  value: string;
  isScalar: boolean;
}

export interface EnvironmentRef {
  refresh: () => Promise<void>;
}

interface EnvironmentProps {
  pyConsoleRef: React.MutableRefObject<PyodideConsole | null>;
}

type EnvironmentTab = "variables" | "modules";

const Environment = forwardRef<EnvironmentRef, EnvironmentProps>(
  ({ pyConsoleRef }, ref) => {
    const [variables, setVariables] = useState<PythonVariable[]>([]);
    const [isLoading, setIsLoading] = useState(false);
    const [activeSubTab, setActiveSubTab] = useState<EnvironmentTab>("variables");

    // Filter variables based on active sub-tab
    const displayedVariables =
      activeSubTab === "variables"
        ? variables.filter((v) => v.type !== "module")
        : variables.filter((v) => v.type === "module");

    const refreshVariables = useCallback(async () => {
      if (!pyConsoleRef.current?.isReady()) return;

      setIsLoading(true);
      try {
        const result = pyConsoleRef.current.pyodide.runPython(`
import json as _json

_vars = []
_skip = {'__builtins__', '__name__', '__doc__', '__package__', '__loader__',
         '__spec__', '_repl_helper', '_completer', '_get_completions',
         '_AutoInstallFinder', '_result', '_code', '_compiled', '_json', '_vars', '_skip'}

for _name, _val in list(globals().items()):
    if _name.startswith('_') or _name in _skip:
        continue
    try:
        _t = type(_val).__name__
        _is_scalar = isinstance(_val, (int, float, str, bool, type(None)))
        if _is_scalar:
            _v = repr(_val)
            if len(_v) > 50:
                _v = _v[:47] + '...'
        else:
            _v = f'<{_t}>'
        _vars.append({'name': _name, 'type': _t, 'value': _v, 'isScalar': _is_scalar})
    except:
        pass

_json.dumps(sorted(_vars, key=lambda x: x['name']))
`);
        const parsed = JSON.parse(result) as PythonVariable[];
        setVariables(parsed);
      } catch (err) {
        console.error("Failed to get variables:", err);
        setVariables([]);
      } finally {
        setIsLoading(false);
      }
    }, [pyConsoleRef]);

    // Expose refresh method via ref
    useImperativeHandle(ref, () => ({
      refresh: refreshVariables,
    }));

    // Initial load when pyodide is ready
    useEffect(() => {
      const checkReady = setInterval(() => {
        if (pyConsoleRef.current?.isReady()) {
          clearInterval(checkReady);
          refreshVariables();
        }
      }, 500);

      return () => clearInterval(checkReady);
    }, [pyConsoleRef, refreshVariables]);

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
