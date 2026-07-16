import { useEffect, useRef, useCallback, useState } from "react";
import { EditorView, keymap, lineNumbers, highlightActiveLine } from "@codemirror/view";
import { EditorState } from "@codemirror/state";
import { python } from "@codemirror/lang-python";
import { defaultKeymap, indentWithTab } from "@codemirror/commands";
import { oneDark } from "@codemirror/theme-one-dark";
import { Tab, EditorViewState } from "../types/tabs";
import { FilesInterface } from "../pyodide-console";
import TabBar from "./TabBar";
import ShareModal from "./ShareModal";
import "./Editor.css";

interface EditorProps {
  tabs: Tab[];
  activeTabId: string;
  onTabSelect: (tabId: string) => void;
  onTabClose: (tabId: string) => void;
  onTabCreate: () => void;
  onTabRename: (tabId: string, newName: string) => void;
  onContentChange: (tabId: string, content: string) => void;
  onRunCode: (code: string) => Promise<void>;
  onSaveCurrentTab: () => void;
  filesInterface: FilesInterface;
  editorViewStatesRef: React.MutableRefObject<Map<string, EditorViewState>>;
}

// Light theme
const lightTheme = EditorView.theme({
  "&": {
    backgroundColor: "#ffffff",
    color: "#111111",
  },
  ".cm-content": {
    caretColor: "#111111",
  },
  ".cm-cursor": {
    borderLeftColor: "#111111",
  },
  ".cm-activeLine": {
    backgroundColor: "#f5f5f5",
  },
  ".cm-gutters": {
    backgroundColor: "#f5f5f5",
    color: "#666666",
    borderRight: "1px solid #dddddd",
  },
  ".cm-activeLineGutter": {
    backgroundColor: "#e8e8e8",
  },
  ".cm-selectionBackground, ::selection": {
    backgroundColor: "#99ccff !important",
  },
});

export default function Editor({
  tabs,
  activeTabId,
  onTabSelect,
  onTabClose,
  onTabCreate,
  onTabRename,
  onContentChange,
  onRunCode,
  onSaveCurrentTab,
  filesInterface,
  editorViewStatesRef,
}: EditorProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const editorRef = useRef<EditorView | null>(null);
  const onRunCodeRef = useRef(onRunCode);
  const onContentChangeRef = useRef(onContentChange);
  const onSaveCurrentTabRef = useRef(onSaveCurrentTab);
  const currentTabIdRef = useRef<string | null>(null);
  const isUpdatingRef = useRef(false);
  const [shareModalOpen, setShareModalOpen] = useState(false);

  // Keep refs up to date
  onRunCodeRef.current = onRunCode;
  onContentChangeRef.current = onContentChange;
  onSaveCurrentTabRef.current = onSaveCurrentTab;

  // Get active tab
  const activeTab = tabs.find((t) => t.id === activeTabId);

  const saveViewState = useCallback(
    (tabId: string) => {
      if (!editorRef.current || !tabId) return;
      const view = editorRef.current;
      editorViewStatesRef.current.set(tabId, {
        tabId,
        cursorPosition: view.state.selection.main.head,
        scrollTop: view.scrollDOM.scrollTop,
        scrollLeft: view.scrollDOM.scrollLeft,
        selection: {
          anchor: view.state.selection.main.anchor,
          head: view.state.selection.main.head,
        },
      });
    },
    [editorViewStatesRef]
  );

  const restoreViewState = useCallback(
    (tabId: string) => {
      if (!editorRef.current) return;
      const view = editorRef.current;
      const state = editorViewStatesRef.current.get(tabId);
      if (state && state.selection) {
        // Ensure selection is within document bounds
        const docLength = view.state.doc.length;
        const anchor = Math.min(state.selection.anchor, docLength);
        const head = Math.min(state.selection.head, docLength);

        view.dispatch({
          selection: { anchor, head },
        });
        view.scrollDOM.scrollTop = state.scrollTop;
        view.scrollDOM.scrollLeft = state.scrollLeft;
      }
      view.focus();
    },
    [editorViewStatesRef]
  );

  const runSelectedCode = useCallback(() => {
    if (!editorRef.current) return;

    const state = editorRef.current.state;
    const selection = state.selection.main;
    let code: string;

    if (selection.empty) {
      // Run current line if no selection
      const line = state.doc.lineAt(selection.head);
      code = line.text;
    } else {
      // Run selected text
      code = state.sliceDoc(selection.from, selection.to);
    }

    if (code.trim()) {
      onRunCodeRef.current(code);
    }
  }, []);

  const runAllCode = useCallback(() => {
    if (!editorRef.current) return;
    const code = editorRef.current.state.doc.toString();
    if (code.trim()) {
      onRunCodeRef.current(code);
    }
  }, []);

  const handleShare = useCallback(() => {
    setShareModalOpen(true);
  }, []);

  // Initialize CodeMirror once
  useEffect(() => {
    if (!containerRef.current || editorRef.current) return;

    const isDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const initialContent = activeTab?.content || "";

    const runKeymap = keymap.of([
      {
        key: "Mod-s",
        run: () => {
          onSaveCurrentTabRef.current();
          return true;
        },
      },
      {
        key: "Mod-Enter",
        run: () => {
          runSelectedCode();
          return true;
        },
      },
      {
        key: "Mod-Shift-Enter",
        run: () => {
          runAllCode();
          return true;
        },
      },
    ]);

    const state = EditorState.create({
      doc: initialContent,
      extensions: [
        lineNumbers(),
        highlightActiveLine(),
        python(),
        runKeymap,
        keymap.of([...defaultKeymap, indentWithTab]),
        isDark ? oneDark : lightTheme,
        EditorView.updateListener.of((update) => {
          if (update.docChanged && !isUpdatingRef.current && currentTabIdRef.current) {
            onContentChangeRef.current(
              currentTabIdRef.current,
              update.state.doc.toString()
            );
          }
        }),
        EditorView.theme({
          "&": {
            height: "100%",
          },
          ".cm-scroller": {
            overflow: "auto",
          },
        }),
      ],
    });

    const editor = new EditorView({
      state,
      parent: containerRef.current,
    });

    editorRef.current = editor;
    currentTabIdRef.current = activeTabId;

    // Set up file open handler (for backward compatibility)
    filesInterface.openFileInEditor = (path: string, fileContent: string) => {
      // This is now handled by App.tsx through tabs
      // But keep for backward compatibility
    };

    return () => {
      editor.destroy();
      editorRef.current = null;
    };
  }, [filesInterface, runSelectedCode, runAllCode]);

  // Handle tab switching - update document content
  useEffect(() => {
    if (!editorRef.current || !activeTab) return;

    // Skip if this is the same tab
    if (currentTabIdRef.current === activeTabId) return;

    // Save previous tab's view state
    if (currentTabIdRef.current) {
      saveViewState(currentTabIdRef.current);
    }

    // Update document content
    isUpdatingRef.current = true;
    editorRef.current.dispatch({
      changes: {
        from: 0,
        to: editorRef.current.state.doc.length,
        insert: activeTab.content,
      },
    });
    isUpdatingRef.current = false;

    // Restore new tab's view state
    restoreViewState(activeTabId);

    currentTabIdRef.current = activeTabId;
  }, [activeTabId, activeTab, saveViewState, restoreViewState]);

  return (
    <div className="editor-panel" role="region" aria-label="Editor Pane">
      <TabBar
        tabs={tabs}
        activeTabId={activeTabId}
        onTabSelect={onTabSelect}
        onTabClose={onTabClose}
        onTabCreate={onTabCreate}
        onTabRename={onTabRename}
        onRunCode={runSelectedCode}
        onRunAll={runAllCode}
        onShare={handleShare}
      />
      <div className="editor-container" ref={containerRef} />
      <ShareModal
        isOpen={shareModalOpen}
        onClose={() => setShareModalOpen(false)}
        tabs={tabs}
      />
    </div>
  );
}
