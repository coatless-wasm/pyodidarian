import { useState, useEffect, useRef, useCallback } from "react";
import { Panel, PanelGroup, PanelResizeHandle } from "react-resizable-panels";
import { parseUrlConfig } from "./url-config";
import type {
  ViewerConfig,
  PlotSink,
  FigureBlob,
  OutputRecord,
  TerminalInterface as VCTerminalInterface,
} from "viewer-core";
import { PyodideEngineDriver } from "./engine/pyodide-driver";
import { TerminalInterface, FilesInterface } from "./pyodide-console";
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

// Render a driver EvalResult's records to the xterm terminal.
//   source  -> echoed like a REPL (only when echoSource, e.g. editor "Run")
//   stdout  -> plain line(s)
//   stderr  -> red line(s)
//   value   -> the Python repr on its own line
//   error   -> the concise error message (last traceback line) in red
//   figure  -> skipped here; rendered by the PlotSink instead
// When echoSource is set we also emit a trailing ">>> " prompt, matching the
// old writeConsole(echoLines=true) behavior for editor-run / autorun code.
function writeRecords(
  term: TerminalInterface,
  records: OutputRecord[],
  echoSource: boolean
): void {
  for (const rec of records) {
    switch (rec.kind) {
      case "source":
        if (echoSource) {
          rec.text.split("\n").forEach((line, i) => {
            if (i === 0) term.write(`${line}\r\n`);
            else if (line.trim()) term.write(`... ${line}\r\n`);
          });
        }
        break;
      case "stdout":
        term.write(`${rec.text.replace(/\n/g, "\r\n")}\r\n`);
        break;
      case "stderr":
        term.write(`\x1b[31m${rec.text.replace(/\n/g, "\r\n")}\x1b[0m\r\n`);
        break;
      case "value":
        term.write(`${rec.text}\r\n`);
        break;
      case "error":
        term.write(`\x1b[31m${rec.message}\x1b[0m\r\n`);
        break;
      case "figure":
      case "html":
        // figures are rendered via the PlotSink; html is not surfaced in the terminal
        break;
    }
  }
  if (echoSource) term.write(">>> ");
}

export default function App() {
  const config = parseUrlConfig();
  const [loading, setLoading] = useState(true);
  const [loadingMessage, setLoadingMessage] = useState("Loading Pyodide...");

  const driverRef = useRef<PyodideEngineDriver | null>(null);
  const initializedRef = useRef(false);
  const terminalInterfaceRef = useRef<TerminalInterface>({
    println: () => {},
    write: () => {},
    read: () => Promise.reject(new Error("Terminal not ready")),
    clear: () => {},
  });
  const filesInterfaceRef = useRef<FilesInterface>({
    refreshFilesystem: () => Promise.resolve(),
    openFileInEditor: () => {},
    isFileOpen: () => false,
    getOpenFilePaths: () => [],
  });
  const rightPanelRef = useRef<RightPanelTabsRef>(null);

  // Plot panel state: figures pushed by the driver's PlotSink.
  const [figures, setFigures] = useState<FigureBlob[]>([]);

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

  // Auto-save functionality (trivial write -> use the contract's driver.fs)
  const saveTabToFs = useCallback(async (tab: Tab) => {
    const driver = driverRef.current;
    if (!driver) return;

    const savePath = tab.filePath || `${SCRIPTS_DIR}/${tab.name}`;

    try {
      await driver.fs.writeFile(savePath, new TextEncoder().encode(tab.content));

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
      const driver = driverRef.current;
      setTabsState((prev) => {
        const tab = prev.tabs.find((t) => t.id === tabId);
        if (!tab) return prev;

        // Update filePath if the tab was already saved
        let newFilePath = tab.filePath;
        if (tab.filePath && driver) {
          const dir = tab.filePath.substring(0, tab.filePath.lastIndexOf("/"));
          newFilePath = `${dir}/${newName}`;

          // Rename file in filesystem (synchronous FS work -> pyodide accessor)
          try {
            const pyodide = driver.pyodide;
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

  // Update cwd display (runPython work -> pyodide accessor)
  const updateCwd = useCallback(() => {
    const driver = driverRef.current;
    if (!driver) return;
    try {
      const currentDir = driver.pyodide.runPython("import os; os.getcwd()") as string;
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

  // Editor "Run": execute a block via the driver and render its records.
  const runCode = useCallback(async (code: string) => {
    const driver = driverRef.current;
    if (!driver) return;
    const result = await driver.evalConsole(code);
    writeRecords(terminalInterfaceRef.current, result.records, true);
    updateCwd();
    rightPanelRef.current?.refreshEnvironment();
  }, [updateCwd]);

  const getCompletions = useCallback((_line: string): string[] => {
    // TODO: driver.complete({ code, offset }) is async, but the Terminal's
    // completion hook is synchronous. Wire an async completion bridge to surface
    // these; returning [] here keeps the build/UI working in the meantime.
    return [];
  }, []);

  const interruptExecution = useCallback(() => {
    driverRef.current?.interrupt();
  }, []);

  useEffect(() => {
    // Prevent double initialization in React StrictMode
    if (initializedRef.current) return;
    initializedRef.current = true;

    const init = async () => {
      try {
        const driver = new PyodideEngineDriver();

        // PlotSink: the driver pushes each captured FigureBlob here after a run.
        const plotSink: PlotSink = {
          push: (fig) => setFigures((prev) => [...prev, fig]),
          clear: () => setFigures([]),
        };

        // The driver's boot() does not consume the terminal, but the contract
        // requires one; forward what it might use to the xterm interface.
        const terminalAdapter: VCTerminalInterface = {
          write: (t) => terminalInterfaceRef.current.write(t),
          clear: () => terminalInterfaceRef.current.clear(),
          onInput: () => () => {},
        };

        const viewerConfig: ViewerConfig = {
          schemaVersion: 2,
          engine: "pyodide",
          engineVersion: "0.26.1",
          projectName: "pyodide-repl",
          panels: {
            editor: config.mode.editor,
            terminal: config.mode.terminal,
            files: config.mode.files,
            plot: config.mode.plot,
          },
          packages: { install: config.packages },
        };

        await driver.boot({
          config: viewerConfig,
          terminal: terminalAdapter,
          plot: plotSink,
          onStatus: setLoadingMessage,
        });

        // Preload matplotlib so plots render out of the box. The driver has
        // already set the non-interactive Agg backend; eval_code_async does not
        // auto-install imports, so without this `import matplotlib` would fail.
        setLoadingMessage("Loading matplotlib...");
        try {
          await driver.pyodide.loadPackage("matplotlib");
        } catch {
          // Plotting will be unavailable, but the REPL still works.
        }

        // Install any user-requested packages.
        if (config.packages.length > 0) {
          setLoadingMessage("Installing packages...");
          terminalInterfaceRef.current.write("Installing packages...\r\n");
          await driver.installPackages(config.packages, (p) => {
            if (p.phase === "installing") {
              terminalInterfaceRef.current.write(`  Installing ${p.name}...\r\n`);
            }
          });
        }

        driverRef.current = driver;

        setLoadingMessage("Ready!");
        setLoading(false);

        // Show welcome message
        const term = terminalInterfaceRef.current;
        term.println("Pyodide REPL ready.");
        const interruptMsg = driver.interruptSupported
          ? " Use Ctrl+C to interrupt."
          : "";
        term.println(`Type Python code and press Enter.${interruptMsg}`);

        // Handle autorun if enabled
        if (config.autorun) {
          if (config.files.length > 0) {
            // Run all files in order
            for (const file of config.files) {
              if (file.content.trim()) {
                term.write(`>>> # Running ${file.name}...\r\n`);
                term.write(">>> ");
                const result = await driver.evalConsole(file.content);
                writeRecords(term, result.records, true);
              }
            }
          } else if (config.code) {
            // Legacy: run single code string
            term.write(">>> ");
            const result = await driver.evalConsole(config.code);
            writeRecords(term, result.records, true);
          }
          updateCwd();
          rightPanelRef.current?.refreshEnvironment();
        }

        // Start the REPL loop. evalConsole is request/response, so we read a
        // line, submit it, and render the returned records. Incomplete input
        // (open block, unfinished bracket) accumulates behind a "... " prompt.
        const replLoop = async () => {
          let buffer = "";
          while (true) {
            try {
              const input = await term.read(buffer ? "... " : ">>> ");
              const code = buffer ? `${buffer}\n${input}` : input;
              if (!code.trim()) {
                buffer = "";
                continue;
              }
              const result = await driver.evalConsole(code);
              if (result.incomplete) {
                buffer = code;
                continue;
              }
              buffer = "";
              // Don't echo source - readline already showed what the user typed.
              writeRecords(term, result.records, false);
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
  }, [config.code, config.files, config.packages, config.autorun, config.mode, updateCwd]);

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
                      driverRef={driverRef}
                      filesInterface={filesInterfaceRef.current}
                    />
                  </Panel>
                  {config.mode.plot && <PanelResizeHandle />}
                </>
              )}
              {config.mode.plot && (
                <Panel defaultSize={65} minSize={10}>
                  <Plot figures={figures} onClear={() => setFigures([])} />
                </Panel>
              )}
            </PanelGroup>
          </Panel>
        )}
      </PanelGroup>
    </div>
  );
}
