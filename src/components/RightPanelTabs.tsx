import { useState, useRef, useImperativeHandle, forwardRef } from "react";
import { FilesInterface } from "../pyodide-console";
import { PyodideEngineDriver } from "../engine/pyodide-driver";
import Environment, { EnvironmentRef } from "./Environment";
import Files from "./Files";
import "./RightPanelTabs.css";

type RightPanelTab = "environment" | "files";

export interface RightPanelTabsRef {
  refreshEnvironment: () => Promise<void>;
}

interface RightPanelTabsProps {
  driverRef: React.MutableRefObject<PyodideEngineDriver | null>;
  filesInterface: FilesInterface;
}

const RightPanelTabs = forwardRef<RightPanelTabsRef, RightPanelTabsProps>(
  ({ driverRef, filesInterface }, ref) => {
    const [activeTab, setActiveTab] = useState<RightPanelTab>("environment");
    const environmentRef = useRef<EnvironmentRef>(null);

    // Expose refresh method via ref
    useImperativeHandle(ref, () => ({
      refreshEnvironment: async () => {
        await environmentRef.current?.refresh();
      },
    }));

    return (
      <div className="right-panel-tabs">
        <div className="right-panel-tab-bar">
          <button
            className={`right-tab ${activeTab === "environment" ? "active" : ""}`}
            onClick={() => setActiveTab("environment")}
          >
            Environment
          </button>
          <button
            className={`right-tab ${activeTab === "files" ? "active" : ""}`}
            onClick={() => setActiveTab("files")}
          >
            Files
          </button>
        </div>
        <div className="right-panel-content">
          <div
            style={{
              display: activeTab === "environment" ? "flex" : "none",
              height: "100%",
              flexDirection: "column",
            }}
          >
            <Environment ref={environmentRef} driverRef={driverRef} />
          </div>
          <div
            style={{
              display: activeTab === "files" ? "flex" : "none",
              height: "100%",
              flexDirection: "column",
            }}
          >
            <Files driverRef={driverRef} filesInterface={filesInterface} />
          </div>
        </div>
      </div>
    );
  }
);

RightPanelTabs.displayName = "RightPanelTabs";

export default RightPanelTabs;
