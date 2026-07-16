import { useState, useEffect, useRef, useCallback } from "react";
import { Panel, PanelGroup, PanelResizeHandle } from "react-resizable-panels";
import { parseUrlConfig } from "./url-config";
import {
  initPyConsole,
  PyodideConsole,
  TerminalInterface,
  PlotInterface,
  FilesInterface,
} from "./pyodide-console";
import {
  TabsState,
  Tab,
  EditorViewState,
  getInitialTabsState,
  getTabsStateFromFiles,
  createTab,
} from "./types/tabs";
import Terminal from "./components/Terminal";
import Editor from "./components/Editor";
import RightPanelTabs, { RightPanelTabsRef } from "./components/RightPanelTabs";
import Plot from "./components/Plot";

const SCRIPTS_DIR = "/home/pyodide";

export default function App() {
  const config = parseUrlConfig();
  const [loading, setLoading] = useState(true);
  const [loadingMessage, setLoadingMessage] = useState("Loading Pyodide...");

  const pyConsoleRef = useRef<PyodideConsole | null>(null);
  const initializedRef = useRef(false);
  const terminalInterfaceRef = useRef<TerminalInterface>({
    println: () => {},
    write: () => {},
    read: () => Promise.reject(new Error("Terminal not ready")),
    clear: () => {},
  });
  const plotInterfaceRef = useRef<PlotInterface>({
    newPlot: () => {},
    drawImage: () => {},
  });
  const filesInterfaceRef = useRef<FilesInterface>({
    refreshFilesystem: () => Promise.resolve(),
    openFileInEditor: () => {},
    isFileOpen: () => false,
    getOpenFilePaths: () => [],
  });
  const rightPanelRef = useRef<RightPanelTabsRef>(null);

  // Tab state management - use files array if present, fall back to legacy code param
  const [tabsState, setTabsState] = useState<TabsState>(() => {
    if (config.files.length > 0) {
      return getTabsStateFromFiles(config.files);
    }
    return getInitialTabsState(config.code || "");
  });
  const editorViewStatesRef = useRef<Map<string, EditorViewState>>(new Map());

  // Current working directory for terminal display
  const [cwd, setCwd] = useState("~/");

  // Auto-save functionality
  const saveTabToFs = useCallback((tab: Tab) => {
    if (!pyConsoleRef.current?.isReady()) return;

    const pyodide = pyConsoleRef.current.pyodide;

    // Ensure scripts directory exists
    try {
      pyodide.FS.mkdir(SCRIPTS_DIR);
    } catch {
      // Directory may already exist
    }

    const savePath = tab.filePath || `${SCRIPTS_DIR}/${tab.name}`;

    try {
      const encoder = new TextEncoder();
      pyodide.FS.writeFile(savePath, encoder.encode(tab.content));

      // Update tab to mark as saved
      setTabsState((prev) => ({
        ...prev,
        tabs: prev.tabs.map((t) =>
          t.id === tab.id
            ? { ...t, isModified: false, savedContent: t.content, filePath: savePath }
            : t
        ),
      }));

      // Refresh Files panel
      filesInterfaceRef.current.refreshFilesystem();
    } catch (err) {
      console.error("Failed to auto-save:", err);
    }
  }, []);


  // Tab manipulation callbacks
  const handleTabCreate = useCallback(() => {
    const fileName = prompt("Enter file name:", "untitled.py");
    if (!fileName) return; // User cancelled

    // Ensure .py extension
    const finalName = fileName.endsWith(".py") ? fileName : `${fileName}.py`;

    setTabsState((prev) => {
      const newTab = createTab(finalName, "");
      return {
        ...prev,
        tabs: [...prev.tabs, newTab],
        activeTabId: newTab.id,
      };
    });
  }, []);

  const handleTabClose = useCallback((tabId: string) => {
    setTabsState((prev) => {
      const tabIndex = prev.tabs.findIndex((t) => t.id === tabId);
      if (tabIndex === -1 || prev.tabs.length === 1) return prev;

      const newTabs = prev.tabs.filter((t) => t.id !== tabId);

      // Determine new active tab
      let newActiveId = prev.activeTabId;
      if (prev.activeTabId === tabId) {
        // Switch to adjacent tab
        const newIndex = Math.min(tabIndex, newTabs.length - 1);
        newActiveId = newTabs[newIndex].id;
      }

      return {
        ...prev,
        tabs: newTabs,
        activeTabId: newActiveId,
      };
    });

    // Clean up view state
    editorViewStatesRef.current.delete(tabId);
  }, []);

  const handleTabSelect = useCallback((tabId: string) => {
    setTabsState((prev) => ({
      ...prev,
      activeTabId: tabId,
    }));
  }, []);

  const handleContentChange = useCallback(
    (tabId: string, content: string) => {
      setTabsState((prev) => ({
        ...prev,
        tabs: prev.tabs.map((t) =>
          t.id === tabId
            ? { ...t, content, isModified: content !== t.savedContent }
            : t
        ),
      }));
    },
    []
  );

  const handleTabRename = useCallback(
    (tabId: string, newName: string) => {
      setTabsState((prev) => {
        const tab = prev.tabs.find((t) => t.id === tabId);
        if (!tab) return prev;

        // Update filePath if the tab was already saved
        let newFilePath = tab.filePath;
        if (tab.filePath && pyConsoleRef.current?.isReady()) {
          const dir = tab.filePath.substring(0, tab.filePath.lastIndexOf("/"));
          newFilePath = `${dir}/${newName}`;

          // Rename file in filesystem
          try {
            const pyodide = pyConsoleRef.current.pyodide;
            const content = pyodide.FS.readFile(tab.filePath, { encoding: "utf8" });
            pyodide.FS.writeFile(newFilePath, content);
            pyodide.FS.unlink(tab.filePath);
            filesInterfaceRef.current.refreshFilesystem();
          } catch (err) {
            console.error("Failed to rename file:", err);
          }
        }

        return {
          ...prev,
          tabs: prev.tabs.map((t) =>
            t.id === tabId ? { ...t, name: newName, filePath: newFilePath } : t
          ),
        };
      });
    },
    []
  );

  // Save current tab immediately (for Cmd+S)
  const saveCurrentTab = useCallback(() => {
    const activeTab = tabsState.tabs.find((t) => t.id === tabsState.activeTabId);
    if (activeTab) {
      saveTabToFs(activeTab);
    }
  }, [tabsState.tabs, tabsState.activeTabId, saveTabToFs]);

  // Update cwd display
  const updateCwd = useCallback(() => {
    if (!pyConsoleRef.current?.isReady()) return;
    try {
      const currentDir = pyConsoleRef.current.pyodide.runPython("import os; os.getcwd()");
      // Convert /home to ~/
      const displayCwd = currentDir.replace(/^\/home\/?/, "~/") || "~/";
      setCwd(displayCwd);
    } catch {
      // Ignore errors
    }
  }, []);

  // Update filesInterface to handle tabs
  useEffect(() => {
    filesInterfaceRef.current.isFileOpen = (path: string) => {
      return tabsState.tabs.some((t) => t.filePath === path);
    };

    filesInterfaceRef.current.getOpenFilePaths = () => {
      return tabsState.tabs
        .filter((t) => t.filePath !== null)
        .map((t) => t.filePath as string);
    };

    filesInterfaceRef.current.openFileInEditor = (path: string, content: string) => {
      // Check if file is already open
      const existingTab = tabsState.tabs.find((t) => t.filePath === path);
      if (existingTab) {
        // Switch to existing tab
        setTabsState((prev) => ({
          ...prev,
          activeTabId: existingTab.id,
        }));
        return;
      }

      // Create new tab for this file
      const fileName = path.split("/").pop() || path;
      const newTab = createTab(fileName, content, path);
      newTab.savedContent = content; // Mark as saved since we just loaded it

      setTabsState((prev) => ({
        ...prev,
        tabs: [...prev.tabs, newTab],
        activeTabId: newTab.id,
      }));
    };
  }, [tabsState.tabs]);

  const runCode = useCallback(async (code: string) => {
    if (pyConsoleRef.current) {
      await pyConsoleRef.current.writeConsole(code);
      updateCwd();
      rightPanelRef.current?.refreshEnvironment();
    }
  }, [updateCwd]);

  const getCompletions = useCallback((line: string): string[] => {
    if (pyConsoleRef.current) {
      return pyConsoleRef.current.complete(line);
    }
    return [];
  }, []);

  const interruptExecution = useCallback(() => {
    if (pyConsoleRef.current) {
      pyConsoleRef.current.interrupt();
    }
  }, []);

  useEffect(() => {
    // Prevent double initialization in React StrictMode
    if (initializedRef.current) return;
    initializedRef.current = true;

    const init = async () => {
      try {
        setLoadingMessage("Loading Pyodide runtime...");

        const pyConsole = await initPyConsole(
          terminalInterfaceRef.current,
          plotInterfaceRef.current,
          config.packages
        );

        pyConsoleRef.current = pyConsole;

        setLoadingMessage("Ready!");
        setLoading(false);

        // Show welcome message
        terminalInterfaceRef.current.println("Pyodide REPL ready.");
        const interruptMsg = pyConsole.interruptAvailable
          ? ' Use Ctrl+C to interrupt.'
          : '';
        terminalInterfaceRef.current.println(
          `Type Python code and press Enter.${interruptMsg}`
        );

        // Handle autorun if enabled
        if (config.autorun) {
          if (config.files.length > 0) {
            // Run all files in order
            for (const file of config.files) {
              if (file.content.trim()) {
                terminalInterfaceRef.current.write(`>>> # Running ${file.name}...\r\n`);
                terminalInterfaceRef.current.write(`>>> `);
                await pyConsole.writeConsole(file.content, true);
              }
            }
          } else if (config.code) {
            // Legacy: run single code string
            terminalInterfaceRef.current.write(`>>> `);
            await pyConsole.writeConsole(config.code, true);
          }
        }

        // Start the REPL loop
        const replLoop = async () => {
          while (true) {
            try {
              const input = await terminalInterfaceRef.current.read(">>> ");
              if (input.trim()) {
                // Don't echo - user already typed the input and sees it
                await pyConsole.writeConsole(input, false);
              }
              // Update cwd and environment after each command
              updateCwd();
              rightPanelRef.current?.refreshEnvironment();
            } catch (err) {
              // Terminal closed or error - exit loop
              break;
            }
          }
        };

        replLoop();
      } catch (err) {
        console.error("Failed to initialize Pyodide:", err);
        setLoadingMessage(
          `Failed to load Pyodide: ${err instanceof Error ? err.message : "Unknown error"}`
        );
      }
    };

    init();
  }, [config.code, config.files, config.packages, config.autorun, updateCwd]);

  const showLeftPanel = config.mode.editor || config.mode.terminal;
  const showRightPanel = config.mode.files || config.mode.plot;

  return (
    <div className="repl">
      {loading && (
        <div className="loading-overlay">
          <div className="spinner" />
          <p>{loadingMessage}</p>
        </div>
      )}

      <PanelGroup direction="horizontal">
        {showLeftPanel && (
          <>
            <Panel defaultSize={50} minSize={10}>
              <PanelGroup direction="vertical">
                {config.mode.editor && (
                  <>
                    <Panel defaultSize={50} minSize={10}>
                      <Editor
                        tabs={tabsState.tabs}
                        activeTabId={tabsState.activeTabId}
                        onTabSelect={handleTabSelect}
                        onTabClose={handleTabClose}
                        onTabCreate={handleTabCreate}
                        onTabRename={handleTabRename}
                        onContentChange={handleContentChange}
                        onRunCode={runCode}
                        onSaveCurrentTab={saveCurrentTab}
                        filesInterface={filesInterfaceRef.current}
                        editorViewStatesRef={editorViewStatesRef}
                      />
                    </Panel>
                    {config.mode.terminal && <PanelResizeHandle />}
                  </>
                )}
                {config.mode.terminal && (
                  <Panel defaultSize={50} minSize={10}>
                    <Terminal
                      terminalInterface={terminalInterfaceRef.current}
                      onInterrupt={interruptExecution}
                      getCompletions={getCompletions}
                      cwd={cwd}
                    />
                  </Panel>
                )}
              </PanelGroup>
            </Panel>
            {showRightPanel && <PanelResizeHandle />}
          </>
        )}

        {showRightPanel && (
          <Panel defaultSize={50} minSize={10}>
            <PanelGroup direction="vertical">
              {config.mode.files && (
                <>
                  <Panel defaultSize={35} minSize={10}>
                    <RightPanelTabs
                      ref={rightPanelRef}
                      pyConsoleRef={pyConsoleRef}
                      filesInterface={filesInterfaceRef.current}
                    />
                  </Panel>
                  {config.mode.plot && <PanelResizeHandle />}
                </>
              )}
              {config.mode.plot && (
                <Panel defaultSize={65} minSize={10}>
                  <Plot plotInterface={plotInterfaceRef.current} />
                </Panel>
              )}
            </PanelGroup>
          </Panel>
        )}
      </PanelGroup>
    </div>
  );
}
